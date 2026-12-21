"""Regression test: refreshing the preview saves pending edits first."""

from html.parser import HTMLParser
from pathlib import Path

from test_findings_web import CHAPTER_URL, client_with_run


class RefreshButtons(HTMLParser):
    """Collect the attributes of buttons that fetch the preview."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[dict[str, str | None]] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        names = dict(attrs)
        if tag == "button" and (names.get("hx-get") or "").endswith(
            "/working-copy/preview"
        ):
            self.found.append(names)


def test_refresh_preview_flushes_the_autosave(tmp_path: Path) -> None:
    """The button reads the saved copy, so app.js must save before it."""
    client, _ = client_with_run(tmp_path)
    parser = RefreshButtons()

    parser.feed(client.get(CHAPTER_URL).text)

    (button,) = parser.found
    assert "data-save-first" in button
