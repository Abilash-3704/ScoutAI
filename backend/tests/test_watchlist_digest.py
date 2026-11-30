"""Digest contents, the stable Signal key, and the SMTP adapter."""

import smtplib
from datetime import date

from test_auth import signup
from test_drafts import EXTRACT, GENERATE, PROFILE, claims, company_with_facts, email as draft_email
from test_signals import signal, with_signals
from test_watchlist_monitoring import LAUNCH, URL, refresh

from scout.config import Settings
from scout.mailer import SmtpMailer
from scout.watchlists import signal_key


async def test_the_digest_lists_the_accounts_drafts(client, fakes):
    await signup(client)
    await client.put("/api/v1/profile", json=PROFILE)
    company_id, _ = await company_with_facts(client, fakes)
    fakes.llm.when(EXTRACT, claims())
    fakes.llm.when(GENERATE, draft_email("Hi, we help HR teams.", subject="Payroll for Acme"))
    drafted = await client.post(f"/api/v1/accounts/{company_id}/drafts", json={"contact_role": "CFO"})
    assert drafted.status_code == 201
    watchlist = (await client.post(URL, json={"name": "W"})).json()
    await client.post(f"{URL}/{watchlist['id']}/items", json={"company_id": company_id})

    domain = (await client.get(f"/api/v1/companies/{company_id}")).json()["domain"]
    home = f"https://{domain}/"
    fakes.fetcher.pages[home] += " Acme launched Acme Pay, a new payments product."
    answer = with_signals([signal("launch", "Launched Acme Pay", home, LAUNCH, "2026-01-02")])
    fakes.llm.rules.insert(0, (domain, answer))  # ahead of the answer given at first research
    await refresh(client)

    [mail] = fakes.mailer.sent
    assert "Payroll for Acme" in mail["text"] and "(CFO)" in mail["text"]


def test_hiring_and_tech_signals_are_not_new_just_because_a_new_day_dated_them():
    monday, friday = date(2026, 1, 5), date(2026, 1, 9)
    assert signal_key("hiring", monday, "12 open roles", "https://j/") == signal_key(
        "hiring", friday, "14 open roles", "https://j/"
    )
    assert signal_key("tech_change", monday, "Started using Stripe", "u") == signal_key(
        "tech_change", friday, "Started using stripe", "u"
    )
    assert signal_key("tech_change", monday, "Started using Stripe", "u") != signal_key(
        "tech_change", monday, "Started using Segment", "u"
    )
    assert signal_key("funding", monday, "Series A", "u") != signal_key("funding", friday, "Series A", "u")


def test_a_signal_key_is_always_short_however_long_the_summary_is():
    day = date(2026, 1, 5)
    long_summary = "Started using " + "x" * 5000
    for kind in ("hiring", "tech_change", "funding"):
        key = signal_key(kind, day, long_summary, "https://j/" + "p" * 1900)
        assert len(key) == 64
    assert signal_key("tech_change", day, long_summary, "u") != signal_key(
        "tech_change", day, long_summary + "y", "u"
    )


async def test_smtp_mailer_sends_a_multipart_message_with_the_configured_server(monkeypatch):
    sent = {}

    class FakeSmtp:
        def __init__(self, host, port, timeout):
            sent["server"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def send_message(self, message):
            sent["message"] = message

    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    mailer = SmtpMailer(Settings(smtp_host="mailpit", smtp_port=1025, smtp_from="Scout <s@x.test>"))

    await mailer.send("me@x.test", "Hi", "plain", "<p>html</p>")

    assert sent["server"] == ("mailpit", 1025)
    message = sent["message"]
    assert (message["To"], message["From"], message["Subject"]) == ("me@x.test", "Scout <s@x.test>", "Hi")
    assert message.get_body(("plain",)).get_content().strip() == "plain"
    assert message.get_body(("html",)).get_content().strip() == "<p>html</p>"
