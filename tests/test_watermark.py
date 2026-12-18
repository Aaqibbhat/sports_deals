from sports_deals.discover import Candidate, DiscoveryLog
from sports_deals.ledger import load_watermarks
from sports_deals.pipeline import run_pipeline


def test_failed_brand_does_not_advance_its_watermark(monkeypatch):
    """Test failed brand does not advance its watermark."""

    def fake_discover(refresh, known_urls, client, registry=None, brands=None):
        return [Candidate("Nike, Inc.", "https://example.com/nike", "seed")], DiscoveryLog()

    monkeypatch.setattr("sports_deals.pipeline.discover", fake_discover)
    summary = run_pipeline(fail_brand="Nike, Inc.")
    marks = load_watermarks()
    assert "Nike, Inc." in summary["errors"]
    assert marks.get("Nike, Inc.", {}).get("watermark", "") == ""
    assert marks["Raley's"]["watermark"]
