"""Signals: dated Facts of eight types with freshness, strength and corroboration.

Seams: the companies REST API in-process, with fake LLM, fetcher and clock."""

from datetime import UTC, date, datetime, timedelta

import httpx
from asgi_lifespan import LifespanManager
from test_auth import signup
from test_companies import detail, llm_answer, new_domain, research

from scout.app import create_app
from scout.config import Settings
from scout.signals import freshness_windows, parse_date, recency, signal_confidence, strength

NEWS_TEXT = "Acme raised a $10M Series A led by Foo Capital on 2025-12-15. Acme is hiring 12 engineers."
PRESS_TEXT = "Press release: Acme closes $10M Series A round, announced 2025-12-16."
QUOTE = "Acme raised a $10M Series A led by Foo Capital"


def signal(type_, summary, url, evidence, date="2025-12-15"):
    return {"type": type_, "summary": summary, "date": date, "source_url": url, "evidence": evidence}


def with_signals(signals, facts=()):
    return {**llm_answer(facts=facts), "signals": list(signals)}


async def research_with(client, fakes, pages, signals):
    await signup(client, remember_me=True)
    d = new_domain()
    for path, text in pages.items():
        fakes.fetcher.pages[f"https://{d}/{path}"] = text
    fakes.llm.responses.append(with_signals([s(d) for s in signals]))
    return d, (await research(client, d)).json()


def funding(url_path="blog", quote=QUOTE, date="2025-12-15"):
    return lambda d: signal("funding", "Series A of $10M", f"https://{d}/{url_path}", quote, date)


def hiring(date="2025-12-15"):
    return lambda d: signal(
        "hiring", "Hiring engineers", f"https://{d}/blog", "Acme is hiring 12 engineers", date
    )


async def test_a_signal_has_date_summary_source_quote_and_inherits_its_fact_state(client, fakes):
    d, body = await research_with(client, fakes, {"blog": NEWS_TEXT}, [funding()])

    [s] = body["signals"]
    assert s["type"] == "funding"
    assert s["summary"] == "Series A of $10M"
    assert s["occurred_on"] == "2025-12-15"
    assert s["source_url"] == f"https://{d}/blog"
    assert s["evidence"] == QUOTE
    assert s["state"] == "verified"
    assert s["confidence"] > 0
    # signal Facts are not mixed into the profile Facts
    assert body["facts"] == []


async def test_a_signal_whose_quote_is_not_on_the_page_is_never_shown(client, fakes):
    _, body = await research_with(
        client, fakes, {"blog": NEWS_TEXT},
        [funding(quote="Acme raised a billion dollars from aliens on Mars last week")],
    )

    assert body["signals"] == []
    assert (await detail(client, body["id"], include_unverified=True))["signals"] == []


async def test_a_near_miss_signal_is_unverified_hidden_by_default_and_viewable(client, fakes):
    near = "Acme secured a $10M Series A round led by Foo Capital on 2025-12-15"
    _, body = await research_with(client, fakes, {"blog": NEWS_TEXT}, [funding(quote=near)])

    assert body["signals"] == []
    shown = (await detail(client, body["id"], include_unverified=True))["signals"]
    assert [s["state"] for s in shown] == ["unverified"]


async def test_signals_without_a_valid_type_or_date_are_dropped(client, fakes):
    _, body = await research_with(
        client, fakes, {"blog": NEWS_TEXT},
        [
            lambda d: signal("rumour", "x", f"https://{d}/blog", QUOTE),
            lambda d: signal("funding", "x", f"https://{d}/blog", QUOTE, date="last spring"),
            lambda d: signal("funding", "x", f"https://{d}/blog", QUOTE, date=""),
        ],
    )

    assert body["signals"] == []


async def test_signals_are_a_timeline_newest_first(client, fakes):
    _, body = await research_with(
        client, fakes, {"blog": NEWS_TEXT}, [funding(), hiring("2026-01-01")]
    )

    assert [s["type"] for s in body["signals"]] == ["hiring", "funding"]


async def test_re_researching_replaces_signals(client, fakes):
    d, body = await research_with(client, fakes, {"blog": NEWS_TEXT}, [funding()])
    fakes.llm.responses.append(with_signals([]))
    fakes.clock.set(fakes.clock.now() + timedelta(days=8))  # past the reuse window
    fakes.fetcher.pages[f"https://{d}/blog"] = NEWS_TEXT + " More news soon."  # new content

    again = (await research(client, d)).json()

    assert again["signals"] == []


# --- freshness (fake clock) ---------------------------------------------------------------


def at(y, m, d):
    return datetime(y, m, d, tzinfo=UTC)


def test_recency_per_type_as_the_clock_advances():
    windows = freshness_windows(Settings())
    funded, hired = date(2025, 12, 15), date(2025, 12, 15)

    def labels(now):
        return recency("funding", funded, now, windows), recency("hiring", hired, now, windows)

    assert labels(at(2026, 1, 1)) == ("recent", "recent")  # 17 days
    assert labels(at(2026, 3, 1)) == ("recent", "stale")  # 76 days: past hiring's 60, inside 9 months
    assert labels(at(2026, 10, 1)) == ("stale", "stale")  # 290 days


