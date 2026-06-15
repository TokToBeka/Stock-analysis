# -*- coding: utf-8 -*-
"""Layer 6: Fundamental data — Eastmoney stock info, Sina financial statements."""

from __future__ import annotations

import logging
from typing import Any, Dict, List

import requests

from .utils import UA

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 6.3 东财个股基本面
# ---------------------------------------------------------------------------


def eastmoney_stock_info(code: str) -> Dict[str, Any]:
    """Eastmoney stock fundamental info (push2 API).

    Returns: {code, name, industry, total_shares, float_shares, mcap,
              float_mcap, list_date, price}
    """
    market_code = "1" if code.startswith("6") else "0"
    url = "https://push2.eastmoney.com/api/qt/stock/get"
    params = {
        "fltt": "2",
        "invt": "2",
        "fields": "f57,f58,f84,f85,f127,f116,f117,f189,f43",
        "secid": f"{market_code}.{code}",
    }
    headers = {"User-Agent": UA}
    try:
        r = requests.get(url, params=params, headers=headers, timeout=10)
        d = r.json().get("data", {})
    except Exception as e:
        logger.warning(f"Eastmoney stock info request failed: {e}")
        return {}

    return {
        "code": d.get("f57", ""),
        "name": d.get("f58", ""),
        "industry": d.get("f127", ""),
        "total_shares": d.get("f84", 0),
        "float_shares": d.get("f85", 0),
        "mcap": d.get("f116", 0),
        "float_mcap": d.get("f117", 0),
        "list_date": str(d.get("f189", "")),
        "price": d.get("f43", 0),
    }


# ---------------------------------------------------------------------------
# 6.4 新浪财报三表
# ---------------------------------------------------------------------------


def sina_financial_report(
    code: str, report_type: str = "lrb"
) -> List[Dict[str, Any]]:
    """Sina financial statements.

    Args:
        code: 6-digit stock code.
        report_type: "fzb" (balance sheet) / "lrb" (income statement) /
                     "llb" (cash flow statement).

    Returns: list of dicts (Chinese keys like 报告日, 净利润, etc.) for last
             ~20 reporting periods.
    """
    prefix = "sh" if code.startswith("6") else "sz"
    paper_code = f"{prefix}{code}"
    url = "https://quotes.sina.cn/cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022"
    params = {
        "paperCode": paper_code,
        "source": report_type,
        "type": "0",
        "page": "1",
        "num": "20",
    }
    headers = {"User-Agent": UA}
    try:
        r = requests.get(url, params=params, headers=headers, timeout=15)
        d = r.json()
    except Exception as e:
        logger.warning(f"Sina financial report request failed: {e}")
        return []

    result = d.get("result", {}).get("data", {})
    items = result.get(report_type, [])
    if isinstance(items, list):
        return items
    return []
