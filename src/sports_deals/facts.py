"""Dates, fees, deal types, and lifecycle words, read only from the quote."""

from __future__ import annotations

import json
import re

from sports_deals.constants import DEAL_TYPES
from sports_deals.settings import config_dir
from sports_deals.textutil import fold

_MONTHS = {
    "january": "01",
    "february": "02",
    "march": "03",
    "april": "04",
    "may": "05",
    "june": "06",
    "july": "07",
    "august": "08",
    "september": "09",
    "sept": "09",
    "october": "10",
    "november": "11",
    "december": "12",
    "jan": "01",
    "feb": "02",
    "mar": "03",
    "apr": "04",
    "jun": "06",
    "jul": "07",
    "aug": "08",
    "sep": "09",
    "oct": "10",
    "nov": "11",
    "dec": "12",
}


def claim_action(quote: str) -> str:
    """Return announced, extended, ended, or unknown from lifecycle words in the quote."""
    text = fold(quote)
    if re.search(r"\b(terminat\w*|ended|will not renew|not be renewed|concluded)\b", text):
        return "ended"
    if re.search(r"\b(renew\w*|extension|extended|extending|extends|extend)\b", text):
        return "extended"
    if re.search(r"\b(announc\w*|named|signs|signed|becomes|agreed|agrees)\b", text):
        return "announced"
    return "unknown"


def extract_dates(quote: str) -> tuple[str, str]:
    """Return start and end only when the quote itself states them.

    A bare year is not a start date. A 10-year term does not invent an end year.
    """
    text = fold(quote)
    start = ""
    end = ""

    iso_dates = re.findall(r"\b(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b", text)
    month_day = re.findall(
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december)"
        r"\s+([0-3]?\d),?\s+(20\d{2})\b",
        text,
    )
    month_year = re.findall(
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december)"
        r"\s+(20\d{2})\b",
        text,
    )

    through = re.findall(
        r"(?:through|until|till)\s+(?:the\s+)?(?:end\s+of\s+)?(?:the\s+)?(20\d{2})",
        text,
    )
    expire = re.findall(r"\bexpir\w*\s+(?:in\s+|at\s+the\s+end\s+of\s+)?(20\d{2})\b", text)
    if through:
        end = through[-1]
    elif expire:
        end = expire[-1]
    elif iso_dates and re.search(r"\b(through|until|end|expir)\b", text):
        end = "-".join(iso_dates[-1])

    starts = re.findall(
        r"\b(?:since|starting(?:\s+in)?|beginning(?:\s+in)?|began\s+in|from)\s+(20\d{2})\b",
        text,
    )
    if starts:
        start = starts[0]
    elif month_day and re.search(r"\b(starting|beginning|began|from|effective)\b", text):
        month, day, year = month_day[0]
        start = f"{year}-{_MONTHS[month]}-{int(day):02d}"

    if end and start and end < start and len(end) == 4 and len(start) == 4:
        start, end = end, start
    # A month-year is only used when the quote has no tighter through-year
    # and the month is tied to the end or the start. Never invent the missing part.
    if not end and month_year and re.search(r"\b(through|until)\b", text):
        month, year = month_year[-1]
        end = f"{year}-{_MONTHS[month]}"
    return _supported(start, text), _supported(end, text)


def _supported(value: str, folded_quote: str) -> str:
    """Keep a date only when that exact string appears in the folded quote."""
    if not value:
        return ""
    if len(value) == 4:
        return value if value in folded_quote else ""
    if len(value) == 7:
        year, month = value.split("-")
        month_name = next(
            (name for name, number in _MONTHS.items() if number == month and len(name) > 3),
            "",
        )
        if f"{year}-{month}" in folded_quote or (
            month_name and month_name in folded_quote and year in folded_quote
        ):
            return value
        return ""
    if value in folded_quote:
        return value
    return ""


