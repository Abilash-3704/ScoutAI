"""Page discovery: choosing which pages of a company's site to fetch.

The home page's own links (nav and footer included) are scored by path and anchor-text
keywords; the best ones are fetched, and guessed paths only fill slots the links did not."""

import re
from urllib.parse import urlsplit

# Guessed paths, used to fill slots that the home page's links did not cover.
PAGE_PATHS = [
    ("", "home"),
    ("about", "about"),
    ("product", "product"),
    ("pricing", "pricing"),
    ("careers", "careers"),
    ("team", "team"),
    ("blog", "blog"),
    ("press", "press"),
    ("news", "news"),
    ("customers", "customers"),
]

# (pattern, Page.kind, weight): a page about who the company is or who runs it matters most.
_KEYWORDS = [
    (r"about|story|who we are|mission", "about", 10),
    (r"team|leadership|founders?|management|people", "team", 10),
    (r"blogs?|journal|stories", "blog", 8),
    (r"news|announcements?|changelog|funding|investors?", "news", 8),
    (r"press|media", "press", 8),
    (r"products?|shop|solutions?", "product", 7),
    (r"careers?|jobs|hiring", "careers", 7),
    (r"customers?|case studies|case-studies", "customers", 6),
    (r"pricing", "pricing", 5),
]
_COMPILED = [(re.compile(rf"\b(?:{p})\b"), kind, w) for p, kind, w in _KEYWORDS]


def _site_host(url: str, domain: str) -> str | None:
    """'' for the company's own site (bare or www), the subdomain if any, None if off-site."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    if host == domain:
        return ""
    return host if host.endswith("." + domain) else None


def _canonical(url: str, host: str, domain: str) -> tuple[str, str]:
    """(canonical url, path key): scheme https, www dropped, no query, fragment or trailing /."""
    path = urlsplit(url).path.rstrip("/") or ""
    return f"https://{host or domain}{path}", (host + path).lower()


def _score(url: str, anchor: str) -> tuple[int, str] | None:
    path = re.sub(r"[^a-z0-9]+", " ", urlsplit(url).path.lower()).strip()
    text = re.sub(r"[^a-z0-9]+", " ", anchor.lower()).strip()
    best: tuple[int, str] | None = None
    for pattern, kind, weight in _COMPILED:
        score = (weight if pattern.search(path) else 0) + (
            weight - 1 if pattern.search(text) else 0
        )
        if score and (best is None or score > best[0]):
            best = (score, kind)
    return best


def pick_pages(domain: str, links: list[tuple[str, str]], limit: int) -> list[tuple[str, str]]:
    """Up to `limit` (url, kind) pairs: home first, then the best-scoring same-site links,
    then guessed paths for any slots left. Never the same page twice."""
    home = f"https://{domain}/"
    picked: list[tuple[str, str]] = [(home, "home")]
    seen = {""}  # path key of home

    scored: list[tuple[int, int, int, str, str]] = []
    for order, (url, anchor) in enumerate(links):
        host = _site_host(url, domain)
        if host is None:
            continue
        canonical, key = _canonical(url, host, domain)
        if key in seen:
            continue
        seen.add(key)
        hit = _score(canonical, anchor)
        if hit is None:
            continue
        depth = len([s for s in urlsplit(canonical).path.split("/") if s])
        scored.append((-(hit[0] - max(0, depth - 2)), depth, order, canonical, hit[1]))

    for *_, canonical, kind in sorted(scored)[: max(limit - 1, 0)]:
        picked.append((canonical, kind))

    for path, kind in PAGE_PATHS[1:]:
        if len(picked) >= limit:
            break
        key = "/" + path
        if any(_canonical(u, "", domain)[1] == key for u, _ in picked):
            continue
        picked.append((f"https://{domain}/{path}", kind))
    return picked[:limit]
