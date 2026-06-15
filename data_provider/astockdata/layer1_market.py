# -*- coding: utf-8 -*-
"""Layer 1: Market data — Tencent quote, Baidu K-line with MA."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import requests

from .utils import UA, get_prefix

logger = logging.getLogger(__name__)


def tencent_quote(codes: List[str]) -> Dict[str, Dict[str, Any]]:
    """Batch Tencent Finance real-time quotes.

    Returns per-code dict with: name, price, pe_ttm, pb, mcap_yi,
    float_mcap_yi, turnover_pct, vol_ratio, limit_up, limit_down,
    open, high, low, last_close, change_amt, change_pct, amount_wan,
    amplitude_pct, pe_static.

    Also supports index codes (000001=SZSE, 000300=CSI300, 399006=ChiNext)
    and ETF codes (510050, 510300).
    """
    prefixed = []
    for c in codes:
        prefixed.append(f"{get_prefix(c)}{c}")

    url = f"https://qt.gtimg.cn/q={','.join(prefixed)}"
    headers = {"User-Agent": UA}
    try:
        r = requests.get(url, headers=headers, timeout=10)
        r.encoding = "gbk"
        # Some responses may be utf-8
        try:
            data = r.text
        except UnicodeDecodeError:
            r.encoding = "utf-8"
            data = r.text
    except Exception as e:
        logger.warning(f"Tencent quote request failed: {e}")
        return {}

    result: Dict[str, Dict[str, Any]] = {}
    for line in data.strip().split(";"):
        if not line.strip() or "=" not in line or '"' not in line:
            continue
        key = line.split("=")[0].split("_")[-1]
        vals = line.split('"')[1].split("~")
        if len(vals) < 53:
            continue
        code = key[2:]
        result[code] = {
            "name": vals[1],
            "price": float(vals[3]) if vals[3] else 0.0,
            "last_close": float(vals[4]) if vals[4] else 0.0,
            "open": float(vals[5]) if vals[5] else 0.0,
            "change_amt": float(vals[31]) if vals[31] else 0.0,
            "change_pct": float(vals[32]) if vals[32] else 0.0,
            "high": float(vals[33]) if vals[33] else 0.0,
            "low": float(vals[34]) if vals[34] else 0.0,
            "amount_wan": float(vals[37]) if vals[37] else 0.0,
            "turnover_pct": float(vals[38]) if vals[38] else 0.0,
            "pe_ttm": float(vals[39]) if vals[39] else 0.0,
            "amplitude_pct": float(vals[43]) if vals[43] else 0.0,
            "mcap_yi": float(vals[44]) if vals[44] else 0.0,
            "float_mcap_yi": float(vals[45]) if vals[45] else 0.0,
            "pb": float(vals[46]) if vals[46] else 0.0,
            "limit_up": float(vals[47]) if vals[47] else 0.0,
            "limit_down": float(vals[48]) if vals[48] else 0.0,
            "vol_ratio": float(vals[49]) if vals[49] else 0.0,
            "pe_static": float(vals[52]) if vals[52] else 0.0,
        }
    return result


def baidu_kline_with_ma(code: str, start_time: str = "") -> Dict[str, Any]:
    """Baidu Stock K-line with MA5/MA10/MA20 pre-computed.

    Returns: {"keys": [...], "rows": [...]} where keys include
    time, open, close, high, low, volume, amount, ma5avgprice, ma10avgprice, ma20avgprice.
    """
    url = "https://finance.pae.baidu.com/selfselect/getstockquotation"
    params = {
        "all": "1",
        "isIndex": "false",
        "isBk": "false",
        "isBlock": "false",
        "isFutures": "false",
        "isStock": "true",
        "newFormat": "1",
        "group": "quotation_kline_ab",
        "finClientType": "pc",
        "code": code,
        "start_time": start_time,
        "ktype": "1",
    }
    headers = {
        "User-Agent": UA,
        "Accept": "application/vnd.finance-web.v1+json",
        "Origin": "https://gushitong.baidu.com",
        "Referer": "https://gushitong.baidu.com/",
    }
    try:
        r = requests.get(url, params=params, headers=headers, timeout=10)
        d = r.json()
    except Exception as e:
        logger.warning(f"Baidu K-line request failed: {e}")
        return {"keys": [], "rows": []}

    result = d.get("Result", {})
    md = result.get("newMarketData", {})
    return {
        "keys": md.get("keys", []),
        "rows": md.get("marketData", "").split(";"),
    }