def test_recency_boundary_is_inclusive():
    windows = freshness_windows(Settings())
    hired = date(2025, 12, 1)

    assert recency("hiring", hired, at(2026, 1, 30), windows) == "recent"  # exactly 60 days
    assert recency("hiring", hired, at(2026, 1, 31), windows) == "stale"  # 61 days


async def test_api_labels_recency_from_the_clock_per_type(client, fakes):
    # The fake clock reads 2026-01-01: funding's window is 270 days, hiring's is 60.
    _, body = await research_with(
        client, fakes, {"blog": NEWS_TEXT},
        [funding(date="2025-04-06"), hiring("2025-11-01")],
    )

    by = {(s["type"], s["occurred_on"]): s["recency"] for s in body["signals"]}
    assert by == {("funding", "2025-04-06"): "recent", ("hiring", "2025-11-01"): "stale"}


async def test_stale_signals_keep_their_verified_state(client, fakes):
    _, body = await research_with(client, fakes, {"blog": NEWS_TEXT}, [funding(date="2019-01-01")])

    [s] = (await detail(client, body["id"]))["signals"]

    assert s["recency"] == "stale"
    assert s["state"] == "verified"


async def test_freshness_windows_are_configurable(fakes):
    app = create_app(Settings(signal_freshness_days={"funding": 5}), fakes)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            d, body = await research_with(c, fakes, {"blog": NEWS_TEXT}, [funding(), hiring()])
            signals = {s["type"]: s for s in body["signals"]}  # both 17 days old
            assert signals["funding"]["recency"] == "stale"  # overridden to 5 days
            assert signals["hiring"]["recency"] == "recent"  # default 60 days kept


# --- corroboration ------------------------------------------------------------------------


async def test_a_corroborating_fact_from_another_source_is_linked_and_raises_confidence(
    client, fakes
):
    _, alone = await research_with(client, fakes, {"blog": NEWS_TEXT}, [funding()])
    d, body = await research_with(
        client, fakes, {"blog": NEWS_TEXT, "press": PRESS_TEXT},
        [funding(), funding("press", "Acme closes $10M Series A round", "2025-12-16")],
    )

    [s] = body["signals"]
    [a] = alone["signals"]
    assert s["source_url"] == f"https://{d}/blog"
    assert [c["source_url"] for c in s["corroborations"]] == [f"https://{d}/press"]
    assert s["corroborations"][0]["evidence"] == "Acme closes $10M Series A round"
    assert s["confidence"] > a["confidence"]


async def test_unverified_or_same_source_facts_do_not_corroborate(client, fakes):
    d, body = await research_with(
        client, fakes, {"blog": NEWS_TEXT, "press": PRESS_TEXT},
        [
            funding(),
            funding("blog", "Acme is hiring 12 engineers", "2025-12-15"),  # same source
            funding("press", "Acme closes a $12M Series C round with Baz", "2025-12-16"),  # not on page
        ],
    )

    [s] = body["signals"]
    assert s["corroborations"] == []


async def test_signals_of_different_types_or_far_apart_dates_do_not_corroborate(client, fakes):
    d, body = await research_with(
        client, fakes, {"blog": NEWS_TEXT, "press": PRESS_TEXT},
        [
            funding(),
            funding("press", "Acme closes $10M Series A round", "2025-06-01"),
            lambda d: signal("partnership", "p", f"https://{d}/press",
                             "Acme closes $10M Series A round", "2025-12-15"),
        ],
    )

    assert len(body["signals"]) == 3
    assert all(s["corroborations"] == [] for s in body["signals"])


# --- strength -----------------------------------------------------------------------------


def test_one_exact_quote_from_one_source_is_strong():
    confidence = signal_confidence(1.0, 0, Settings())

    assert strength(confidence) == "strong"


def test_a_fuzzy_verified_quote_is_moderate_until_corroborated():
    settings = Settings()
    alone = signal_confidence(0.92, 0, settings)
    corroborated = signal_confidence(0.92, 1, settings)

    assert strength(alone) == "moderate"
    assert strength(corroborated) == "strong"
    assert corroborated > alone


def test_corroboration_never_lowers_confidence():
    settings = Settings()
    levels = [signal_confidence(1.0, n, settings) for n in range(4)]

    assert levels == sorted(levels)


# --- dates --------------------------------------------------------------------------------


def test_a_year_month_date_means_the_end_of_the_month():
    assert parse_date("2025-12") == date(2025, 12, 31)
    assert parse_date("2024-02") == date(2024, 2, 29)
    assert parse_date("2025-12-15") == date(2025, 12, 15)
    assert parse_date("2025-13") is None


def test_a_month_only_hiring_signal_is_not_labelled_stale_early():
    windows = freshness_windows(Settings())
    hired = parse_date("2025-12")  # could be any day in December; assume the latest

    assert recency("hiring", hired, at(2026, 3, 1), windows) == "recent"  # 60 days after Dec 31
    assert recency("hiring", hired, at(2026, 3, 2), windows) == "stale"  # 61 days
