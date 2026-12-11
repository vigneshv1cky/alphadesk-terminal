"""READING THE LINKED PAGE, WHEN A STORY IS OPENED (2026-12-11).

The scraped news sources (providers/webnews.py) bring a headline and a link
and nothing else, and so do most keyed feeds: the reader pane had the words
"the text did not load" for every one of them. The owner's choice that day,
of four pieces offered: "Trafilatura to read a story when it is opened".

THIS REVERSES A STANDING RULE, on his word ("i dont mind scraping too").
AlphaDesk did not fetch a publisher's page: reading news links was the
reader's own browser's business, not this server's. It still is by default.
The switch is off until the reader turns it on from the Account page, and
then exactly one thing happens: when THEY open a story that has no text, its
page is fetched once, the article taken out of it, and the text kept with the
story for as long as the story's text is kept.

WHAT IT DOES NOT DO: it reads nothing on a timer, nothing for a list, and
nothing nobody opened. A story is read when a person asks for that story.

THE ADDRESS COMES FROM A FEED, so it is treated as hostile (invariant 5):

  * only http and https, and only a host that resolves to a public address —
    never this machine, a private network or a cloud's metadata service —
    checked again at every redirect;
  * a bounded read (three megabytes, twelve seconds);
  * what comes back is PLAIN TEXT (the extractor's output, never markup) and
    is stored the way every other story's text is. It is still somebody
    else's words: the agent tools that hand it over already say so.

Measured that day on eight linked pages: text from seven, in 11 to 30ms each
once the page had arrived (0.2 to 1.6s); one site refused. A page that
refuses, or that holds no article, leaves the story as it was, and is not
asked again for an hour.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from urllib.parse import urlsplit

from alphadesk.providers import scraped as _scraped
from alphadesk.providers.webnews import USER_AGENT

log = logging.getLogger("alphadesk.pagereader")

MAX_BYTES = 3_000_000
TIMEOUT_S = 12.0
#: The stored bound on a story's text, the same one the feeds' own text has.
MAX_CHARS = 20_000
#: Fewer words than this is a teaser, a cookie wall or a login page.
MIN_WORDS = 60


def public_address(url: str) -> bool:
    """Whether `url` is one this reader may fetch: http or https, on a host
    whose every address is a public one."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                or ip.is_reserved or ip.is_unspecified):
            return False
    return True


def _fetch(url: str) -> str | None:
    """The page's HTML, or None. Every hop of a redirect is checked the way
    the first address was."""
    from urllib.error import HTTPError, URLError
    from urllib.request import HTTPRedirectHandler, Request, build_opener

    class _Checked(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not public_address(newurl):
                raise URLError("redirected to an address this reader does not fetch")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    if not public_address(url):
        return None
    _scraped._slot()
    req = Request(url, headers={"User-Agent": USER_AGENT,
                                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"})
    try:
        with build_opener(_Checked).open(req, timeout=TIMEOUT_S) as resp:
            kind = (resp.headers.get("Content-Type") or "").lower()
            if kind and "html" not in kind and "text" not in kind:
                return None
            raw = resp.read(MAX_BYTES + 1)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        log.info("page not read (%s): %s", urlsplit(url).hostname, exc)
        return None
    if len(raw) > MAX_BYTES:
        return None
    return raw.decode("utf-8", "replace")


def article_text(html: str) -> str | None:
    """The article in a page as plain text, or None when the page holds no
    article worth the name. Pure."""
    if not html:
        return None
    try:
        import trafilatura
        text = trafilatura.extract(html, include_comments=False, include_tables=False, favor_precision=True)
    except Exception as exc:                       # an extractor must never take a request down
        log.info("page text not extracted: %s", exc)
        return None
    text = (text or "").strip()
    if len(text.split()) < MIN_WORDS:
        return None
    return text[:MAX_CHARS]


def read(url: str) -> str | None:
    """The article text at `url`, or None. Never raises."""
    try:
        return article_text(_fetch(url) or "")
    except Exception as exc:                       # noqa: BLE001
        log.info("page reader: %s", exc)
        return None
