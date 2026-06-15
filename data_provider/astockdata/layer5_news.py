# -*- coding: utf-8 -*-
"""Layer 5: News — Eastmoney stock news, CLS telegraph, Eastmoney global news."""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any, Dict, List

import requests

from .utils import UA, em_get

logger = logging.getLogger(__name__)


def _extract_cms_articles(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    cms_articles = payload.get("result", {}).get("cmsArticleWebOld", [])
    if isinstance(cms_articles, list):
        return [item for item in cms_articles if isinstance(item, dict)]
    if isinstance(cms_articles, dict):
        article_list = cms_articles.get("list", [])
        if isinstance(article_list, list):
            return [item for item in article_list if isinstance(item, dict)]
    return []

# ---------------------------------------------------------------------------
# 5.1 东财个股新闻
# ---------------------------------------------------------------------------


def eastmoney_stock_news(code: str, page_size: int = 20) -> List[Dict[str, Any]]:
    """Eastmoney per-stock news (JSONP interface).

    Returns: [{title, content, time, source, url}]
    """
    cb = "jQuery_news"
    url = "https://search-api-web.eastmoney.com/search/jsonp"
    inner = json.dumps({
        "uid": "",
        "keyword": code,
        "type": ["cmsArticleWebOld"],
        "client": "web",
        "clientType": "web",
        "clientVersion": "curr",
        "param": {
            "cmsArticleWebOld": {
                "searchScope": "default",
                "sort": "default",
                "pageIndex": 1,
                "pageSize": page_size,
                "preTag": "",
                "postTag": "",
            }
        },
    }, separators=(",", ":"))
    params = {"cb": cb, "param": inner}
    headers = {
        "User-Agent": UA,
        "Referer": "https://so.eastmoney.com/",
    }
    try:
        r = em_get(url, params=params, headers=headers, timeout=15)
        text = r.text
    except Exception as e:
        logger.warning(f"Eastmoney stock news request failed: {e}")
        return []

    try:
        json_str = text[text.index("(") + 1 : text.rindex(")")]
        d = json.loads(json_str)
    except (ValueError, KeyError, json.JSONDecodeError) as e:
        logger.warning(f"Eastmoney stock news JSONP parse failed: {e}")
        return []

    rows: List[Dict[str, Any]] = []
    articles = _extract_cms_articles(d)
    for a in articles:
        rows.append({
            "title": re.sub(r"<[^>]+>", "", a.get("title", "")),
            "content": re.sub(r"<[^>]+>", "", a.get("content", ""))[:200],
            "time": a.get("date", ""),
            "source": a.get("mediaName", ""),
            "url": a.get("url", ""),
        })
    return rows


# ---------------------------------------------------------------------------
# 5.2 财联社快讯
# ---------------------------------------------------------------------------


def cls_telegraph(page_size: int = 50) -> List[Dict[str, Any]]:
    """Cailian Press telegraph (market-wide real-time flashes).

    Returns: [{title, content, time}]
    """
    url = "https://www.cls.cn/nodeapi/telegraphList"
    params = {"rn": str(page_size), "page": "1"}
    headers = {
        "User-Agent": UA,
        "Referer": "https://www.cls.cn/",
    }
    try:
        r = requests.get(url, params=params, headers=headers, timeout=10)
        d = r.json()
    except Exception as e:
        logger.warning(f"CLS telegraph request failed: {e}")
        return []

    rows: List[Dict[str, Any]] = []
    for item in d.get("data", {}).get("roll_data", []):
        rows.append({
            "title": item.get("title", "") or item.get("brief", ""),
            "content": item.get("content", "") or item.get("brief", ""),
            "time": item.get("ctime", ""),
        })
    return rows


# ---------------------------------------------------------------------------
# 5.3 东财全球资讯 (7x24)
# ---------------------------------------------------------------------------


def eastmoney_global_news(page_size: int = 50) -> List[Dict[str, Any]]:
    """Eastmoney global financial news (7x24 rolling).

    Returns: [{title, summary, time}]
    """
    url = "https://np-weblist.eastmoney.com/comm/web/getFastNewsList"
    params = {
        "client": "web",
        "biz": "web_724",
        "fastColumn": "102",
        "sortEnd": "",
        "pageSize": str(page_size),
        "req_trace": str(uuid.uuid4()),
    }
    headers = {
        "User-Agent": UA,
        "Referer": "https://kuaixun.eastmoney.com/",
    }
    try:
        r = em_get(url, params=params, headers=headers, timeout=10)
        d = r.json()
    except Exception as e:
        logger.warning(f"Eastmoney global news request failed: {e}")
        return []

    rows: List[Dict[str, Any]] = []
    for item in d.get("data", {}).get("fastNewsList", []):
        rows.append({
            "title": item.get("title", ""),
            "summary": (item.get("summary", "") or "")[:200],
            "time": item.get("showTime", ""),
        })
    return rows
