"""Entity resolution: Domain canonicalization, Jaro-Winkler similarity, and Golden Record matching."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:inc\.?|incorporated|llc|ltd\.?|limited|corp\.?|corporation|gmbh|a\.s\.|a\.ş\.|co\.?|plc|sarl|bv|nv|pty)\b",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTISPACE_RE = re.compile(r"\s+")


def canonicalize_domain(raw_domain: str) -> str:
    """Normalize arbitrary URLs or domains into a canonical root host.

    Examples:
        'https://www.Acme.io/about?ref=1' -> 'acme.io'
        'HTTP://WWW.Sub.Example.COM:443/path' -> 'sub.example.com'
        '  acme.io/  ' -> 'acme.io'
    """
    value = raw_domain.strip()
    if not value:
        return ""
    if "://" not in value:
        value = f"https://{value}"
    parsed = urlparse(value)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def normalize_company_name(name: str) -> str:
    """Strip legal suffixes, punctuation, and extra spaces for fuzzy matching."""
    cleaned = _LEGAL_SUFFIX_RE.sub(" ", name.lower())
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned)
    return _MULTISPACE_RE.sub(" ", cleaned).strip()


def jaro_similarity(s1: str, s2: str) -> float:
    """Compute Jaro similarity in [0.0, 1.0]."""
    if s1 == s2:
        return 1.0
    len1, len2 = len(s1), len(s2)
    if len1 == 0 or len2 == 0:
        return 0.0

    match_distance = max(max(len1, len2) // 2 - 1, 0)
    s1_matches = [False] * len1
    s2_matches = [False] * len2

    matches = 0
    for i in range(len1):
        start = max(0, i - match_distance)
        end = min(i + match_distance + 1, len2)
        for j in range(start, end):
            if s2_matches[j] or s1[i] != s2[j]:
                continue
            s1_matches[i] = True
            s2_matches[j] = True
            matches += 1
            break

    if matches == 0:
        return 0.0

    transpositions = 0
    k = 0
    for i in range(len1):
        if not s1_matches[i]:
            continue
        while not s2_matches[k]:
            k += 1
        if s1[i] != s2[k]:
            transpositions += 1
        k += 1

    m = float(matches)
    return (m / len1 + m / len2 + (m - transpositions / 2.0) / m) / 3.0


def jaro_winkler_similarity(
    s1: str,
    s2: str,
    prefix_scale: float = 0.1,
    max_prefix: int = 4,
) -> float:
    """Compute Jaro-Winkler similarity in [0.0, 1.0], rewarding common prefixes."""
    jaro = jaro_similarity(s1, s2)
    prefix = 0
    for c1, c2 in zip(s1, s2):
        if c1 == c2 and prefix < max_prefix:
            prefix += 1
        else:
            break
    return round(min(1.0, jaro + prefix * prefix_scale * (1.0 - jaro)), 6)


@dataclass
class GoldenCompanyRecord:
    """Deduplicated Golden Record representing a single B2B account."""

    golden_id: str
    canonical_name: str
    canonical_domain: str
    aliases: list[str] = field(default_factory=list)


def resolve_company_identity(
    company_name: str,
    company_domain: str,
    existing_records: list[GoldenCompanyRecord],
    name_threshold: float = 0.88,
) -> tuple[GoldenCompanyRecord | None, str, float]:
    """Match an incoming company against existing Golden Records.

    Resolution order:
    1. Exact canonical domain match (confidence 1.0)
    2. Fuzzy Jaro-Winkler match on normalized company name >= `name_threshold`

    Returns:
        `(matched_record_or_None, match_reason, similarity_score)`
    """
    canon_domain = canonicalize_domain(company_domain)
    if canon_domain:
        for record in existing_records:
            if canonicalize_domain(record.canonical_domain) == canon_domain:
                return record, "exact_domain", 1.0

    norm_query = normalize_company_name(company_name)
    best_record: GoldenCompanyRecord | None = None
    best_score = 0.0

    for record in existing_records:
        candidates = [record.canonical_name, *record.aliases]
        for candidate in candidates:
            score = jaro_winkler_similarity(norm_query, normalize_company_name(candidate))
            if score > best_score:
                best_score = score
                best_record = record

    if best_record is not None and best_score >= name_threshold:
        return best_record, "fuzzy_name", best_score

    return None, "no_match", best_score
