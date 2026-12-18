import pytest

from sports_deals.settings import max_pages, tavily_queries_per_brand


def test_max_pages_defaults_to_no_limit(monkeypatch):
    monkeypatch.delenv("SPORTS_DEALS_MAX_PAGES", raising=False)
    assert max_pages() is None


@pytest.mark.parametrize("raw", ["", "0", "none", "unlimited", "off"])
def test_max_pages_unlimited_values(monkeypatch, raw):
    monkeypatch.setenv("SPORTS_DEALS_MAX_PAGES", raw)
    assert max_pages() is None


def test_max_pages_positive_integer(monkeypatch):
    monkeypatch.setenv("SPORTS_DEALS_MAX_PAGES", "36")
    assert max_pages() == 36


def test_max_pages_rejects_invalid(monkeypatch):
    monkeypatch.setenv("SPORTS_DEALS_MAX_PAGES", "lots")
    with pytest.raises(ValueError):
        max_pages()


def test_tavily_queries_per_brand_defaults_to_eight(monkeypatch):
    monkeypatch.delenv("SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND", raising=False)
    assert tavily_queries_per_brand() == 8


def test_tavily_queries_per_brand_from_env(monkeypatch):
    monkeypatch.setenv("SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND", "4")
    assert tavily_queries_per_brand() == 4


def test_tavily_queries_per_brand_rejects_invalid(monkeypatch):
    monkeypatch.setenv("SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND", "many")
    with pytest.raises(ValueError):
        tavily_queries_per_brand()
