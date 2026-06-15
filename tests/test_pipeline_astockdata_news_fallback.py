from types import SimpleNamespace
from unittest.mock import MagicMock

from src.core.pipeline import StockAnalysisPipeline


class _FakeFetcher:
    def get_stock_news(self, code, page_size=20):
        return [
            {
                "title": "公司新闻",
                "content": "订单增长明显",
                "time": "2026-06-04",
                "source": "东财",
                "url": "https://example.com/news/stock",
            }
        ]


def test_astockdata_news_fallback_persists_search_response():
    pipeline = StockAnalysisPipeline.__new__(StockAnalysisPipeline)
    pipeline.query_id = None
    pipeline.query_source = "web"
    pipeline.source_message = None
    pipeline.db = SimpleNamespace(save_news_intel=MagicMock(return_value=1))
    pipeline.fetcher_manager = SimpleNamespace(
        _get_fetcher_by_name=lambda name, capability="": _FakeFetcher()
        if name == "AstockdataFetcher"
        else None
    )

    context, count = pipeline._save_astockdata_news_fallback(
        code="600519",
        stock_name="贵州茅台",
        query_id="q-news",
        max_results=5,
    )

    assert count == 1
    assert context is not None
    assert "公司新闻" in context
    pipeline.db.save_news_intel.assert_called_once()
    saved_kwargs = pipeline.db.save_news_intel.call_args.kwargs
    assert saved_kwargs["code"] == "600519"
    assert saved_kwargs["name"] == "贵州茅台"
    assert saved_kwargs["dimension"] == "latest_news"
    assert saved_kwargs["query_context"]["query_id"] == "q-news"
    assert saved_kwargs["response"].provider == "astockdata"
    assert saved_kwargs["response"].results[0].source == "东财"
