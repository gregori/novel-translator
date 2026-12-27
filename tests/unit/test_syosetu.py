"""Regression tests for public Syosetu episode ingestion."""

from unittest.mock import Mock

import httpx
import pytest

from novel_translator.domain.errors import ValidationError
from novel_translator.domain.translation import SourceDocument
from novel_translator.infrastructure.source import read_source

URL = "https://ncode.syosetu.com/n1234ab/5/"
HTML = """
<html><body><nav>Navigation</nav>
<h1 class="p-novel__title p-novel__title--rensai">An original test title</h1>
<div class="p-novel__text p-novel__text--preface"><p>Preface</p></div>
<div class="js-novel-text p-novel__text">
<p id="L1"> First <ruby>word<rp>(</rp><rt>reading</rt><rp>)</rp></ruby></p>
<p id="L2"><br></p><p id="L3">Second<br />line</p>
</div>
<div class="p-novel__text p-novel__text--afterword"><p>Afterword</p></div>
<footer>Footer</footer></body></html>
"""


def test_syosetu_source(monkeypatch: pytest.MonkeyPatch) -> None:
    get = Mock(
        return_value=httpx.Response(
            200, request=httpx.Request("GET", URL), text=HTML
        )
    )
    monkeypatch.setattr(httpx, "get", get)
    assert read_source(URL.rstrip("/")) == SourceDocument(
        "An original test title\n\n First word(reading)\n\nSecond\nline",
        URL,
        "An original test title",
    )
    get.assert_called_once_with(URL, timeout=120.0, follow_redirects=False)


@pytest.mark.parametrize(
    "url",
    [
        "https://ncode.syosetu.com/n1234ab/",
        "https://ncode.syosetu.com/n1234ab/0/",
        "https://ncode.syosetu.com/n1234ab/5/?x=y",
        "https://user@ncode.syosetu.com/n1234ab/5/",
        "https://ncode.syosetu.com:444/n1234ab/5/",
        "https://ncode.syosetu.com.example.test/n1234ab/5/",
        "http://ncode.syosetu.com/n1234ab/5/",
    ],
)
def test_invalid_syosetu_urls(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    get = Mock()
    monkeypatch.setattr(httpx, "get", get)
    with pytest.raises(ValidationError):
        read_source(url)
    get.assert_not_called()


@pytest.mark.parametrize(
    "status, html",
    [
        (302, HTML),
        (404, HTML),
        (200, "<html>Not a story</html>"),
        (
            200,
            HTML.replace(
                'class="js-novel-text p-novel__text"', 'class="else"'
            ),
        ),
        (200, HTML + HTML),
    ],
)
def test_invalid_response(
    status: int, html: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    get = Mock(
        return_value=httpx.Response(
            status,
            request=httpx.Request("GET", URL),
            text=html,
            headers={"Location": "https://example.test/"},
        )
    )
    monkeypatch.setattr(httpx, "get", get)
    with pytest.raises(ValidationError):
        read_source(URL)
    get.assert_called_once()
