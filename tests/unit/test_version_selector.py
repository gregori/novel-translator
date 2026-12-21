"""HTTP tests for choosing which version the preview and findings show."""

from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient
from test_findings_web import CHAPTER_URL, client_with_run, parse
from test_preview_refresh import freeze_revision

REVISED = "_Revised line._ and *Still starred.*\n"


class VersionSelects(HTMLParser):
    """Collect each version select's options and selected value."""

    def __init__(self) -> None:
        super().__init__()
        self.options: dict[str, list[str]] = {}
        self.selected: dict[str, str] = {}
        self._current: str | None = None

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        names = dict(attrs)
        if tag == "select" and names.get("name") == "version":
            self._current = names.get("id") or ""
            self.options[self._current] = []
        elif tag == "option" and self._current is not None:
            value = names.get("value") or ""
            self.options[self._current].append(value)
            if "selected" in names:
                self.selected[self._current] = value

    def handle_endtag(self, tag: str) -> None:
        if tag == "select":
            self._current = None


def selects(client: TestClient) -> VersionSelects:
    """Parse the chapter page's version selects."""
    parser = VersionSelects()
    parser.feed(client.get(CHAPTER_URL).text)
    return parser


def revised_client(tmp_path: Path) -> TestClient:
    """Compose the app over a run with one frozen revision."""
    client, _ = client_with_run(tmp_path)
    freeze_revision(client, REVISED)
    return client


def test_selects_list_versions_newest_first(tmp_path: Path) -> None:
    """Both selects offer revision and draft, the revision selected."""
    client = revised_client(tmp_path)
    client.post(f"{CHAPTER_URL}/working-copy", data={"run_choice": ""})

    page = selects(client)

    for name in ("preview-version", "findings-version"):
        assert page.options[name] == ["working", "1", "draft"]
        assert page.selected[name] == "working"


def test_preview_renders_the_selected_version(tmp_path: Path) -> None:
    """The preview route renders the revision or the draft on request."""
    client = revised_client(tmp_path)
    url = f"{CHAPTER_URL}/working-copy/preview"

    newest = client.get(url).text
    revision = client.get(url, params={"version": "1"}).text
    draft = client.get(url, params={"version": "draft"}).text

    assert "Revised line." in newest
    assert "Revised line." in revision
    assert "He sighed." in draft and "Revised line." not in draft


def test_findings_check_the_selected_version(tmp_path: Path) -> None:
    """Findings follow the selected text and Apply needs a working copy."""
    client = revised_client(tmp_path)
    url = f"{CHAPTER_URL}/findings"

    revision = client.get(url, params={"version": "1"}).text
    draft = client.get(url, params={"version": "draft"}).text

    assert [r["data-quote"] for r in parse(revision).rows] == [
        "*Still starred.*"
    ]
    assert "on the revision 1" in revision
    assert [r["data-quote"] for r in parse(draft).rows] == [
        "*Well, that's fine.*"
    ]
    assert "on the generated draft" in draft
    assert parse(revision).apply_buttons == 0


def test_dismiss_keeps_the_selected_version(tmp_path: Path) -> None:
    """Dismissing from a revision re-renders that revision's findings."""
    client = revised_client(tmp_path)
    panel = client.get(f"{CHAPTER_URL}/findings", params={"version": "1"})
    target = panel.text.split('name="target" value="')[1].split('"')[0]

    response = client.post(
        f"{CHAPTER_URL}/findings/dismiss",
        data={
            "rule": "italic-style",
            "target": target,
            "run_choice": "",
            "version": "1",
        },
    )

    assert "on the revision 1" in response.text
    assert parse(response.text).rows == []


def test_unknown_or_stale_version_is_reported(tmp_path: Path) -> None:
    """A bad version or a frozen working copy explains what to do."""
    client = revised_client(tmp_path)
    url = f"{CHAPTER_URL}/working-copy/preview"

    unknown = client.get(url, params={"version": "9"}).text
    stale = client.get(url, params={"version": "working"}).text

    assert "Unknown version: 9." in unknown
    assert "Reload the chapter." in stale
