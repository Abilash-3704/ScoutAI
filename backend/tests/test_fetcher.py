"""The polite HTTP Fetcher adapter, tested against an in-memory HTTP transport (no network)."""

import httpx
import pytest

from scout.fetching import FetchBlocked, FetchError, PoliteFetcher

UA = "ScoutBot/1.0 (+https://example.test/bot)"


class Clock:
    """Fake time: sleeping advances it."""

    def __init__(self):
        self.t = 1000.0
        self.sleeps = []

    def monotonic(self):
        return self.t

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds


def make(handler, delay=2.0):
    clock = Clock()
    requests = []

    def record(request):
        requests.append(request)
        clock.t += 0.1  # a request takes a little time
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(record))
    fetcher = PoliteFetcher(
        client, user_agent=UA, delay_seconds=delay, sleep=clock.sleep, monotonic=clock.monotonic
    )
    return fetcher, requests, clock


def site(pages, robots="User-agent: *\nAllow: /"):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots) if robots is not None else httpx.Response(404)
        if request.url.path in pages:
            return httpx.Response(200, text=pages[request.url.path], headers={"content-type": "text/html"})
        return httpx.Response(404)

    return handler


async def test_fetch_page_returns_text_and_absolute_links():
    html = '<body><p>Hi</p><a href="/about#x">About us</a><a href="mailto:a@b.c">Mail</a></body>'
    fetcher, _, _ = make(site({"/": html}))

    page = await fetcher.fetch_page("https://acme.test/")

    assert "Hi" in page.text
    assert page.links == [("https://acme.test/about", "About us")]


async def test_html_is_converted_to_readable_text():
    html = (
        "<html><head><title>Acme</title><style>p{color:red}</style><script>var x=1;</script></head>"
        "<body><h1>About us</h1><p>We build   payroll<br>software.</p></body></html>"
    )
    fetcher, _, _ = make(site({"/": html}))

    text = await fetcher.fetch("https://acme.test/")

    assert "About us" in text and "We build payroll" in text
    assert "color:red" not in text and "var x" not in text


async def test_requests_identify_themselves_with_a_user_agent():
    fetcher, requests, _ = make(site({"/": "<p>hi</p>"}))

    await fetcher.fetch("https://acme.test/")

    assert {r.headers["user-agent"] for r in requests} == {UA}


async def test_pages_disallowed_by_robots_txt_are_not_fetched():
    robots = "User-agent: *\nDisallow: /private"
    fetcher, requests, _ = make(site({"/private/x": "<p>secret</p>", "/": "<p>ok</p>"}, robots))

    with pytest.raises(FetchBlocked):
        await fetcher.fetch("https://acme.test/private/x")
    assert await fetcher.fetch("https://acme.test/") == "ok"
    assert all(r.url.path != "/private/x" for r in requests)


async def test_robots_txt_is_fetched_once_per_domain():
    fetcher, requests, _ = make(site({"/": "<p>a</p>", "/about": "<p>b</p>"}))

    await fetcher.fetch("https://acme.test/")
    await fetcher.fetch("https://acme.test/about")

    assert [r.url.path for r in requests].count("/robots.txt") == 1


async def test_missing_robots_txt_allows_everything():
    fetcher, _, _ = make(site({"/": "<p>ok</p>"}, robots=None))

    assert await fetcher.fetch("https://acme.test/") == "ok"


async def test_unreadable_robots_txt_blocks_the_domain():
    def handler(request):
        return httpx.Response(503)

    fetcher, _, _ = make(handler)

    with pytest.raises(FetchBlocked):
        await fetcher.fetch("https://acme.test/")


async def test_at_least_two_seconds_between_requests_to_the_same_domain():
    fetcher, requests, clock = make(site({"/": "<p>a</p>", "/about": "<p>b</p>"}))

    await fetcher.fetch("https://acme.test/")
    await fetcher.fetch("https://acme.test/about")

    # robots.txt, home, about: every gap between consecutive requests is >= 2s
    assert len(requests) == 3
    # the gap is measured from the end of the previous request
    assert clock.sleeps == [pytest.approx(2.0), pytest.approx(2.0)]


async def test_different_domains_do_not_wait_for_each_other():
    fetcher, _, clock = make(site({"/": "<p>a</p>"}))

    await fetcher.fetch("https://one.test/")
    clock.sleeps.clear()
    await fetcher.fetch("https://two.test/")

    # only that domain's own robots.txt -> page gap is enforced; no cross-domain wait before it
    assert clock.sleeps == [pytest.approx(2.0)]


async def test_non_success_and_non_text_responses_raise_fetch_error():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/img":
            return httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
        return httpx.Response(500)

    fetcher, _, _ = make(handler)

    with pytest.raises(FetchError):
        await fetcher.fetch("https://acme.test/broken")
    with pytest.raises(FetchError):
        await fetcher.fetch("https://acme.test/img")


async def test_network_errors_raise_fetch_error():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ConnectTimeout("slow", request=request)

    fetcher, _, _ = make(handler)

    with pytest.raises(FetchError):
        await fetcher.fetch("https://acme.test/")
