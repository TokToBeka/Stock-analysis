from data_provider.astockdata import layer5_news


class _FakeResponse:
    text = (
        'jQuery_news({"result":{"cmsArticleWebOld":['
        '{"title":"<em>茅台</em>新闻","content":"<b>摘要</b>内容",'
        '"date":"2026-06-04","mediaName":"东财","url":"https://example.com/news/1"}'
        "]}})"
    )


def test_eastmoney_stock_news_accepts_flat_article_list(monkeypatch):
    def fake_get(*args, **kwargs):
        return _FakeResponse()

    monkeypatch.setattr(layer5_news, "em_get", fake_get)

    rows = layer5_news.eastmoney_stock_news("600519", page_size=5)

    assert rows == [
        {
            "title": "茅台新闻",
            "content": "摘要内容",
            "time": "2026-06-04",
            "source": "东财",
            "url": "https://example.com/news/1",
        }
    ]
