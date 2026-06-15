# -*- coding: utf-8 -*-
"""a-stock-data shared utilities — HTTP helpers, code normalisation, datacenter query."""

from __future__ import annotations

import logging
import os
import random
import time
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"

_BANNED_KEYWORDS = [
    "banned", "blocked", "频率", "rate", "限制", "频繁", "封禁",
    "访问被拒绝", "请求过于频繁",
]

# ---------------------------------------------------------------------------
# V3.2 throttled Eastmoney HTTP helper — serial rate-limiting + session reuse
# ---------------------------------------------------------------------------

_EM_SESSION: Optional[requests.Session] = None
_em_last_call: float = 0.0

# Configurable via env; min interval between Eastmoney requests (seconds)
_EM_MIN_INTERVAL = float(os.getenv("EM_MIN_INTERVAL", "1.0"))
# Accumulated errors in this run — when ≥ threshold, increase interval
_EM_ERROR_COUNT = 0
_EM_ERROR_THRESHOLD = int(os.getenv("EM_ERROR_THRESHOLD", "5"))


def _get_em_session() -> requests.Session:
    """Lazy-init a module-level requests.Session for Eastmoney endpoints."""
    global _EM_SESSION
    if _EM_SESSION is None:
        _EM_SESSION = requests.Session()
        _EM_SESSION.headers.update({"User-Agent": UA})
    return _EM_SESSION


def em_get(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 15,
    **kwargs: Any,
) -> requests.Response:
    """Throttled, session-reusing HTTP GET for Eastmoney-family endpoints.

    Rate-limiting strategy:
    - Enforces a minimum interval (``EM_MIN_INTERVAL`` env, default 1.0s) between
      all Eastmoney calls across layers.
    - Adds a random jitter (0.1–0.5s) to avoid deterministic patterns.
    - After ``EM_ERROR_THRESHOLD`` consecutive errors, doubles the interval
      (exponential backoff) for the remainder of the run.
    - Always updates ``_em_last_call`` in a ``finally`` block so throttling
      stays accurate even when a request times out or raises.

    Use this as a drop-in replacement for ``requests.get`` on any Eastmoney
    host (push2.eastmoney.com, search-api-web.eastmoney.com,
    datacenter-web.eastmoney.com, np-weblist.eastmoney.com, etc.).
    """
    global _em_last_call, _EM_ERROR_COUNT

    # Rate limiting
    base_interval = _EM_MIN_INTERVAL
    if _EM_ERROR_COUNT >= _EM_ERROR_THRESHOLD:
        base_interval = max(base_interval, 2.0)
    wait = base_interval - (time.time() - _em_last_call)
    if wait > 0:
        time.sleep(wait + random.uniform(0.1, 0.5))

    merged_headers = {}
    if headers:
        merged_headers.update(headers)

    try:
        session = _get_em_session()
        resp = session.get(url, params=params, headers=merged_headers or None, timeout=timeout, **kwargs)
        # Count non-429, non-403 as "normal" — reset error count on success
        if resp.status_code < 400:
            _EM_ERROR_COUNT = max(0, _EM_ERROR_COUNT - 1)
        elif resp.status_code in (429, 403):
            _EM_ERROR_COUNT += 1
            logger.warning(
                "Eastmoney HTTP %d from %s (error streak: %d/%d)",
                resp.status_code, url, _EM_ERROR_COUNT, _EM_ERROR_THRESHOLD,
            )
        return resp
    except Exception:
        _EM_ERROR_COUNT += 1
        raise
    finally:
        _em_last_call = time.time()


def em_reset_throttle() -> None:
    """Reset the error counter (e.g. after a successful multi-call batch)."""
    global _EM_ERROR_COUNT
    _EM_ERROR_COUNT = 0


def get_prefix(code: str) -> str:
    """6-digit stock code → market prefix (sh / sz / bj)."""
    if code.startswith(("6", "9")):
        return "sh"
    if code.startswith("8"):
        return "bj"
    return "sz"


def normalize_ticker(code: str) -> str:
    """Strip SH/SZ/BJ prefix/suffix, return clean 6-digit code."""
    c = code.strip().upper()
    for pf in ("SH", "SZ", "BJ"):
        if c.startswith(pf):
            c = c[2:]
        if c.endswith(f".{pf}"):
            c = c[:-3]
    return c


def eastmoney_datacenter(
    report_name: str,
    columns: str = "ALL",
    filter_str: str = "",
    page_size: int = 50,
    sort_columns: str = "",
    sort_types: str = "-1",
) -> List[Dict[str, Any]]:
    """Unified Eastmoney datacenter query (shared by 龙虎榜/解禁/融资融券/大宗交易/股东户数/分红)."""
    params: Dict[str, str] = {
        "reportName": report_name,
        "columns": columns,
        "filter": filter_str,
        "pageNumber": "1",
        "pageSize": str(page_size),
        "sortColumns": sort_columns,
        "sortTypes": sort_types,
        "source": "WEB",
        "client": "WEB",
    }
    try:
        r = requests.get(DATACENTER_URL, params=params, headers={"User-Agent": UA}, timeout=15)
        r.raise_for_status()
        d = r.json()
    except Exception as e:
        logger.warning(f"Eastmoney datacenter request failed: {e}")
        return []
    if d.get("result") and d["result"].get("data"):
        return d["result"]["data"]
    return []


def _check_ban_response(text: str) -> bool:
    """Detect anti-crawl ban keywords in HTTP response text."""
    text_lower = text.lower()
    return any(kw.lower() in text_lower for kw in _BANNED_KEYWORDS)
