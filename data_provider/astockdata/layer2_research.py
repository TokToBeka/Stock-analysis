# -*- coding: utf-8 -*-
"""Layer 2: Research reports — Eastmoney report list + PDF download,
TongHuaShun consensus EPS forecast, iwencai NL semantic search."""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from io import StringIO
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import requests

from .utils import UA

logger = logging.getLogger(__name__)

REPORT_API = "https://reportapi.eastmoney.com/report/list"
PDF_TPL = "https://pdf.dfcfw.com/pdf/H3_{info_code}_1.pdf"

# ---------------------------------------------------------------------------
# 2.1 东财研报
# ---------------------------------------------------------------------------


def eastmoney_reports(code: str, max_pages: int = 5) -> List[Dict[str, Any]]:
    """Fetch research report list for a stock from Eastmoney.

    Returns list of records with: title, publishDate, orgSName, infoCode,
    predictThisYearEps, predictNextYearEps, predictNextTwoYearEps,
    emRatingName, indvInduName.
    """
    session = requests.Session()
    session.headers.update({
        "User-Agent": UA,
        "Referer": "https://data.eastmoney.com/",
    })
    all_records: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        params = {
            "industryCode": "*",
            "pageSize": "100",
            "industry": "*",
            "rating": "*",
            "ratingChange": "*",
            "beginTime": "2000-01-01",
            "endTime": "2030-01-01",
            "pageNo": str(page),
            "fields": "",
            "qType": "0",
            "orgCode": "",
            "code": code,
            "rcode": "",
            "p": str(page),
            "pageNum": str(page),
            "pageNumber": str(page),
        }
        try:
            r = session.get(REPORT_API, params=params, timeout=30)
            d = r.json()
        except Exception as e:
            logger.warning(f"Eastmoney reports request failed: {e}")
            break
        rows = d.get("data") or []
        if not rows:
            break
        all_records.extend(rows)
        if page >= (d.get("TotalPage", 1) or 1):
            break
        time.sleep(0.3)
    return all_records


def download_pdf(record: Dict[str, Any], target_dir: str = "./reports") -> Optional[str]:
    """Download a single research report PDF. Returns file path or None."""
    info_code = record.get("infoCode", "")
    if not info_code:
        return None
    date_str = (record.get("publishDate") or "")[:10]
    org = record.get("orgSName") or "未知"
    title = re.sub(r'[\\/:*?"<>|]', "_", record.get("title", ""))[:80]
    fname = f"{date_str}_{org}_{title}.pdf"
    target = Path(target_dir) / fname
    if target.exists():
        return str(target)
    url = PDF_TPL.format(info_code=info_code)
    headers = {
        "User-Agent": UA,
        "Referer": "https://data.eastmoney.com/",
    }
    try:
        r = requests.get(url, headers=headers, timeout=60)
        if r.status_code == 200 and len(r.content) >= 1024:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(r.content)
            return str(target)
    except Exception as e:
        logger.warning(f"Download PDF failed: {e}")
    return None


# ---------------------------------------------------------------------------
# 2.2 同花顺一致预期EPS
# ---------------------------------------------------------------------------


def ths_eps_forecast(code: str) -> pd.DataFrame:
    """TongHuaShun institutional consensus EPS forecast.

    Returns DataFrame with columns: 年度, 预测机构数, 最小值, 均值, 最大值.
    "均值" = consensus EPS.
    """
    url = f"https://basic.10jqka.com.cn/new/{code}/worth.html"
    headers = {
        "User-Agent": UA,
        "Referer": "https://basic.10jqka.com.cn/",
    }
    try:
        r = requests.get(url, headers=headers, timeout=15)
        r.encoding = "gbk"
        dfs = pd.read_html(StringIO(r.text))
    except Exception as e:
        logger.warning(f"THS EPS forecast request failed: {e}")
        return pd.DataFrame()

    for df in dfs:
        cols = [str(c) for c in df.columns]
        if any("每股收益" in c or "均值" in c for c in cols):
            return df
    return dfs[0] if dfs else pd.DataFrame()


# ---------------------------------------------------------------------------
# 2.3 iwencai NL语义搜索（需要 API Key）
# ---------------------------------------------------------------------------

IWENCAI_BASE = os.environ.get("IWENCAI_BASE_URL", "https://openapi.iwencai.com")
IWENCAI_KEY = os.environ.get("IWENCAI_API_KEY", "")


def _claw_headers(call_type: str = "normal") -> Dict[str, str]:
    return {
        "X-Claw-Call-Type": call_type,
        "X-Claw-Skill-Id": "report-search",
        "X-Claw-Skill-Version": "2.0.0",
        "X-Claw-Plugin-Id": "none",
        "X-Claw-Plugin-Version": "none",
        "X-Claw-Trace-Id": secrets.token_hex(32),
    }


def iwencai_search(
    query: str, channel: str = "report", size: int = 50
) -> List[Dict[str, Any]]:
    """iwencai NL semantic search for research reports.

    Args:
        query: natural language search query.
        channel: "report" / "announcement" / "news".
        size: result count (default 10 in API, up to 50 with hidden param).
    """
    if not IWENCAI_KEY:
        logger.debug("iwencai API key not configured, skipping")
        return []
    headers: Dict[str, str] = {
        "Authorization": f"Bearer {IWENCAI_KEY}",
        "Content-Type": "application/json",
        **_claw_headers(),
    }
    payload = {
        "channels": [channel],
        "app_id": "AIME_SKILL",
        "query": query,
        "size": size,
    }
    try:
        r = requests.post(
            f"{IWENCAI_BASE}/v1/comprehensive/search",
            json=payload,
            headers=headers,
            timeout=30,
        )
        if r.status_code != 200:
            logger.warning(f"iwencai HTTP {r.status_code}: {r.text[:200]}")
            return []
        data = r.json()
        if data.get("status_code", 0) != 0:
            logger.warning(f"iwencai error: {data.get('status_msg', '')}")
            return []
        return data.get("data") or []
    except Exception as e:
        logger.warning(f"iwencai search request failed: {e}")
        return []


def dedup_articles(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicate by uid, keeping highest score per uid."""
    best: Dict[str, Dict[str, Any]] = {}
    for a in articles:
        uid = a.get("uid", "") or f"{a.get('title','')}|{a.get('publish_date','')}"
        score = float(a.get("score", 0))
        if uid not in best or score > float(best[uid].get("score", 0)):
            best[uid] = a
    return sorted(
        best.values(),
        key=lambda x: str(x.get("publish_date", "")),
        reverse=True,
    )
