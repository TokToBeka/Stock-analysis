# -*- coding: utf-8 -*-
"""AstockdataFetcher — a-stock-data V3.1 integration via direct HTTP / pytdx TCP.

Implements BaseFetcher with 7-layer data coverage:
  L1 Market   → pytdx K-line + Tencent quote + Baidu K-line
  L2 Research → Eastmoney reports + THS consensus EPS + iwencai search
  L3 Signals  → THS hot stocks, northbound flow, concept blocks, fund flow,
                 dragon tiger board, lockup expiry, industry ranking
  L4 Capital  → margin trading, block trades, holder count, dividends, 120d flow
  L5 News     → stock news, CLS telegraph, global news
  L6 Fundam.  → Eastmoney stock info, Sina financial statements
  L7 Filings  → cninfo announcements

K-line data uses pytdx (already installed) which connects to the same TDX TCP
servers as mootdx. Finance/F10 snapshots are available via mootdx but not pytdx,
so those methods return None when mootdx is not installed.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from data_provider.base import (
    STANDARD_COLUMNS,
    BaseFetcher,
    DataFetchError,
    DataSourceUnavailableError,
    normalize_stock_code,
)
from data_provider.realtime_types import (
    ChipDistribution,
    RealtimeSource,
    UnifiedRealtimeQuote,
    safe_float,
)

from . import (
    layer1_market,
    layer2_research,
    layer3_signals,
    layer4_capital,
    layer5_news,
    layer6_fundamentals,
    layer7_filings,
)

logger = logging.getLogger(__name__)

_CONNECTION_COOLDOWN_SECONDS = 15.0


class AstockdataFetcher(BaseFetcher):
    """A-stock data fetcher — direct HTTP/TCP, zero wrapper-library dependency."""

    name = "AstockdataFetcher"
    priority = int(os.getenv("ASTOCKDATA_PRIORITY", "3"))

    # TDX server list (same as PytdxFetcher, used for pytdx fallback)
    _DEFAULT_HOSTS: List[Tuple[str, int]] = [
        ("119.147.212.81", 7709),
        ("122.51.155.175", 7709),
        ("123.125.108.23", 7709),
        ("123.125.108.24", 7709),
        ("115.238.90.162", 7709),
        ("218.108.98.103", 7709),
        ("124.160.88.183", 7709),
        ("60.12.136.250", 7709),
    ]

    def __init__(self) -> None:
        self._pytdx_api = None
        self._pytdx_connected = False
        self._current_host_idx = 0
        self._mootdx_client = None  # optional, for finance/F10
        self._mootdx_import_error: Optional[str] = None
        self._unavailable_until: float = 0.0
        self._last_unavailable_reason: str = ""
        self._stock_list_cache: Optional[pd.DataFrame] = None
        self._stock_name_cache: Dict[str, str] = {}

    # ------------------------------------------------------------------
    # Connection / availability
    # ------------------------------------------------------------------

    def _is_in_connection_cooldown(self) -> bool:
        return time.time() < self._unavailable_until

    def _mark_connection_cooldown(self, reason: str) -> None:
        self._unavailable_until = time.time() + _CONNECTION_COOLDOWN_SECONDS
        self._last_unavailable_reason = reason
        logger.warning(
            f"AstockdataFetcher cooldown {_CONNECTION_COOLDOWN_SECONDS}s: {reason}"
        )

    def is_available_for_request(self, capability: str = "") -> bool:
        if self._is_in_connection_cooldown():
            return False
        # AstockdataFetcher has multiple fallback paths:
        # - TDX TCP (mootdx/pytdx) for traditional stocks
        # - Baidu K-line (pure HTTP) for ETFs and as TDX fallback
        # - Tencent quote (pure HTTP) for realtime/names
        # Even when TDX is unreachable, the HTTP paths remain viable.
        return True

    # ------------------------------------------------------------------
    # pytdx client (for K-line, stock list — already installed)
    # ------------------------------------------------------------------

    def _get_pytdx_api(self):
        """Lazy init pytdx TdxHq_API (for K-line data via TDX TCP)."""
        if self._pytdx_api is not None:
            return self._pytdx_api
        try:
            from pytdx.hq import TdxHq_API

            self._pytdx_api = TdxHq_API()
            return self._pytdx_api
        except Exception as e:
            logger.warning(f"pytdx unavailable: {e}")
            return None

    def _pytdx_connect(self):
        """Connect to a TDX server, rotating through the server list on failure."""
        api = self._get_pytdx_api()
        if api is None:
            self._mark_connection_cooldown("pytdx import failed")
            raise DataSourceUnavailableError("pytdx unavailable")

        if self._pytdx_connected:
            return api

        hosts = self._DEFAULT_HOSTS
        start_idx = self._current_host_idx
        for offset in range(len(hosts)):
            idx = (start_idx + offset) % len(hosts)
            host, port = hosts[idx]
            try:
                api.connect(host, port, time_out=5)
                self._pytdx_connected = True
                self._current_host_idx = idx
                return api
            except Exception:
                continue

        self._pytdx_connected = False
        self._mark_connection_cooldown("all TDX servers unreachable")
        raise DataSourceUnavailableError("all TDX servers connection failed")

    def _pytdx_disconnect(self) -> None:
        if self._pytdx_api is not None and self._pytdx_connected:
            try:
                self._pytdx_api.disconnect()
            except Exception:
                pass
        self._pytdx_connected = False

    # ------------------------------------------------------------------
    # mootdx optional client (for finance/F10 — may not be installed)
    # ------------------------------------------------------------------

    def _get_mootdx_client(self):
        if self._mootdx_client is not None:
            return self._mootdx_client
        if self._mootdx_import_error is not None:
            return None
        try:
            from mootdx.quotes import Quotes

            self._mootdx_client = Quotes.factory(market="std")
            return self._mootdx_client
        except Exception as e:
            self._mootdx_import_error = str(e)
            logger.debug(f"mootdx finance/F10 unavailable (optional): {e}")
            return None

    # ------------------------------------------------------------------
    # BaseFetcher required: daily K-line (via pytdx TCP, same as PytdxFetcher)
    # ------------------------------------------------------------------

    def _get_market_code(self, code: str) -> Tuple[int, str]:
        """Return (pytdx_market_int, normalized_code).

        0 = Shenzhen, 1 = Shanghai.
        """
        if code.startswith(("6", "9")):
            return 1, code
        return 0, code

    def _get_market_code_mootdx(self, code: str) -> Tuple[int, str]:
        """Return (mootdx_market_int, code). 0=SZ, 1=SH."""
        if code.startswith(("6", "9")):
            return 1, code
        return 0, code

    def _fetch_raw_data(
        self, stock_code: str, start_date: str, end_date: str
    ) -> pd.DataFrame:
        """Fetch daily K-line: mootdx → pytdx → baidu_kline fallback.

        baidu_kline is the final fallback for ETFs and when TDX TCP is
        unreachable. It's a pure HTTP endpoint on gushitong.baidu.com that
        returns OHLCV + MA5/MA10/MA20, and works for A-share stocks + ETFs.
        """
        # Try mootdx first (cleaner API, auto connection management)
        mootdx_client = self._get_mootdx_client()
        if mootdx_client is not None:
            try:
                return self._fetch_via_mootdx(mootdx_client, stock_code, start_date, end_date)
            except Exception:
                pass  # fall through to pytdx

        # Fallback 1: pytdx TCP
        pytdx_err: Optional[str] = None
        try:
            from pytdx.hq import TdxHq_API

            market, code = self._get_market_code(stock_code)
            try:
                s = datetime.strptime(start_date, "%Y-%m-%d")
                e = datetime.strptime(end_date, "%Y-%m-%d")
                count = min(max((e - s).days + 50, 100), 800)
            except (ValueError, TypeError):
                count = 200

            api = TdxHq_API()
            connected = False
            try:
                api = self._pytdx_connect()
                connected = True
                data = api.get_security_bars(
                    category=9, market=market, code=code, start=0, count=count
                )
            except Exception as e:
                pytdx_err = str(e)
                self._mark_connection_cooldown(str(e))
                raise DataFetchError(f"pytdx bars failed for {stock_code}: {e}") from e
            finally:
                if connected:
                    self._pytdx_disconnect()

            if data is None or len(data) == 0:
                raise DataFetchError(f"pytdx returned no data for {stock_code}")

            df = api.to_df(data)
            if df.empty:
                raise DataFetchError(f"pytdx empty DataFrame for {stock_code}")

            if "datetime" in df.columns:
                df["datetime"] = pd.to_datetime(df["datetime"])
                try:
                    mask = (df["datetime"] >= pd.Timestamp(start_date)) & (
                        df["datetime"] <= pd.Timestamp(end_date)
                    )
                    df = df[mask]
                except Exception:
                    pass

            if df.empty:
                raise DataFetchError(
                    f"pytdx no data in range {start_date}~{end_date} for {stock_code}"
                )
            return df
        except DataFetchError:
            pass  # fall through to baidu_kline

        # Fallback 2: Baidu K-line (pure HTTP, works for ETFs + A-share stocks)
        logger.info(
            "AstockdataFetcher TDX unavailable%s, falling back to baidu_kline for %s",
            f" ({pytdx_err})" if pytdx_err else "",
            stock_code,
        )
        return self._fetch_via_baidu_kline(stock_code, start_date, end_date)

    def _fetch_via_mootdx(self, client, stock_code, start_date, end_date):
        """Fetch K-line via mootdx (preferred path). mootdx returns DataFrame directly."""
        market, code = self._get_market_code_mootdx(stock_code)
        try:
            s = datetime.strptime(start_date, "%Y-%m-%d")
            e = datetime.strptime(end_date, "%Y-%m-%d")
            count = min(max((e - s).days + 50, 30), 800)
        except (ValueError, TypeError):
            count = 200

        try:
            df = client.bars(symbol=code, category=4, offset=count)
        except Exception as e:
            raise DataFetchError(f"mootdx bars failed for {stock_code}: {e}") from e

        if df is None or (hasattr(df, 'empty') and df.empty):
            raise DataFetchError(f"mootdx returned empty DataFrame for {stock_code}")

        # mootdx returns DataFrame with DatetimeIndex, filter by date range
        if isinstance(df.index, pd.DatetimeIndex):
            try:
                df = df[
                    (df.index >= pd.Timestamp(start_date))
                    & (df.index <= pd.Timestamp(end_date))
                ]
            except Exception:
                pass
        elif "datetime" in df.columns:
            df["datetime"] = pd.to_datetime(df["datetime"])
            try:
                mask = (df["datetime"] >= pd.Timestamp(start_date)) & (
                    df["datetime"] <= pd.Timestamp(end_date)
                )
                df = df[mask]
            except Exception:
                pass

        if df.empty:
            raise DataFetchError(
                f"mootdx no data in range {start_date}~{end_date} for {stock_code}"
            )
        return df

    def _fetch_via_baidu_kline(
        self, stock_code: str, start_date: str, end_date: str
    ) -> pd.DataFrame:
        """Baidu Gushitong K-line — pure HTTP, works for ETFs + A-share stocks.

        Returns pre-computed MA5/MA10/MA20 alongside OHLCV. This is the final
        fallback when TDX TCP is unavailable. Works for ETF codes (159xxx,
        51xxxx, 56xxxx, 58xxxx) and regular A-share stocks.
        """
        raw = layer1_market.baidu_kline_with_ma(stock_code)
        keys = raw.get("keys", [])
        rows = raw.get("rows", [])

        if not keys or not rows:
            raise DataFetchError(
                f"baidu_kline returned no rows for {stock_code}"
            )

        # Parse row strings into dicts
        parsed: List[Dict[str, Any]] = []
        for line in rows:
            if not line.strip():
                continue
            parts = line.split(",")
            row: Dict[str, Any] = {}
            for i, key in enumerate(keys):
                if i < len(parts):
                    row[key] = parts[i]
                else:
                    row[key] = None
            parsed.append(row)

        if not parsed:
            raise DataFetchError(
                f"baidu_kline no data parsed for {stock_code}"
            )

        df = pd.DataFrame(parsed)

        # Map baidu keys to standard column names
        _BAIDU_COL_MAP = {
            "time": "date",
            "open": "open",
            "close": "close",
            "high": "high",
            "low": "low",
            "volume": "volume",
            "amount": "amount",
            "ma5avgprice": "ma5",
            "ma10avgprice": "ma10",
            "ma20avgprice": "ma20",
        }
        df = df.rename(
            columns={k: v for k, v in _BAIDU_COL_MAP.items() if k in df.columns}
        )

        # Filter by date range
        if "date" in df.columns:
            try:
                df["date"] = pd.to_datetime(df["date"])
                mask = (df["date"] >= pd.Timestamp(start_date)) & (
                    df["date"] <= pd.Timestamp(end_date)
                )
                df = df[mask]
            except Exception:
                pass

        if df.empty:
            raise DataFetchError(
                f"baidu_kline no data in range {start_date}~{end_date} for {stock_code}"
            )

        # Convert numeric columns
        for col in ["open", "high", "low", "close", "volume", "amount"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        # Compute pct_chg
        if "pct_chg" not in df.columns and "close" in df.columns:
            df["pct_chg"] = df["close"].pct_change() * 100

        df["code"] = stock_code
        keep = ["code", "date"] + [
            c for c in STANDARD_COLUMNS if c in df.columns and c != "date"
        ]
        return df[[c for c in keep if c in df.columns]]

    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        # If datetime is the index (mootdx format), reset to column
        if isinstance(df.index, pd.DatetimeIndex):
            # mootdx has both DatetimeIndex and 'datetime' column — drop column first
            if "datetime" in df.columns:
                df = df.drop(columns=["datetime"])
            df = df.reset_index(names="date")
        else:
            # pytdx: datetime column → date
            col_map = {"datetime": "date", "vol": "volume"}
            df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

        # Rename vol→volume (if not already handled)
        if "vol" in df.columns and "volume" not in df.columns:
            df = df.rename(columns={"vol": "volume"})

        # Convert types
        for col in ["open", "high", "low", "close", "volume", "amount"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        # Compute pct_chg if not present (TDX data doesn't include it)
        if "pct_chg" not in df.columns and "close" in df.columns:
            df["pct_chg"] = df["close"].pct_change() * 100

        df["code"] = stock_code
        keep = ["date"] + [c for c in STANDARD_COLUMNS if c != "date"]
        keep = ["code"] + [c for c in keep if c in df.columns or c == "date"]
        return df[[c for c in keep if c in df.columns]]

    # ------------------------------------------------------------------
    # BaseFetcher optional: realtime quote
    # ------------------------------------------------------------------

    def get_realtime_quote(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        """Real-time quote via Tencent Finance."""
        try:
            quotes = layer1_market.tencent_quote([stock_code])
            if stock_code not in quotes:
                return None
            q = quotes[stock_code]
            return UnifiedRealtimeQuote(
                code=stock_code,
                name=q.get("name", ""),
                source=RealtimeSource.TENCENT,
                price=safe_float(q.get("price")),
                change_pct=safe_float(q.get("change_pct")),
                change_amount=safe_float(q.get("change_amt")),
                open_price=safe_float(q.get("open")),
                high=safe_float(q.get("high")),
                low=safe_float(q.get("low")),
                pre_close=safe_float(q.get("last_close")),
                volume=safe_float(
                    q.get("amount_wan", 0) * 10000 / q.get("price", 1)
                    if q.get("price") and q.get("amount_wan")
                    else None
                ),
                amount=safe_float(
                    q.get("amount_wan", 0) * 10000 if q.get("amount_wan") else None
                ),
                volume_ratio=safe_float(q.get("vol_ratio")),
                turnover_rate=safe_float(q.get("turnover_pct")),
                pe_ratio=safe_float(q.get("pe_ttm")),
                pb_ratio=safe_float(q.get("pb")),
                total_mv=safe_float(
                    q.get("mcap_yi", 0) * 1e8 if q.get("mcap_yi") else None
                ),
                circ_mv=safe_float(
                    q.get("float_mcap_yi", 0) * 1e8
                    if q.get("float_mcap_yi")
                    else None
                ),
                amplitude=safe_float(q.get("amplitude_pct")),
            )
        except Exception as e:
            logger.warning(f"Realtime quote failed for {stock_code}: {e}")
            return None

    # ------------------------------------------------------------------
    # BaseFetcher optional: chip distribution (approximate)
    # ------------------------------------------------------------------

    def get_chip_distribution(self, stock_code: str) -> Optional[ChipDistribution]:
        """Approximate chip distribution via shareholder count + current price."""
        try:
            holders = layer4_capital.holder_num_change(stock_code, page_size=3)
            quotes = layer1_market.tencent_quote([stock_code])
            if stock_code not in quotes:
                return None
            q = quotes[stock_code]
            price = q.get("price", 0)
            if not price or not holders:
                return None

            # Shareholder count declining = concentration signal
            concentration = 0.0
            if len(holders) >= 2:
                delta = holders[0].get("change_ratio", 0)
                concentration = max(0.0, min(100.0, -delta + 50))

            return ChipDistribution(
                code=stock_code,
                date=str(holders[0].get("date", "")) if holders else "",
                source="astockdata",
                profit_ratio=0.5,
                avg_cost=price * 0.9,
                concentration_90=round(concentration, 1),
                concentration_70=round(concentration * 0.7, 1),
            )
        except Exception as e:
            logger.warning(f"Chip distribution failed for {stock_code}: {e}")
            return None

    # ------------------------------------------------------------------
    # BaseFetcher optional: name / list
    # ------------------------------------------------------------------

    def get_stock_name(self, stock_code: str) -> Optional[str]:
        code = normalize_stock_code(stock_code)
        if code in self._stock_name_cache:
            return self._stock_name_cache[code]
        try:
            quotes = layer1_market.tencent_quote([code])
            if code in quotes:
                name = quotes[code].get("name", "")
                if name:
                    self._stock_name_cache[code] = name
                    return name
        except Exception:
            pass
        return None

    def get_stock_list(self) -> Optional[pd.DataFrame]:
        if self._stock_list_cache is not None:
            return self._stock_list_cache
        api = self._get_pytdx_api()
        if api is None:
            return None
        rows = []
        connected = False
        try:
            api = self._pytdx_connect()
            connected = True
            for market in [0, 1]:
                start = 0
                while True:
                    batch = api.get_security_list(market, start)
                    if batch is None or len(batch) == 0:
                        break
                    rows.extend(batch)
                    if len(batch) < 1000:
                        break
                    start += 1000
        except Exception as e:
            logger.warning(f"get_stock_list via pytdx failed: {e}")
            return None
        finally:
            if connected:
                self._pytdx_disconnect()

        if rows:
            df = pd.DataFrame(rows)
            for _, r in df.iterrows():
                c = str(r.get("code", ""))
                n = str(r.get("name", ""))
                if c and n:
                    self._stock_name_cache[c] = n
            self._stock_list_cache = df
            return df
        return None

    # ------------------------------------------------------------------
    # BaseFetcher optional: indices
    # ------------------------------------------------------------------

    _CN_INDICES = {
        "sh000001": "上证指数",
        "sz399001": "深证成指",
        "sh000300": "沪深300",
        "sz399006": "创业板指",
        "sh000688": "科创50",
        "sh000905": "中证500",
    }

    def get_main_indices(self, region: str = "cn") -> Optional[List[Dict[str, Any]]]:
        if region != "cn":
            return None
        try:
            codes = list(self._CN_INDICES.keys())
            raw = layer1_market.tencent_quote(codes)
            result = []
            for key, name in self._CN_INDICES.items():
                code = key[2:]
                q = raw.get(code, {})
                result.append({
                    "code": code,
                    "name": name,
                    "current": q.get("price", 0),
                    "change": q.get("change_amt", 0),
                    "change_pct": q.get("change_pct", 0),
                    "volume": 0,
                    "amount": q.get("amount_wan", 0) * 10000,
                })
            return result
        except Exception as e:
            logger.warning(f"Main indices failed: {e}")
            return None

    # ------------------------------------------------------------------
    # BaseFetcher optional: market stats / sector / concept / hot / limit-up
    # ------------------------------------------------------------------

    def get_sector_rankings(
        self, n: int = 5
    ) -> Optional[Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]:
        try:
            data = layer3_signals.industry_comparison(top_n=n)
            return data.get("top", []), data.get("bottom", [])
        except Exception:
            return None

    def get_concept_rankings(
        self, n: int = 5
    ) -> Optional[Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]:
        return self.get_sector_rankings(n)

    def get_hot_stocks(self, n: int = 10) -> Optional[List[Dict[str, Any]]]:
        try:
            df = layer3_signals.ths_hot_reason()
            if df.empty:
                return None
            df_sorted = df.sort_values("涨幅%", ascending=False) if "涨幅%" in df.columns else df
            result: List[Dict[str, Any]] = []
            for _, row in df_sorted.head(n).iterrows():
                result.append({
                    "code": str(row.get("代码", "")),
                    "name": str(row.get("名称", "")),
                    "change_pct": row.get("涨幅%", 0),
                    "reason": str(row.get("题材归因", "")),
                })
            return result
        except Exception:
            return None

    def get_limit_up_pool(
        self, date: Optional[str] = None, n: int = 20
    ) -> Optional[List[Dict[str, Any]]]:
        try:
            data = layer3_signals.daily_dragon_tiger(trade_date=date)
            stocks = data.get("stocks", [])
            # Filter for limit-up (>= 9.5%) and sort by net buy
            limit_up = [s for s in stocks if s.get("change_pct", 0) >= 9.5]
            limit_up.sort(key=lambda x: x.get("net_buy_wan", 0), reverse=True)
            return limit_up[:n]
        except Exception:
            return None

    # ==================================================================
    # a-stock-data exclusive methods (beyond BaseFetcher contract)
    # ==================================================================

    # ---- Layer 2: Research ----

    def get_reports(self, code: str, max_pages: int = 5) -> List[Dict[str, Any]]:
        """Eastmoney research report list."""
        return layer2_research.eastmoney_reports(code, max_pages=max_pages)

    def get_eps_forecast(self, code: str) -> pd.DataFrame:
        """THS institutional consensus EPS forecast."""
        return layer2_research.ths_eps_forecast(code)

    def search_reports_nl(self, query: str, channel: str = "report", size: int = 50) -> List[Dict[str, Any]]:
        """iwencai NL semantic report search."""
        return layer2_research.iwencai_search(query, channel=channel, size=size)

    # ---- Layer 3: Signals ----

    def get_hot_stocks_with_reason(self, date: Optional[str] = None) -> pd.DataFrame:
        """THS daily hot stocks with reason tags."""
        return layer3_signals.ths_hot_reason(date)

    def get_northbound_flow(self) -> pd.DataFrame:
        """Real-time northbound minute-level flow."""
        return layer3_signals.hsgt_realtime()

    def get_concept_blocks(self, code: str) -> Dict[str, Any]:
        """Baidu concept block attribution."""
        return layer3_signals.baidu_concept_blocks(code)

    def get_fund_flow_minute(self, code: str) -> List[Dict[str, Any]]:
        """Minute-level fund flow (today)."""
        return layer3_signals.eastmoney_fund_flow_minute(code)

    def get_dragon_tiger_board(
        self, code: str, trade_date: Optional[str] = None, look_back: int = 30
    ) -> Dict[str, Any]:
        """Individual stock dragon tiger board records + seats."""
        if trade_date is None:
            trade_date = datetime.now().strftime("%Y-%m-%d")
        return layer3_signals.dragon_tiger_board(code, trade_date, look_back=look_back)

    def get_daily_dragon_tiger(
        self, trade_date: Optional[str] = None, min_net_buy: Optional[float] = None
    ) -> Dict[str, Any]:
        """Full-market daily dragon tiger board."""
        return layer3_signals.daily_dragon_tiger(
            trade_date=trade_date, min_net_buy=min_net_buy
        )

    def get_lockup_expiry(
        self, code: str, trade_date: Optional[str] = None, forward_days: int = 90
    ) -> Dict[str, Any]:
        """Lockup expiry calendar."""
        if trade_date is None:
            trade_date = datetime.now().strftime("%Y-%m-%d")
        return layer3_signals.lockup_expiry(
            code, trade_date, forward_days=forward_days
        )

    def get_industry_comparison(self, top_n: int = 20) -> Dict[str, Any]:
        """Full-market industry sector ranking."""
        return layer3_signals.industry_comparison(top_n=top_n)

    # ---- Layer 4: Capital ----

    def get_margin_trading(self, code: str, page_size: int = 30) -> List[Dict[str, Any]]:
        """Margin trading details."""
        return layer4_capital.margin_trading(code, page_size=page_size)

    def get_block_trade(self, code: str, page_size: int = 20) -> List[Dict[str, Any]]:
        """Block trade records."""
        return layer4_capital.block_trade(code, page_size=page_size)

    def get_holder_num_change(self, code: str, page_size: int = 10) -> List[Dict[str, Any]]:
        """Shareholder count changes (chip concentration)."""
        return layer4_capital.holder_num_change(code, page_size=page_size)

    def get_dividend_history(self, code: str, page_size: int = 20) -> List[Dict[str, Any]]:
        """Historical dividend records."""
        return layer4_capital.dividend_history(code, page_size=page_size)

    def get_fund_flow_120d(self, code: str) -> List[Dict[str, Any]]:
        """120-day daily fund flow."""
        return layer4_capital.stock_fund_flow_120d(code)

    # ---- Layer 5: News ----

    def get_stock_news(self, code: str, page_size: int = 20) -> List[Dict[str, Any]]:
        """Eastmoney per-stock news."""
        return layer5_news.eastmoney_stock_news(code, page_size=page_size)

    def get_telegraph(self, page_size: int = 50) -> List[Dict[str, Any]]:
        """CLS market-wide telegraph."""
        return layer5_news.cls_telegraph(page_size=page_size)

    def get_global_news(self, page_size: int = 50) -> List[Dict[str, Any]]:
        """Eastmoney 7x24 global financial news."""
        return layer5_news.eastmoney_global_news(page_size=page_size)

    # ---- Layer 6: Fundamentals ----

    def get_stock_info(self, code: str) -> Dict[str, Any]:
        """Eastmoney stock fundamental info."""
        return layer6_fundamentals.eastmoney_stock_info(code)

    def get_financial_report(
        self, code: str, report_type: str = "lrb"
    ) -> List[Dict[str, Any]]:
        """Sina financial statements (fzb/lrb/llb)."""
        return layer6_fundamentals.sina_financial_report(code, report_type=report_type)

    # ---- Layer 7: Filings ----

    def get_announcements(self, code: str, page_size: int = 30) -> List[Dict[str, Any]]:
        """cninfo full-text announcements."""
        return layer7_filings.cninfo_announcements(code, page_size=page_size)

    # ---- mootdx direct ----

    def get_mootdx_finance(self, code: str) -> Optional[Dict[str, Any]]:
        """mootdx 37-field quarterly financial snapshot."""
        client = self._get_mootdx_client()
        if client is None:
            return None
        try:
            return client.finance(symbol=code)
        except Exception as e:
            logger.warning(f"mootdx finance failed for {code}: {e}")
            return None

    def get_mootdx_f10(self, code: str, category: str = "最新提示") -> Optional[str]:
        """mootdx F10 company text (9 categories)."""
        client = self._get_mootdx_client()
        if client is None:
            return None
        try:
            return client.F10(symbol=code, name=category)
        except Exception as e:
            logger.warning(f"mootdx F10/{category} failed for {code}: {e}")
            return None
