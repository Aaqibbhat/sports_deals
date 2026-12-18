from sports_deals.discover import Candidate, DiscoveryLog, _dedupe, discover
from sports_deals.registry import load_registry


def test_dedupe_canonical_url_keeps_best_tavily_score():
    a = Candidate(
        brand="Nike, Inc.",
        url="https://www.example.com/path/",
        lane="tavily",
        tavily_score=0.4,
    )
    b = Candidate(
        brand="Nike, Inc.",
        url="https://www.example.com/path?utm_source=news",
        lane="rss",
        tavily_score=0.9,
    )
    out = _dedupe([a, b])
    assert len(out) == 1
    assert out[0].tavily_score == 0.9
    assert out[0].lane == "rss"


def test_discover_limits_lanes_to_the_selected_brand(monkeypatch):
    """A one-brand backfill does not search or fetch EDGAR for the other companies."""
    seen = {"rss": [], "tavily": [], "edgar": 0}

    def fake_rss(templates, client, log, lookback_days):
        seen["rss"] = [row["brand"] for row in templates]
        return []

    def fake_tavily(templates, config, log):
        seen["tavily"] = [row["brand"] for row in templates]
        return []

    def fake_edgar(client, log):
        seen["edgar"] += 1
        return [Candidate("Nike, Inc.", "https://www.sec.gov/example", "edgar")]

    monkeypatch.setattr("sports_deals.discover._rss", fake_rss)
    monkeypatch.setattr("sports_deals.discover._tavily", fake_tavily)
    monkeypatch.setattr("sports_deals.discover._edgar", fake_edgar)

    candidates, log = discover(
        refresh=False,
        known_urls=[],
        client=None,
        registry=load_registry(),
        brands=["Raley's"],
    )
    assert set(seen["rss"]) <= {"Raley's"}
    assert set(seen["tavily"]) <= {"Raley's"}
    assert seen["edgar"] == 0
    assert all(item.brand == "Raley's" for item in candidates)
    assert any("Raley's" in note for note in log.notes)
    assert isinstance(log, DiscoveryLog)
