from sports_deals.discover import Candidate, _dedupe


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
