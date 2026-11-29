"""Page discovery: which pages of a company's site are worth fetching."""

from pathlib import Path

from scout.discovery import pick_pages
from scout.fetching import extract_links, html_to_text

HTML = (Path(__file__).parent / "fixtures" / "wholetruth_home.html").read_text()
D = "thewholetruthfoods.com"
HOME = f"https://{D}/"


def links():
    return extract_links(HTML, HOME)


def test_extract_links_resolves_relative_urls_and_ignores_non_pages():
    urls = [url for url, _ in links()]
    assert f"https://{D}/pages/our-story#team" in urls or f"https://{D}/pages/our-story" in urls
    assert f"https://{D}/products/bars" in urls  # relative to the page, no leading slash
    assert not any(u.startswith(("mailto:", "tel:", "javascript:")) for u in urls)
    assert not any(u.endswith((".pdf", ".png")) for u in urls)


def test_extract_links_keeps_anchor_text():
    assert dict(links())[f"https://{D}/pages/investors"] == "Investors"


def test_picked_pages_start_with_home_and_prefer_linked_pages():
    picked = pick_pages(D, links(), 8)
    assert picked[0] == (HOME, "home")
    urls = [u for u, _ in picked]
    assert f"https://{D}/pages/our-story" in urls
    assert f"https://{D}/blogs/news" in urls
    assert f"https://{D}/careers" in urls
    assert f"https://{D}/pages/investors" in urls


def test_unscored_and_off_site_links_are_not_picked_when_linked_pages_cover():
    urls = [u for u, _ in pick_pages(D, links(), 8)]
    assert not any("cart" in u or "login" in u or "privacy" in u for u in urls)
    assert not any("instagram" in u or "evil-" in u for u in urls)


def test_fragments_and_queries_are_stripped_and_duplicates_collapse():
    urls = [u for u, _ in pick_pages(D, links(), 8)]
    assert urls.count(f"https://{D}/pages/our-story") == 1
    assert not any("#" in u or "?" in u for u in urls)
    assert len(urls) == len(set(urls))


def test_www_link_to_the_same_site_is_the_same_page_as_the_bare_domain():
    picked = pick_pages(D, [(f"https://www.{D}/about", "About"), (f"https://{D}/about", "About")], 8)
    assert sum(u.endswith("/about") for u, _ in picked) == 1


def test_kinds_use_the_existing_labels():
    kinds = dict(pick_pages(D, links(), 8))
    assert kinds[f"https://{D}/pages/our-story"] == "about"
    assert kinds[f"https://{D}/blogs/news"] in {"blog", "news"}
    assert kinds[f"https://{D}/careers"] == "careers"
    assert kinds[f"https://{D}/pages/press"] == "press"
    assert kinds[f"https://{D}/products/bars"] == "product"


def test_anchor_text_alone_can_score_a_link():
    picked = pick_pages(D, [(f"https://{D}/p/123", "Leadership")], 8)
    assert (f"https://{D}/p/123", "team") in picked


def test_guessed_paths_fill_remaining_slots_without_duplicates():
    picked = pick_pages(D, [(f"https://{D}/about", "About us")], 4)
    assert [u for u, _ in picked] == [
        HOME, f"https://{D}/about", f"https://{D}/product", f"https://{D}/pricing"
    ]


def test_no_links_falls_back_to_the_guessed_list():
    picked = pick_pages(D, [], 3)
    assert picked == [(HOME, "home"), (f"https://{D}/about", "about"),
                      (f"https://{D}/product", "product")]


def test_never_more_than_the_limit_and_best_scored_win():
    many = [(f"https://{D}/blog-{i}", "") for i in range(20)] + [(f"https://{D}/team", "Team")]
    picked = pick_pages(D, many, 3)
    assert len(picked) == 3
    assert f"https://{D}/team" in [u for u, _ in picked]


def test_html_still_converts_to_text():
    assert "Honest food" in html_to_text(HTML)
