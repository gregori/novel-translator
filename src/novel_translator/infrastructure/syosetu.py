"""Read public, numbered Syosetu (Narou) episodes."""

import re
from html.parser import HTMLParser

import httpx

from novel_translator.domain.errors import ValidationError
from novel_translator.domain.translation import SourceDocument

SYOSETU_ROOT = re.compile(r"https://ncode\.syosetu\.com/n[0-9]+[a-z]+/?")
_EPISODE = re.compile(
    r"https://ncode\.syosetu\.com/n[0-9]+[a-z]+/[1-9][0-9]*/?"
)
_VOID = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


class SyosetuEpisodeParser(HTMLParser):
    """Read the title and main story paragraphs, excluding author notes."""

    def __init__(self) -> None:
        super().__init__()
        self._stack: list[str] = []
        self._title_depth = 0
        self._body_depth = 0
        self._paragraph_depth = 0
        self._title_parts: list[str] = []
        self._paragraph_parts: list[str] = []
        self._paragraphs: list[str] = []
        self._titles = 0
        self._bodies = 0

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        classes = set((dict(attrs).get("class") or "").split())
        if tag == "br" and self._paragraph_depth:
            self._paragraph_parts.append("\n")
        if tag in _VOID:
            return
        self._stack.append(tag)
        depth = len(self._stack)
        if "p-novel__title" in classes and not self._title_depth:
            self._title_depth = depth
            self._titles += 1
        if (
            "p-novel__text" in classes
            and not any(c.startswith("p-novel__text--") for c in classes)
            and not self._body_depth
        ):
            self._body_depth = depth
            self._bodies += 1
        if tag == "p" and self._body_depth and not self._paragraph_depth:
            self._paragraph_depth = depth
            self._paragraph_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID or not self._stack or self._stack[-1] != tag:
            return
        depth = len(self._stack)
        if self._paragraph_depth == depth:
            paragraph = "".join(self._paragraph_parts).rstrip("\r\n")
            self._paragraphs.append(paragraph if paragraph.strip() else "")
            self._paragraph_depth = 0
        if self._title_depth == depth:
            self._title_depth = 0
        if self._body_depth == depth:
            self._body_depth = 0
        self._stack.pop()

    def handle_data(self, data: str) -> None:
        if self._paragraph_depth:
            self._paragraph_parts.append(data)
        elif self._title_depth:
            self._title_parts.append(data)

    def document(self, url: str) -> SourceDocument:
        """Return a source only when one unambiguous story body is present."""
        title = "".join(self._title_parts).strip()
        body = "\n".join(self._paragraphs).strip("\r\n")
        if (
            self._titles != 1
            or self._bodies != 1
            or self._title_depth
            or self._body_depth
            or not title
            or not body.strip()
        ):
            raise ValidationError(
                "Syosetu page did not contain one episode title and body."
            )
        return SourceDocument(f"{title}\n\n{body}", url, title)


def read_syosetu_source(url: str) -> SourceDocument:
    """Download one canonical public episode without following redirects."""
    if _EPISODE.fullmatch(url) is None:
        raise ValidationError(
            "Use a public Syosetu episode URL: "
            "https://ncode.syosetu.com/<ncode>/<episode>/."
        )
    canonical = url.rstrip("/") + "/"
    try:
        response = httpx.get(canonical, timeout=120.0, follow_redirects=False)
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise ValidationError(
            f"Could not download Syosetu source: {type(error).__name__}."
        ) from error
    parser = SyosetuEpisodeParser()
    parser.feed(response.text)
    parser.close()
    return parser.document(canonical)
