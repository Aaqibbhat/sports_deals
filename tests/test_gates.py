from sports_deals.cluster import finalize
from sports_deals.facts import claim_action, extract_dates, extract_fee
from sports_deals.pipeline import ingest_text
from sports_deals.publish import _unique_deals, public_row
from sports_deals.registry import Entity, load_registry


def test_quote_must_be_on_the_page():
    """Test quote must be on the page."""
    registry = load_registry()
    page = "Nike announced a uniform partnership with the NFL through 2030."
    claims = ingest_text("https://www.nike.com/news/nfl", page, registry)
    assert claims
    forged = dict(claims[0])
    forged["quoted_line"] = "Nike announced a uniform partnership with the NFL through 2099."
    from sports_deals.gates import apply_gates

    held = apply_gates(forged, page, registry)
    assert held["status"] == "held"
    assert held["held_reason"] == "quote_not_on_page"


def test_fee_needs_amount_and_currency():
    """Test fee needs amount and currency."""
    assert extract_fee("The deal is worth 50 million.") == ""
    assert extract_fee("The deal is worth $50 million.") == "$50 million"
    page = "Nike announced a uniform partnership with the NFL through 2030 worth 50 million."
    claim = ingest_text("https://www.nike.com/news/nfl", page)[0]
    assert claim["status"] == "verified"
    assert claim["fee"] == ""


def test_year_precision_is_not_expanded():
    """Test year precision is not expanded."""
    start, end = extract_dates(
        "Nike extended the uniform deal with the NFL from 2024 through 2030."
    )
    assert start == "2024"
    assert end == "2030"
    assert len(end) == 4


def test_brewery_is_the_wrong_company():
    """Test brewery is the wrong company."""
    page = (
        "The Sacramento Kings announced a new partnership with Sierra Nevada Brewing Co. "
        "of Chico to serve beer at Golden 1 Center."
    )
    claims = ingest_text("https://www.golden1center.com/news/sierra", page)
    snc = [claim for claim in claims if claim["brand"] == "Sierra Nevada Corporation"]
    assert snc
    assert all(
        claim["status"] == "held" and claim["held_reason"] == "wrong_entity" for claim in snc
    )


def test_converse_without_nike_is_not_a_nike_row():
    """Test converse without nike is not a nike row."""
    page = "Converse announced a new partnership with the Sacramento Kings."
    assert ingest_text("https://www.converse.com/news", page) == []


def test_athlete_endorsement_is_out_of_scope():
    """Test athlete endorsement is out of scope."""
    page = "Nike signed a new endorsement deal with Jordan Athlete for his personal brand ambassador work."
    claims = ingest_text("https://www.espn.com/nike-athlete", page)
    assert claims
    assert claims[0]["status"] == "held"
    assert claims[0]["held_reason"] == "out_of_scope"


def test_nfl_alias_counts_as_the_party():
    """Test nfl alias counts as the party."""
    page = "Nike will supply uniforms for the NFL through 2028."
    claim = ingest_text("https://www.nfl.com/news/nike", page)[0]
    assert claim["status"] == "verified"
    assert claim["other_party"] == "National Football League"
    assert claim["deal_type"] == "kit or apparel"
    assert claim["confidence"] == "low" or claim["source_kind"] == "official"


def test_ambiguous_party_is_held():
    """Test ambiguous party is held."""
    registry = load_registry()
    registry.entities.append(
        Entity(
            "entity_rangers_a",
            "Texas Rangers",
            "team",
            "baseball",
            "US",
            ["Rangers"],
            [],
        )
    )
    registry.entities.append(
        Entity(
            "entity_rangers_b",
            "New York Rangers",
            "team",
            "hockey",
            "US",
            ["Rangers"],
            [],
        )
    )
    page = "Nike announced a new sponsorship partnership with Rangers today in a multi-year deal."
    claim = ingest_text("https://www.espn.com/rangers", page, registry)[0]
    assert claim["status"] == "held"
    assert claim["held_reason"] == "ambiguous_party"


