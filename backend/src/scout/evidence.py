"""Evidence matching: does a quoted piece of evidence appear in the saved page text?

The score is 1.0 for an exact (normalized) substring, otherwise the best fuzzy
similarity of the quote against any window of the page. Quotes shorter than
SHORT_QUOTE_CHARS must match exactly: fuzzy matching on a few words is too easy to fool.
"""

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

FactState = Literal["verified", "unverified", "rejected"]

SHORT_QUOTE_CHARS = 20

_TRANSLATE = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
        "′": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "‟": '"',
        "″": '"',
        "«": '"',
        "»": '"',
        "‐": "-",
        "‑": "-",
        "‒": "-",
        "–": "-",
        "—": "-",
        "―": "-",
        "−": "-",
    }
)
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Thresholds:
    verified: float = 0.90
    unverified: float = 0.75


@dataclass(frozen=True)
class EvidenceMatch:
    score: float
    state: FactState


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE).casefold()
    return _WHITESPACE.sub(" ", text).strip()


def classify(score: float, thresholds: Thresholds) -> FactState:
    if score >= thresholds.verified:
        return "verified"
    if score >= thresholds.unverified:
        return "unverified"
    return "rejected"


def _best_window_similarity(evidence: str, page: str) -> float:
    n = len(evidence)
    if len(page) <= n:
        return SequenceMatcher(None, page, evidence, autojunk=False).ratio()
    stride = max(1, n // 4)
    # Window slightly wider than the quote so a quote with inserted words still fits.
    width = n + max(2, n // 10)
    matcher = SequenceMatcher(None, "", evidence, autojunk=False)
    best, best_at = 0.0, 0
    starts = list(range(0, len(page) - width + stride, stride))
    for start in starts:
        matcher.set_seq1(page[start : start + width])
        if matcher.real_quick_ratio() <= best or matcher.quick_ratio() <= best:
            continue
        ratio = matcher.ratio()
        if ratio > best:
            best, best_at = ratio, start
    # Refine around the best coarse window.
    for start in range(max(0, best_at - stride), min(len(page) - n, best_at + stride) + 1):
        for w in (n, width):
            matcher.set_seq1(page[start : start + w])
            best = max(best, matcher.ratio())
    return best


def match_evidence(evidence: str, page_text: str, thresholds: Thresholds) -> EvidenceMatch:
    needle = normalize(evidence)
    haystack = normalize(page_text)
    if not needle or not haystack:
        return EvidenceMatch(0.0, "rejected")
    if needle in haystack:
        return EvidenceMatch(1.0, classify(1.0, thresholds))
    if len(needle) < SHORT_QUOTE_CHARS:
        return EvidenceMatch(0.0, "rejected")
    score = _best_window_similarity(needle, haystack)
    return EvidenceMatch(score, classify(score, thresholds))
