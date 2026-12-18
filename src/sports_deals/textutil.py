"""Text normalization shared by extraction and the verification gates."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "`": "'", "\u00b4": "'"})
_DROP_QUERY = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
}


def fold(value: str | None) -> str:
    """Whitespace-normalize and casefold. Apostrophes are folded to ASCII."""
    text = (value or "").translate(_APOSTROPHES).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip().casefold()


def squash(value: str | None) -> str:
    """Collapse whitespace and keep the original case, for stored quotes."""
    text = (value or "").replace("\u00a0", " ").translate(_APOSTROPHES)
    return re.sub(r"\s+", " ", text).strip()


def mentions(text: str, alias: str) -> bool:
    """True when alias is a whole word/phrase in text. Both sides are folded."""
    haystack = fold(text)
    needle = fold(alias)
    if not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


def registrable_domain(url: str) -> str:
    """Extract the registrable domain from a URL."""
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    host = host.removesuffix(".")
    parts = [part for part in host.split(".") if part]
    if len(parts) >= 3 and parts[-1] == "uk" and parts[-2] in {"co", "org", "ac"}:
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host


def canonicalize_url(url: str) -> str:
    """Normalize URL scheme, host, path, and tracking query params."""
    parsed = urlparse(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in _DROP_QUERY
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (
            parsed.scheme.lower() or "https",
            (parsed.netloc or "").lower(),
            path,
            "",
            urlencode(query),
            "",
        )
    )


def digest(*parts: str) -> str:
    """Short SHA-256 digest used for claim, cluster, and source ids."""
    payload = "|".join(parts).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def content_hash(text: str) -> str:
    """SHA-256 of folded text for deduplication."""
    return hashlib.sha256(fold(text).encode("utf-8")).hexdigest()


def sentences(text: str) -> list[str]:
    """Split text into quote-sized sentences."""
    chunks = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    cleaned: list[str] = []
    for chunk in chunks:
        sentence = squash(chunk)
        if 40 <= len(sentence) <= 700:
            cleaned.append(sentence)
    return cleaned
