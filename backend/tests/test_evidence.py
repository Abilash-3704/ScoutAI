"""Evidence matching and Fact-state rules, tested directly (pure functions)."""

import pytest

from scout.evidence import Thresholds, classify, match_evidence, normalize

DEFAULT = Thresholds()

PAGE = (
    "Acme builds payroll software for small teams. Founded in 2015 in Berlin, "
    "we help 200 companies pay people on time."
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("  Hello \n\t World  ", "hello world"),  # whitespace collapses
        ("Café", "café"),
        ("Café", "café"),  # decomposed accent == composed accent
        ("“quoted”", '"quoted"'),  # curly double quotes
        ("it’s", "it's"),  # curly apostrophe
        ("a–b — c", "a-b - c"),  # en/em dashes
        ("ＡＢＣ", "abc"),  # full-width letters (NFKC)
        ("non breaking", "non breaking"),  # nbsp
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


@pytest.mark.parametrize(
    "score, state",
    [
        (1.0, "verified"),
        (0.90, "verified"),  # boundary is inclusive
        (0.8999, "unverified"),
        (0.75, "unverified"),  # boundary is inclusive
        (0.7499, "rejected"),
        (0.0, "rejected"),
    ],
)
def test_classify_thresholds(score, state):
    assert classify(score, DEFAULT) == state


def test_classify_uses_configured_thresholds():
    strict = Thresholds(verified=0.99, unverified=0.9)
    assert classify(0.95, strict) == "unverified"
    assert classify(0.95, DEFAULT) == "verified"


@pytest.mark.parametrize(
    "evidence, page, state",
    [
        # exact
        ("Founded in 2015 in Berlin, we help 200 companies", PAGE, "verified"),
        # whitespace / case differences
        ("founded in 2015   in\nBerlin, we help 200 COMPANIES", PAGE, "verified"),
        # quote-character differences
        (
            "we said “we ship fast every single week”",
            'we said "we ship fast every single week"',
            "verified",
        ),
        (
            "it’s the best payroll tool we have ever built",
            "it's the best payroll tool we have ever built",
            "verified",
        ),
        # unicode composed vs decomposed
        ("Café Zuerich builds coffee machines", "Café Zuerich builds coffee machines", "verified"),
        # one small slip in a long quote -> still verified
        ("Acme builds payroll software for small teams. Founded in 2016 in Berlin", PAGE, "verified"),
        # same sentence with several words changed -> near miss
        (
            "Acme builds invoicing software for large teams. Founded in 2015 in Berlin",
            PAGE,
            "unverified",
        ),
        # not on the page at all
        ("The company raised a 50 million dollar Series C round led by Sequoia", PAGE, "rejected"),
        # empty evidence / empty page
        ("", PAGE, "rejected"),
        ("Founded in 2015 in Berlin, we help 200 companies", "", "rejected"),
    ],
)
def test_match_evidence_states(evidence, page, state):
    assert match_evidence(evidence, page, DEFAULT).state == state


@pytest.mark.parametrize(
    "evidence, page, state",
    [
        ("Founded in 2015", PAGE, "verified"),  # short, exact
        ("founded  in 2015", PAGE, "verified"),  # short, exact after normalizing
        ("Founded in 2016", PAGE, "rejected"),  # short, one digit off: no fuzzy allowed
        ("x" * 19, "x" * 18 + "y rest", "rejected"),  # 19 chars: exact only
        ("x" * 19, "see " + "x" * 19 + " here", "verified"),
        # 20 chars is no longer "short": a one-char slip passes fuzzy matching
        ("abcdefghij" * 2, "abcdefghij" + "abcdefghiX", "verified"),
    ],
)
def test_short_quotes_must_match_exactly(evidence, page, state):
    assert match_evidence(evidence, page, DEFAULT).state == state


def test_score_is_reported_and_exact_match_scores_one():
    assert match_evidence("Founded in 2015 in Berlin", PAGE, DEFAULT).score == 1.0
    assert 0.0 <= match_evidence("Founded in 2016 in Berlin and more", PAGE, DEFAULT).score < 1.0


def test_thresholds_are_configurable_in_matching():
    evidence = "Acme builds invoicing software for large teams. Founded in 2015 in Berlin"
    assert match_evidence(evidence, PAGE, DEFAULT).state == "unverified"
    lenient = Thresholds(verified=0.5, unverified=0.3)
    assert match_evidence(evidence, PAGE, lenient).state == "verified"
