"""Web search and page retrieval.

Everything returned here is untrusted: it is fenced before the model sees it
and taints the turn (see :mod:`jarvis.security.untrusted`). Requests to
loopback, link-local and private addresses are refused to prevent the
assistant being used to reach services on the local network.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx

from jarvis.tools.registry import Risk, ToolContext, ToolRegistry, ToolResult

_USER_AGENT = "Mozilla/5.0 (compatible; desktop-assistant/0.1)"
_MAX_BYTES = 1_500_000
_SEARCH_URL = "https://html.duckduckgo.com/html/"


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "head", "template", "iframe"}
    _BLOCK = {
        "p",
        "div",
        "br",
        "li",
        "tr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "section",
        "article",
        "pre",
        "blockquote",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)

    def text(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self.parts).splitlines())
        return "\n".join(line for line in lines if line)


class _SearchParser(HTMLParser):
    """Extracts result links and snippets from DuckDuckGo's HTML endpoint."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._field: str | None = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            self.results.append(
                {"title": "", "url": _clean_link(attributes.get("href") or ""), "snippet": ""}
            )
            self._field = "title"
        elif "result__snippet" in classes and self.results:
            self._field = "snippet"

    def handle_endtag(self, tag):
        if tag in ("a", "div", "td") and self._field:
            self._field = None

    def handle_data(self, data):
        if self._field and self.results:
            self.results[-1][self._field] += data


def _clean_link(href: str) -> str:
    """DuckDuckGo wraps results in a redirect; recover the destination."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return unquote(target[0])
    return href


def parse_search_results(html: str, limit: int) -> list[dict[str, str]]:
    parser = _SearchParser()
    parser.feed(html)
    cleaned = []
    for item in parser.results:
        if item["url"].startswith("http"):
            cleaned.append({k: " ".join(v.split()) for k, v in item.items()})
    return cleaned[:limit]


def html_to_text(html: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html)
    return parser.title.strip(), parser.text()


def is_public_address(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return bool(infos)


async def check_url(url: str) -> str | None:
    """Return an error message if ``url`` must not be fetched."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "Only http and https URLs can be fetched."
    if not await asyncio.to_thread(is_public_address, parsed.hostname):
        return "That address is not on the public internet, so it is not fetched."
    return None


async def fetch(url: str, client: httpx.AsyncClient) -> tuple[str, str, str]:
    """Fetch ``url`` following redirects manually so each hop is re-validated."""
    for _ in range(5):
        if (problem := await check_url(url)) is not None:
            raise ValueError(problem)
        async with client.stream("GET", url) as response:
            if response.is_redirect and response.headers.get("location"):
                url = urljoin(url, response.headers["location"])
                continue
            response.raise_for_status()
            chunks, size = [], 0
            async for chunk in response.aiter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size > _MAX_BYTES:
                    break
            body = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
            content_type = response.headers.get("content-type", "")
            if "html" in content_type or body.lstrip()[:15].lower().startswith(
                ("<!doctype", "<html")
            ):
                title, text = html_to_text(body)
                return url, title, text
            return url, "", body
    raise ValueError("Too many redirects.")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=20, follow_redirects=False, headers={"User-Agent": _USER_AGENT}
    )


def register(registry: ToolRegistry) -> None:
    @registry.tool(
        name="web_search",
        description=(
            "Search the web and return the top results (title, URL, snippet). Use it for current "
            "events or facts you are unsure of, then fetch_url on a result to read more."
        ),
        parameters={
            "properties": {
                "query": {"type": "string", "minLength": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
            },
            "required": ["query"],
        },
        risk=Risk.MODERATE,
        category="web",
        summarize=lambda a: f"Search the web for “{a.get('query', '')}”",
    )
    async def web_search(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            async with _client() as client:
                response = await client.post(
                    _SEARCH_URL, data={"q": args["query"]}, follow_redirects=True
                )
                response.raise_for_status()
        except httpx.HTTPError as exc:
            return ToolResult(f"Web search failed: {exc}", is_error=True)
        results = parse_search_results(response.text, int(args.get("limit", 5)))
        if not results:
            return ToolResult("The search returned no results.")
        text = "\n\n".join(
            f"{i}. {r['title']}\n{r['url']}\n{r['snippet']}" for i, r in enumerate(results, 1)
        )
        return ToolResult(text, untrusted=True, source=f"web search: {args['query']}")

    @registry.tool(
        name="fetch_url",
        description="Download a public web page and return its readable text.",
        parameters={
            "properties": {"url": {"type": "string", "description": "http(s) URL"}},
            "required": ["url"],
        },
        risk=Risk.MODERATE,
        category="web",
        summarize=lambda a: f"Read {a.get('url', '')}",
    )
    async def fetch_url(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            async with _client() as client:
                final_url, title, text = await fetch(args["url"].strip(), client)
        except (httpx.HTTPError, ValueError) as exc:
            return ToolResult(f"Could not fetch the page: {exc}", is_error=True)
        heading = f"Title: {title}\n\n" if title else ""
        return ToolResult(heading + text, untrusted=True, source=final_url)
