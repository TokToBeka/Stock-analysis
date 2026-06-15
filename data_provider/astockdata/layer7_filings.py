# -*- coding: utf-8 -*-
"""Layer 7: Filings / announcements — cninfo (巨潮) full-text search."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List

import requests

from .utils import UA

logger = logging.getLogger(__name__)


def _cninfo_ts_to_date(ts: Any) -> str:
    """Convert cninfo announcementTime (Unix ms) to YYYY-MM-DD string."""
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d")
    return str(ts)[:10] if ts else ""


def cninfo_announcements(code: str, page_size: int = 30) -> List[Dict[str, Any]]:
    """cninfo (巨潮) full-text announcement search.

    Returns: [{title, type, date, url}]
    """
    url = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
    if code.startswith("6"):
        org_id = f"gssh0{code}"
    elif code.startswith(("8", "4")):
        org_id = f"gsbj0{code}"
    else:
        org_id = f"gssz0{code}"

    payload = {
        "stock": f"{code},{org_id}",
        "tabName": "fulltext",
        "pageSize": str(page_size),
        "pageNum": "1",
        "column": "",
        "category": "",
        "plate": "",
        "seDate": "",
        "searchkey": "",
        "secid": "",
        "sortName": "",
        "sortType": "",
        "isHLtitle": "true",
    }
    headers = {
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": "https://www.cninfo.com.cn/new/disclosure",
        "Origin": "https://www.cninfo.com.cn",
    }
    try:
        r = requests.post(url, data=payload, headers=headers, timeout=15)
        d = r.json()
    except Exception as e:
        logger.warning(f"cninfo announcements request failed: {e}")
        return []

    rows: List[Dict[str, Any]] = []
    for item in d.get("announcements", []) or []:
        rows.append({
            "title": item.get("announcementTitle", ""),
            "type": item.get("announcementTypeName", ""),
            "date": _cninfo_ts_to_date(item.get("announcementTime")),
            "url": (
                f"https://www.cninfo.com.cn/new/disclosure/detail"
                f"?annoId={item.get('announcementId', '')}"
            ),
        })
    return rows