def extract_fee(quote: str) -> str:
    """Copy a fee only when the same sentence has an amount and a currency.

    Two different amounts are left blank rather than picking one.
    """
    patterns = [
        r"(?:\$|£|€)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion))?",
        r"\b(?:USD|EUR|GBP)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion))?",
        r"\b\d[\d,]*(?:\.\d+)?\s?(?:million|billion)\s?(?:dollars|euros|pounds)\b",
        r"\b\d[\d,]*(?:\.\d+)?\s?(?:dollars|euros|pounds)\b",
    ]
    found: list[str] = []
    for pattern in patterns:
        found.extend(re.findall(pattern, quote, flags=re.IGNORECASE))
    cleaned = [re.sub(r"\s+", " ", item).strip() for item in found]
    unique = {fold(item) for item in cleaned}
    if len(unique) == 1 and cleaned:
        return cleaned[0]
    return ""


def map_deal_type(value: str) -> str:
    """Map a free-text or taxonomy label onto an allowed deal type, or blank."""
    raw = fold(value).replace("_", " ")
    if raw in DEAL_TYPES:
        return raw
    taxonomy = json.loads((config_dir() / "taxonomy.json").read_text())
    mapped = (
        taxonomy["mappings"].get(value)
        or taxonomy["mappings"].get(raw)
        or taxonomy["mappings"].get(fold(value))
    )
    if mapped in DEAL_TYPES:
        return mapped
    return ""


def infer_deal_type(quote: str, entity_type: str) -> str:
    """Infer an allowed deal type from quote wording and the counterparty entity type."""
    text = fold(quote)
    if "naming right" in text:
        return "naming rights"
    if re.search(r"\b(uniforms?|jerseys?|kits?|apparel|sideline)\b", text):
        return "kit or apparel"
    if re.search(
        r"official\s+(?:grocery\s+|snack\s+|pouring\s+)?(?:supplier|partner|provider|outfitter)|exclusive provider",
        text,
    ):
        return "official supplier"
    if entity_type == "venue" or (
        re.search(r"\b(stadium|arena|ballpark|venue)\b", text)
        and re.search(r"\b(sponsor\w*|naming)\b", text)
    ):
        return "venue sponsorship"
    if entity_type == "event" or re.search(
        r"\b(tournament|classic|championship|marathon|bowl game)\b", text
    ):
        return "event sponsorship"
    if entity_type == "league":
        return "league sponsorship"
    if entity_type == "team" or re.search(r"\b(team|club)\b", text):
        return "team sponsorship"
    return ""


def is_athlete_endorsement(quote: str, entity_type: str) -> bool:
    """Return whether the quote is an individual athlete endorsement, which is out of scope."""
    if entity_type in {"team", "league", "event", "venue", "competition", "federation"}:
        return False
    text = fold(quote)
    if not re.search(r"\bendors\w*\b|\bbrand ambassador\b|\bindividual athlete\b", text):
        return False
    return not re.search(
        r"\b(uniforms?|jerseys?|league|club|stadium|naming rights|tournament)\b", text
    )


def fee_supported(fee: str, quote: str) -> bool:
    """Return whether the fee amount and currency are both present in the quote."""
    if not fee:
        return True
    folded_fee = fold(fee)
    folded_quote = fold(quote)
    has_currency = bool(re.search(r"[$£€]|\b(usd|eur|gbp|dollar|euro|pound)\b", folded_fee))
    has_amount = bool(re.search(r"\d", folded_fee))
    if not has_currency or not has_amount:
        return False
    amount = re.search(r"\d[\d,]*(?:\.\d+)?", fee)
    if not amount or fold(amount.group(0)) not in folded_quote:
        return False
    if (
        re.search(r"[$£€]", fee)
        and not re.search(r"[$£€]", quote)
        and not re.search(r"\b(usd|eur|gbp|dollar|euro|pound)\b", folded_quote)
    ):
        return False
    return True
