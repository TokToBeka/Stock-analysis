# -*- coding: utf-8 -*-
"""Layer 4: Capital / ownership layer — margin trading, block trades,
shareholder count, dividend history, 120-day fund flow."""

from __future__ import annotations

import logging
from typing import Any, Dict, List

import requests

from .utils import UA, eastmoney_datacenter

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 4.1 融资融券明细
# ---------------------------------------------------------------------------


def margin_trading(code: str, page_size: int = 30) -> List[Dict[str, Any]]:
    """Margin trading details (daily).

    Returns: [{date, rzye(融资余额), rzmre(融资买入), rzche(融资偿还),
              rqye(融券余额), rqmcl(融券卖出), rqchl(融券偿还), rzrqye(合计)}]
    """
    data = eastmoney_datacenter(
        "RPTA_WEB_RZRQ_GGMX",
        filter_str=f'(SCODE="{code}")',
        page_size=page_size,
        sort_columns="DATE",
        sort_types="-1",
    )
    rows: List[Dict[str, Any]] = []
    for row in data:
        rows.append({
            "date": str(row.get("DATE", ""))[:10],
            "rzye": row.get("RZYE", 0),
            "rzmre": row.get("RZMRE", 0),
            "rzche": row.get("RZCHE", 0),
            "rqye": row.get("RQYE", 0),
            "rqmcl": row.get("RQMCL", 0),
            "rqchl": row.get("RQCHL", 0),
            "rzrqye": row.get("RZRQYE", 0),
        })
    return rows


# ---------------------------------------------------------------------------
# 4.2 大宗交易
# ---------------------------------------------------------------------------


def block_trade(code: str, page_size: int = 20) -> List[Dict[str, Any]]:
    """Block trade records.

    Returns: [{date, price, close, premium_pct, vol, amount, buyer, seller}]
    """
    data = eastmoney_datacenter(
        "RPT_DATA_BLOCKTRADE",
        filter_str=f'(SECURITY_CODE="{code}")',
        page_size=page_size,
        sort_columns="TRADE_DATE",
        sort_types="-1",
    )
    rows: List[Dict[str, Any]] = []
    for row in data:
        close = row.get("CLOSE_PRICE") or 0
        deal_price = row.get("DEAL_PRICE") or 0
        premium = ((deal_price / close - 1) * 100) if close else 0
        rows.append({
            "date": str(row.get("TRADE_DATE", ""))[:10],
            "price": deal_price,
            "close": close,
            "premium_pct": round(premium, 2),
            "vol": row.get("DEAL_VOLUME", 0),
            "amount": row.get("DEAL_AMT", 0),
            "buyer": row.get("BUYER_NAME", ""),
            "seller": row.get("SELLER_NAME", ""),
        })
    return rows


# ---------------------------------------------------------------------------
# 4.3 股东户数变化
# ---------------------------------------------------------------------------


def holder_num_change(code: str, page_size: int = 10) -> List[Dict[str, Any]]:
    """Shareholder count changes (quarterly) — chip concentration signal.

    Returns: [{date, holder_num, change_num, change_ratio, avg_shares}]
    """
    data = eastmoney_datacenter(
        "RPT_HOLDERNUMLATEST",
        filter_str=f'(SECURITY_CODE="{code}")',
        page_size=page_size,
        sort_columns="END_DATE",
        sort_types="-1",
    )
    rows: List[Dict[str, Any]] = []
    for row in data:
        rows.append({
            "date": str(row.get("END_DATE", ""))[:10],
            "holder_num": row.get("HOLDER_NUM", 0),
            "change_num": row.get("HOLDER_NUM_CHANGE", 0),
            "change_ratio": row.get("HOLDER_NUM_RATIO", 0),
            "avg_shares": row.get("AVG_FREE_SHARES", 0),
        })
    return rows


# ---------------------------------------------------------------------------
# 4.4 分红送转历史
# ---------------------------------------------------------------------------


def dividend_history(code: str, page_size: int = 20) -> List[Dict[str, Any]]:
    """Historical dividend / bonus / transfer records.

    Returns: [{date, bonus_rmb(每股派息), transfer_ratio(每10股转增),
              bonus_ratio(每10股送股), plan(进度)}]
    """
    data = eastmoney_datacenter(
        "RPT_SHAREBONUS_DET",
        filter_str=f'(SECURITY_CODE="{code}")',
        page_size=page_size,
        sort_columns="EX_DIVIDEND_DATE",
        sort_types="-1",
    )
    rows: List[Dict[str, Any]] = []
    for row in data:
        rows.append({
            "date": str(row.get("EX_DIVIDEND_DATE", ""))[:10],
            "bonus_rmb": row.get("PRETAX_BONUS_RMB", 0),
            "transfer_ratio": row.get("TRANSFER_RATIO", 0),
            "bonus_ratio": row.get("BONUS_RATIO", 0),
            "plan": row.get("ASSIGN_PROGRESS", ""),
        })
    return rows


# ---------------------------------------------------------------------------
# 4.5 个股资金流 120日（日级）
# ---------------------------------------------------------------------------

PUSH2HIS_FFLOW_URL = "https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get"


def stock_fund_flow_120d(code: str) -> List[Dict[str, Any]]:
    """Stock fund flow (daily, last 120 trading days).

    Returns: [{date, main_net, small_net, mid_net, large_net, super_net}]
    Unit: yuan.
    """
    market_code = "1" if code.startswith("6") else "0"
    params = {
        "secid": f"{market_code}.{code}",
        "fields1": "f1,f2,f3,f7",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65",
        "lmt": "120",
    }
    headers = {
        "User-Agent": UA,
        "Referer": "https://quote.eastmoney.com/",
        "Origin": "https://quote.eastmoney.com",
    }
    try:
        r = requests.get(PUSH2HIS_FFLOW_URL, params=params, headers=headers, timeout=15)
        d = r.json()
    except Exception as e:
        logger.warning(f"120d fund flow request failed: {e}")
        return []

    klines = d.get("data", {}).get("klines", [])
    rows: List[Dict[str, Any]] = []
    for line in klines:
        parts = line.split(",")
        if len(parts) >= 7:
            rows.append({
                "date": parts[0],
                "main_net": float(parts[1]) if parts[1] != "-" else 0.0,
                "small_net": float(parts[2]) if parts[2] != "-" else 0.0,
                "mid_net": float(parts[3]) if parts[3] != "-" else 0.0,
                "large_net": float(parts[4]) if parts[4] != "-" else 0.0,
                "super_net": float(parts[5]) if parts[5] != "-" else 0.0,
            })
    return rows
