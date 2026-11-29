"""Tech stack detection from a page's HTML and response headers.

Only machine-readable places count: script and stylesheet URLs, inline script code, `<meta>`
tags and response headers. A technology merely named in visible text is not a detection. Each
detection carries the exact snippet that matched, which becomes the Fact's evidence."""

import re
from dataclasses import dataclass
from html.parser import HTMLParser


@dataclass(frozen=True)
class Detection:
    name: str
    evidence: str  # the exact URL, header line or code snippet that matched


# (technology, where to look, pattern). `where`: src = script/link URLs, inline = inline script
# code, meta = "name: content" of <meta> tags, header = "name: value" of response headers.
RULES: list[tuple[str, tuple[str, ...], str]] = [
    ("WordPress", ("meta",), r"generator: WordPress.*"),
    ("WordPress", ("src",), r"\S*/wp-(?:content|includes)/\S*"),
    ("Webflow", ("meta",), r"generator: Webflow.*"),
    ("Shopify", ("src",), r"\S*cdn\.shopify\.com\S*"),
    ("Next.js", ("src",), r"\S*/_next/static/\S*"),
    ("Next.js", ("header",), r"x-powered-by: Next\.js.*"),
    ("React", ("src",), r"\S*(?:/|-)react(?:-dom)?(?:\.production)?(?:\.min)?\.js\S*"),
    ("Google Analytics", ("src",), r"\S*(?:googletagmanager\.com/gtag|google-analytics\.com)\S*"),
    ("Segment", ("src",), r"\S*cdn\.segment\.com\S*"),
    ("Hotjar", ("src", "inline"), r"\S*static\.hotjar\.com\S*"),
    ("Stripe", ("src",), r"\S*js\.stripe\.com\S*"),
    ("HubSpot", ("src",), r"\S*(?:js\.hs-scripts\.com|js\.hsforms\.net|js\.hs-analytics\.net)\S*"),
    ("Intercom", ("src",), r"\S*widget\.intercom\.io\S*"),
    ("Cloudflare", ("header",), r"server: cloudflare.*"),
    ("Vercel", ("header",), r"server: Vercel.*"),
    ("Express", ("header",), r"x-powered-by: Express.*"),
]  # fmt: skip
_COMPILED = [(name, where, re.compile(pattern, re.I)) for name, where, pattern in RULES]


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.src: list[str] = []
        self.meta: list[str] = []
        self.inline: list[str] = []
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        attrs = {k: (v or "").strip() for k, v in attrs}
        if tag == "script":
            if attrs.get("src"):
                self.src.append(attrs["src"])
            else:
                self._in_script = True
        elif tag == "link" and attrs.get("href"):
            self.src.append(attrs["href"])
        elif tag == "meta" and attrs.get("name") and attrs.get("content"):
            self.meta.append(f"{attrs['name']}: {attrs['content']}")

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False

    def handle_data(self, data):
        if self._in_script:
            self.inline.append(data)


def detect_tech(html: str, headers: dict[str, str]) -> list[Detection]:
    """Technologies found in `html` and `headers` (lower-case names), in rule order."""
    collector = _Collector()
    collector.feed(html)
    collector.close()
    sources = {
        "src": collector.src,
        "inline": collector.inline,
        "meta": collector.meta,
        "header": [f"{name}: {value}" for name, value in headers.items()],
    }
    found: dict[str, str] = {}
    for name, where, pattern in _COMPILED:
        if name in found:
            continue
        for kind in where:
            for text in sources[kind]:
                match = pattern.search(text)
                if match:
                    found[name] = match.group(0)
                    break
            if name in found:
                break
    return [Detection(name, evidence) for name, evidence in found.items()]
