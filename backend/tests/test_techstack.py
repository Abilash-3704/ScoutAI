"""Tech detection rules, tested against a saved home page and its response headers."""

from pathlib import Path

from scout.techstack import detect_tech

FIXTURES = Path(__file__).parent / "fixtures"
HEADERS = {"server": "cloudflare", "x-powered-by": "Express", "content-type": "text/html"}


def detected(html: str, headers: dict[str, str]) -> dict[str, str]:
    return {d.name: d.evidence for d in detect_tech(html, headers)}


def test_scripts_meta_tags_and_headers_identify_the_tech_stack():
    html = (FIXTURES / "shopfront_home.html").read_text()

    found = detected(html, HEADERS)

    assert set(found) == {
        "WordPress", "Shopify", "Google Analytics", "Stripe", "Next.js", "Hotjar",
        "Cloudflare", "Express",
    }  # fmt: skip


def test_evidence_is_the_exact_snippet_that_was_matched():
    html = (FIXTURES / "shopfront_home.html").read_text()

    found = detected(html, HEADERS)

    assert found["Stripe"] == "https://js.stripe.com/v3/"
    assert found["WordPress"] == "generator: WordPress 6.4"
    assert found["Cloudflare"] == "server: cloudflare"


def test_a_page_without_known_technology_detects_nothing():
    assert detected("<html><body><p>Hello</p></body></html>", {"content-type": "text/html"}) == {}


def test_a_mention_in_visible_text_is_not_a_detection():
    html = "<html><body><p>We love Shopify and Stripe, and WordPress too.</p></body></html>"

    assert detected(html, {}) == {}