def test_reddit_is_a_weak_source():
    """Test reddit is a weak source."""
    page = "Nike announced a uniform partnership with the NFL through 2030."
    claim = ingest_text("https://www.reddit.com/r/nfl/comments/x", page)[0]
    assert claim["held_reason"] == "weak_source"
    assert claim["confidence"] == "low"


def test_wikipedia_team_line_is_not_verified():
    """Test wikipedia team line is not verified."""
    page = "Nike has a uniform partnership with the NFL through 2030 according to this list."
    claim = ingest_text("https://en.wikipedia.org/wiki/List_of_Nike_sponsorships", page)[0]
    assert claim["status"] == "held"
    assert claim["held_reason"] == "weak_source"


def test_renewal_keeps_both_claims_and_lets_the_official_page_win():
    """Test renewal keeps both claims and lets the official page win."""
    registry = load_registry()
    older = "Nike extended its uniform partnership with the NFL through 2028."
    newer = "Nike extended its uniform partnership with the NFL through 2038."
    claims = ingest_text("https://money.cnn.com/2018/nike-nfl", older, registry)
    claims += ingest_text("https://about.nike.com/newsroom/nike-nfl", newer, registry)
    finalize(claims, registry)
    assert len(claims) == 2
    winner = next(claim for claim in claims if claim["resolution"] == "winner")
    loser = next(claim for claim in claims if claim["resolution"] == "superseded")
    assert winner["end_date"] == "2038"
    assert loser["end_date"] == "2028"
    assert (
        "Official host" in winner["resolution_reason"]
        or "Official host" in loser["resolution_reason"]
    )
    assert winner["confidence"] == "high"
    assert (
        "official" in winner["confidence_reason"].casefold()
        or "domain" in winner["confidence_reason"].casefold()
    )
    assert public_row(loser)["resolution"] == "superseded"


def test_cluster_confidence_uses_best_verified_claim():
    """Test cluster confidence uses best verified claim."""
    from sports_deals.cluster import cluster_confidence

    assert cluster_confidence([{"status": "held", "confidence": "low"}]) == "low"
    assert (
        cluster_confidence(
            [
                {"status": "verified", "confidence": "medium"},
                {"status": "verified", "confidence": "high"},
            ]
        )
        == "high"
    )


def test_a_passed_end_date_is_not_an_ending():
    """Test a passed end date is not an ending."""
    page = "Nike announced a uniform partnership with the NFL through 2020."
    claim = ingest_text("https://www.espn.com/nike-nfl-2020", page)[0]
    assert claim["end_date"] == "2020"
    assert claim["claim_action"] == "announced"
    assert claim_action(page) != "ended"


def test_same_sentence_has_a_stable_claim_id():
    """Test same sentence has a stable claim id."""
    page = "Nike announced a uniform partnership with the NFL through 2030."
    first = ingest_text("https://www.nike.com/news/nfl", page)[0]["claim_id"]
    second = ingest_text("https://www.nike.com/news/nfl", page)[0]["claim_id"]
    assert first == second


def test_changed_sentence_is_a_new_claim():
    """Test changed sentence is a new claim."""
    first = ingest_text(
        "https://www.nike.com/news/nfl",
        "Nike announced a uniform partnership with the NFL through 2030.",
    )[0]["claim_id"]
    second = ingest_text(
        "https://www.nike.com/news/nfl",
        "Nike announced a uniform partnership with the NFL through 2038.",
    )[0]["claim_id"]
    assert first != second


def test_brand_export_keeps_one_deal_per_party_and_type():
    """Duplicate clusters collapse to the verified, higher-confidence deal."""
    held = {
        "deal_id": "clu_held",
        "counterparty": {"canonical_name": "National Football League"},
        "deal_category": "league sponsorship",
        "verification_status": "held",
        "confidence": "low",
    }
    verified = {
        "deal_id": "clu_verified",
        "counterparty": {"canonical_name": "National Football League"},
        "deal_category": "league sponsorship",
        "verification_status": "verified",
        "confidence": "high",
    }
    out = _unique_deals([held, verified])
    assert len(out) == 1
    assert out[0]["deal_id"] == "clu_verified"
