# -*- coding: utf-8 -*-
"""
a-stock-data V3.1 — 7-layer A-share data toolkit (direct HTTP/TCP, zero wrappers).

Layers:
  L1 Market   — tencent_quote, baidu_kline_with_ma
  L2 Research — eastmoney_reports, ths_eps_forecast, iwencai_search
  L3 Signals  — ths_hot_reason, hsgt_realtime, baidu_concept_blocks,
                eastmoney_fund_flow_minute, dragon_tiger_board,
                daily_dragon_tiger, lockup_expiry, industry_comparison
  L4 Capital  — margin_trading, block_trade, holder_num_change,
                dividend_history, stock_fund_flow_120d
  L5 News     — eastmoney_stock_news, cls_telegraph, eastmoney_global_news
  L6 Fundam.  — eastmoney_stock_info, sina_financial_report
  L7 Filings  — cninfo_announcements
"""

from .fetcher import AstockdataFetcher  # noqa: E402

__all__ = ["AstockdataFetcher"]
