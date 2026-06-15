# -*- coding: utf-8 -*-
"""Layer 3: Signal data — hot stocks, northbound flow, concept blocks, fund flow,
dragon tiger board, lockup expiry, industry rankings, daily dragon tiger."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import date as _date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import requests

from .utils import UA, eastmoney_datacenter, get_prefix

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 3.1 同花顺热点 — daily strong stocks + theme attribution tags
# ---------------------------------------------------------------------------

THS_HOT_URL = "http://zx.10jqka.com.cn/event/api/getharden/date/{date}/orderby/date/orderway/desc/charset/GBK/"


def ths_hot_reason(query_date: Optional[str] = None) -> pd.DataFrame:
    """TongHuaShun daily strong stocks with editor-curated reason tags.

    Returns DataFrame with ~125 stocks. Key column: 题材归因 (reason tags like
    "算力租赁+Token工厂+AI政务").
    """
    if query_date is None:
        query_date = _date.today().strftime("%Y-%m-%d")

    url = THS_HOT_URL.format(date=query_date)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/117.0.0.0 Safari/537.36"
        ),
    }
    try:
        r = requests.get(url, headers=headers, timeout=10)
        data = r.json()
    except Exception as e:
        logger.warning(f"THS hot reason request failed: {e}")
        return pd.DataFrame()

    if data.get("errocode", 0) != 0:
        logger.warning(f"THS hot reason error: {data.get('errormsg', '')}")
        return pd.DataFrame()

    rows = data.get("data") or []
    df = pd.DataFrame(rows)
    if df.empty:
        return df

    rename_map = {
        "name": "名称",
        "code": "代码",
        "reason": "题材归因",
        "close": "收盘价",
        "zhangdie": "涨跌额",
        "zhangfu": "涨幅%",
        "huanshou": "换手率%",
        "chengjiaoe": "成交额",
        "chengjiaoliang": "成交量",
        "ddejingliang": "大单净量",
        "market": "市场",
    }
    return df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})


# ---------------------------------------------------------------------------
# 3.2 同花顺北向资金 — minute-level northbound flows + local cache
# ---------------------------------------------------------------------------

HSGT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/117.0.0.0 Safari/537.36"
    ),
    "Host": "data.hexin.cn",
    "Referer": "https://data.hexin.cn/",
}
HSGT_URL = "https://data.hexin.cn/market/hsgtApi/method/dayChart/"


def hsgt_realtime() -> pd.DataFrame:
    """Real-time minute-level northbound flow (262 time points, 09:10–15:00).

    Returns DataFrame with columns: time, hgt_yi (沪股通累计净买入, 亿),
    sgt_yi (深股通累计净买入, 亿).
    """
    try:
        r = requests.get(HSGT_URL, headers=HSGT_HEADERS, timeout=10)
        d = r.json()
    except Exception as e:
        logger.warning(f"Northbound flow request failed: {e}")
        return pd.DataFrame()

    times = d.get("time", [])
    hgt = d.get("hgt", [])
    sgt = d.get("sgt", [])
    n = len(times)
    return pd.DataFrame({
        "time": times,
        "hgt_yi": list(hgt)[:n] + [None] * (n - len(hgt)),
        "sgt_yi": list(sgt)[:n] + [None] * (n - len(sgt)),
    })


def _northbound_cache_path() -> Path:
    p = Path.home() / ".tradingagents" / "cache" / "northbound_daily.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _save_northbound_snapshot(date_str: str, hgt_val: float, sgt_val: float) -> None:
    path = _northbound_cache_path()
    rows: Dict[str, str] = {}
    if path.exists():
        for line in path.read_text().strip().split("\n")[1:]:
            parts = line.split(",")
            if len(parts) == 3:
                rows[parts[0]] = line
    rows[date_str] = f"{date_str},{hgt_val},{sgt_val}"
    with open(path, "w") as f:
        f.write("date,hgt,sgt\n")
        for d in sorted(rows.keys()):
            f.write(rows[d] + "\n")


def _load_northbound_history(n: int = 20) -> pd.DataFrame:
    path = _northbound_cache_path()
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path).tail(n)


# ---------------------------------------------------------------------------
# 3.3 百度概念板块归属
# ---------------------------------------------------------------------------

_BAIDU_PAE_HEADERS = {
    "Host": "finance.pae.baidu.com",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/117.0.0.0",
    "Accept": "application/vnd.finance-web.v1+json",
    "Origin": "https://gushitong.baidu.com",
    "Referer": "https://gushitong.baidu.com/",
}


def baidu_concept_blocks(code: str) -> Dict[str, Any]:
    """Baidu concept block attribution for a stock.

    Returns: {industry: [...], concept: [...], region: [...], concept_tags: [...]}
    """
    url = (
        f"https://finance.pae.baidu.com/api/getrelatedblock"
        f"?code={code}&market=ab&typeCode=all&finClientType=pc"
    )
    try:
        r = requests.get(url, headers=_BAIDU_PAE_HEADERS, timeout=10)
        d = r.json()
    except Exception as e:
        logger.warning(f"Baidu concept blocks request failed: {e}")
        return {"industry": [], "concept": [], "region": [], "concept_tags": []}

    # ResultCode can be int 0 or string "0"
    if str(d.get("ResultCode", -1)) != "0":
        logger.warning(f"Baidu PAE error: {d}")
        return {"industry": [], "concept": [], "region": [], "concept_tags": []}

    result: Dict[str, Any] = {
        "industry": [],
        "concept": [],
        "region": [],
        "concept_tags": [],
    }
    for block in d.get("Result", []):
        block_type = block.get("type", "")
        for item in block.get("list", []):
            entry = {
                "name": item.get("name", ""),
                "change_pct": item.get("increase", ""),
                "desc": item.get("desc", ""),
            }
            if "行业" in block_type:
                result["industry"].append(entry)
            elif "概念" in block_type:
                result["concept"].append(entry)
                result["concept_tags"].append(entry["name"])
            elif "地域" in block_type:
                result["region"].append(entry)
    return result


# ---------------------------------------------------------------------------
# 3.4 东财 push2 — minute-level stock fund flow
# ---------------------------------------------------------------------------

PUSH2_FFLOW_URL = "https://push2.eastmoney.com/api/qt/stock/fflow/kline/get"


def eastmoney_fund_flow_minute(code: str) -> List[Dict[str, Any]]:
    """Minute-level fund flow (today, intraday).

    Returns list of {time, main_net, small_net, mid_net, large_net, super_net}.
    Unit: yuan.
    """
    secid = f"1.{code}" if code.startswith("6") else f"0.{code}"
    params = {
        "secid": secid,
        "klt": "1",
        "fields1": "f1,f2,f3,f7",
        "fields2": "f51,f52,f53,f54,f55,f56,f57",
    }
    headers = {
        "User-Agent": UA,
        "Referer": "https://quote.eastmoney.com/",
        "Origin": "https://quote.eastmoney.com",
    }
    try:
        r = requests.get(PUSH2_FFLOW_URL, params=params, headers=headers, timeout=10)
        d = r.json()
    except Exception as e:
        logger.warning(f"Fund flow minute request failed: {e}")
        return []

    rows: List[Dict[str, Any]] = []
    for line in d.get("data", {}).get("klines", []):
        parts = line.split(",")
        if len(parts) >= 6:
            rows.append({
                "time": parts[0],
                "main_net": float(parts[1]),
                "small_net": float(parts[2]),
                "mid_net": float(parts[3]),
                "large_net": float(parts[4]),
                "super_net": float(parts[5]),
            })
    return rows


# ---------------------------------------------------------------------------
# 3.5 龙虎榜席位 — individual stock dragon tiger board
# ---------------------------------------------------------------------------


def dragon_tiger_board(
    code: str, trade_date: str, look_back: int = 30
) -> Dict[str, Any]:
    """Dragon tiger board data for an individual stock.

    Returns: {records: [...], seats: {buy: [...], sell: [...]}, institution: {...}}
    """
    start = datetime.strptime(trade_date, "%Y-%m-%d") - timedelta(days=look_back)
    start_str = start.strftime("%Y-%m-%d")

    # 1. Appearance records
    records: List[Dict[str, Any]] = []
    data = eastmoney_datacenter(
        "RPT_DAILYBILLBOARD_DETAILSNEW",
        filter_str=f"(TRADE_DATE>='{start_str}')(TRADE_DATE<='{trade_date}')(SECURITY_CODE=\"{code}\")",
        page_size=50,
        sort_columns="TRADE_DATE",
        sort_types="-1",
    )
    for row in data:
        records.append({
            "date": str(row.get("TRADE_DATE", ""))[:10],
            "reason": row.get("EXPLANATION", ""),
            "net_buy": round((row.get("BILLBOARD_NET_AMT") or 0) / 10000, 1),
            "turnover": round(float(row.get("TURNOVERRATE") or 0), 2),
        })

    # 2. Buy/sell seats for latest appearance
    seats: Dict[str, Any] = {"buy": [], "sell": []}
    buy_data: List[Dict[str, Any]] = []
    sell_data: List[Dict[str, Any]] = []
    if records:
        latest_date = records[0]["date"]
        buy_data = eastmoney_datacenter(
            "RPT_BILLBOARD_DAILYDETAILSBUY",
            filter_str=f"(TRADE_DATE='{latest_date}')(SECURITY_CODE=\"{code}\")",
            page_size=10,
            sort_columns="BUY",
            sort_types="-1",
        )
        for row in buy_data[:5]:
            seats["buy"].append({
                "name": row.get("OPERATEDEPT_NAME", ""),
                "buy_amt": round((row.get("BUY") or 0) / 10000, 1),
                "sell_amt": round((row.get("SELL") or 0) / 10000, 1),
                "net": round((row.get("NET") or 0) / 10000, 1),
            })
        sell_data = eastmoney_datacenter(
            "RPT_BILLBOARD_DAILYDETAILSSELL",
            filter_str=f"(TRADE_DATE='{latest_date}')(SECURITY_CODE=\"{code}\")",
            page_size=10,
            sort_columns="SELL",
            sort_types="-1",
        )
        for row in sell_data[:5]:
            seats["sell"].append({
                "name": row.get("OPERATEDEPT_NAME", ""),
                "buy_amt": round((row.get("BUY") or 0) / 10000, 1),
                "sell_amt": round((row.get("SELL") or 0) / 10000, 1),
                "net": round((row.get("NET") or 0) / 10000, 1),
            })

    # 3. Institution statistics (OPERATEDEPT_CODE == "0")
    institution: Dict[str, float] = {"buy_amt": 0, "sell_amt": 0, "net_amt": 0}
    for detail_data, side in [(buy_data, "buy"), (sell_data, "sell")]:
        for row in detail_data:
            if str(row.get("OPERATEDEPT_CODE", "")) == "0":
                amt = (
                    (row.get("BUY") or 0)
                    if side == "buy"
                    else (row.get("SELL") or 0)
                )
                if side == "buy":
                    institution["buy_amt"] += amt
                else:
                    institution["sell_amt"] += amt
    institution["buy_amt"] = round(institution["buy_amt"] / 10000, 1)
    institution["sell_amt"] = round(institution["sell_amt"] / 10000, 1)
    institution["net_amt"] = round(institution["buy_amt"] - institution["sell_amt"], 1)

    return {"records": records, "seats": seats, "institution": institution}


# ---------------------------------------------------------------------------
# 3.6 限售解禁日历
# ---------------------------------------------------------------------------


def lockup_expiry(
    code: str, trade_date: str, forward_days: int = 90
) -> Dict[str, Any]:
    """Lockup expiry calendar.

    Returns: {history: [...], upcoming: [...]}
    """
    history: List[Dict[str, Any]] = []
    hdata = eastmoney_datacenter(
        "RPT_LIFT_STAGE",
        filter_str=f'(SECURITY_CODE="{code}")',
        page_size=15,
        sort_columns="FREE_DATE",
        sort_types="-1",
    )
    for row in hdata:
        history.append({
            "date": str(row.get("FREE_DATE", ""))[:10],
            "type": row.get("LIMITED_STOCK_TYPE", ""),
            "shares": row.get("FREE_SHARES_NUM", 0),
            "ratio": row.get("FREE_RATIO", 0),
        })

    end_date = datetime.strptime(trade_date, "%Y-%m-%d") + timedelta(days=forward_days)
    end_str = end_date.strftime("%Y-%m-%d")
    upcoming_data = eastmoney_datacenter(
        "RPT_LIFT_STAGE",
        filter_str=f'(SECURITY_CODE="{code}")(FREE_DATE>=\'{trade_date}\')(FREE_DATE<=\'{end_str}\')',
        page_size=20,
        sort_columns="FREE_DATE",
        sort_types="1",
    )
    upcoming: List[Dict[str, Any]] = []
    for row in upcoming_data:
        upcoming.append({
            "date": str(row.get("FREE_DATE", ""))[:10],
            "type": row.get("LIMITED_STOCK_TYPE", ""),
            "shares": row.get("FREE_SHARES_NUM", 0),
            "ratio": row.get("FREE_RATIO", 0),
        })

    return {"history": history, "upcoming": upcoming}


# ---------------------------------------------------------------------------
# 3.7 行业板块排名
# ---------------------------------------------------------------------------

INDUSTRY_URL = "https://push2.eastmoney.com/api/qt/clist/get"


def industry_comparison(top_n: int = 20) -> Dict[str, Any]:
    """Full-market industry sector ranking by daily change%.

    Returns: {top: [...], bottom: [...], total: int}
    """
    params = {
        "pn": "1",
        "pz": "100",
        "po": "1",
        "np": "1",
        "fltt": "2",
        "invt": "2",
        "fs": "m:90+t:2",
        "fields": "f2,f3,f4,f12,f13,f14,f104,f105,f128,f136,f140,f141,f207",
    }
    headers = {"User-Agent": UA}
    try:
        r = requests.get(INDUSTRY_URL, params=params, headers=headers, timeout=15)
        d = r.json()
    except Exception as e:
        logger.warning(f"Industry comparison request failed: {e}")
        return {"top": [], "bottom": [], "total": 0}

    items = d.get("data", {}).get("diff", [])
    if not items:
        return {"top": [], "bottom": [], "total": 0}

    rows = []
    for i, item in enumerate(items):
        rows.append({
            "rank": i + 1,
            "name": item.get("f14", ""),
            "change_pct": item.get("f3", 0),
            "code": item.get("f12", ""),
            "up_count": item.get("f104", 0),
            "down_count": item.get("f105", 0),
            "leader": item.get("f140", ""),
            "leader_change": item.get("f136", 0),
        })

    return {
        "top": rows[:top_n],
        "bottom": rows[-top_n:] if len(rows) >= top_n else rows,
        "total": len(rows),
    }


# ---------------------------------------------------------------------------
# 3.8 全市场龙虎榜
# ---------------------------------------------------------------------------


def daily_dragon_tiger(
    trade_date: Optional[str] = None, min_net_buy: Optional[float] = None
) -> Dict[str, Any]:
    """Full-market daily dragon tiger board summary.

    Args:
        trade_date: YYYY-MM-DD (default today).
        min_net_buy: minimum net buy in wan-yuan to filter.

    Returns: {date, total_records, stocks: [{code, name, reason, close,
              change_pct, net_buy_wan, buy_wan, sell_wan, turnover_pct}]}
    """
    if trade_date is None:
        trade_date = datetime.now().strftime("%Y-%m-%d")

    data = eastmoney_datacenter(
        "RPT_DAILYBILLBOARD_DETAILSNEW",
        filter_str=f"(TRADE_DATE>='{trade_date}')(TRADE_DATE<='{trade_date}')",
        page_size=500,
        sort_columns="BILLBOARD_NET_AMT",
        sort_types="-1",
    )
    if not data:
        return {
            "date": trade_date,
            "total_records": 0,
            "stocks": [],
            "note": "无数据（非交易日或盘后未更新）",
        }

    actual_date = str(data[0].get("TRADE_DATE", ""))[:10] if data else trade_date
    stocks: List[Dict[str, Any]] = []
    for row in data:
        net_buy = (row.get("BILLBOARD_NET_AMT") or 0) / 10000
        if min_net_buy is not None and net_buy < min_net_buy:
            continue
        stocks.append({
            "code": row.get("SECURITY_CODE", ""),
            "name": row.get("SECURITY_NAME_ABBR", ""),
            "reason": row.get("EXPLANATION", ""),
            "close": row.get("CLOSE_PRICE") or 0,
            "change_pct": round(float(row.get("CHANGE_RATE") or 0), 2),
            "net_buy_wan": round(net_buy, 1),
            "buy_wan": round((row.get("BILLBOARD_BUY_AMT") or 0) / 10000, 1),
            "sell_wan": round((row.get("BILLBOARD_SELL_AMT") or 0) / 10000, 1),
            "turnover_pct": round(float(row.get("TURNOVERRATE") or 0), 2),
        })
    return {"date": actual_date, "total_records": len(stocks), "stocks": stocks}


# ---------------------------------------------------------------------------
# 3.9 信号层组合: 题材热度分析
# ---------------------------------------------------------------------------


def theme_heat(date: Optional[str] = None) -> Dict[str, int]:
    """Count theme tag frequency from THS hot stocks reason column."""
    df = ths_hot_reason(date)
    all_tags: List[str] = []
    for r in df.get("题材归因", pd.Series(dtype=object)).dropna():
        tags = [t.strip() for t in str(r).split("+") if t.strip()]
        all_tags.extend(tags)
    return dict(Counter(all_tags).most_common(30))
