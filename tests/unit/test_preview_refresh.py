"""Regression tests: the preview shows the newest reviewable text."""

from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient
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


def freeze_revision(client: TestClient, content: str) -> None:
    """Start a working copy, save content and freeze it into a revision."""
    client.post(f"{CHAPTER_URL}/working-copy", data={"run_choice": ""})
    page = client.get(CHAPTER_URL).text
    copy_id = page.split('name="working_copy_id" value="')[1][:32]
    client.post(
        f"{CHAPTER_URL}/working-copy/save",
        data={
            "working_copy_id": copy_id,
            "version": "1",
            "content": content,
            "run_choice": "",
        },
        headers={"X-Requested-With": "fetch"},
    )
    client.post(
        f"{CHAPTER_URL}/revision",
        data={"working_copy_id": copy_id, "note": "", "run_choice": ""},
    )


def test_preview_shows_the_latest_revision(tmp_path: Path) -> None:
    """Freezing discards the copy; the preview must not fall back to draft."""
    client, _ = client_with_run(tmp_path)
    freeze_revision(client, "Revised heading text.")

    page = client.get(CHAPTER_URL).text
    refreshed = client.get(f"{CHAPTER_URL}/working-copy/preview").text

    tab = page.split('id="preview-target"')[1].split("</div>")[0]
    assert "Revised heading text." in tab
    assert "Revised heading text." in refreshed
