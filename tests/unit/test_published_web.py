"""HTTP tests for the published text panel and its import."""

from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient
from test_bible_candidates import REVISED, add_run, catalog_path
from test_published_import import EDITED, RUN, publish

from novel_translator.domain.models import RevisionKind
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.web.app import create_app

CHAPTER_URL = "/novels/novel/chapters/1"


class Panel(HTMLParser):
    """Collect the import form actions and diff lines of the panel."""

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[str | None] = []
        self.lines: dict[str, list[str]] = {"add": [], "del": []}
        self._css: str | None = None

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        names = dict(attrs)
        if tag == "form":
            self.forms.append(names.get("action"))
        classes = (names.get("class") or "").split()
        self._css = next((c for c in ("add", "del") if c in classes), None)

    def handle_data(self, data: str) -> None:
        if self._css:
            self.lines[self._css].append(data)
            self._css = None


def panel(client: TestClient) -> tuple[Panel, str]:
    """Fetch and parse the panel."""
    html = client.get(f"{CHAPTER_URL}/published").text
    parser = Panel()
    parser.feed(html)
    return parser, html


def build(tmp_path: Path, site: bool = True) -> tuple[TestClient, Workspace]:
    """Compose the app over one approved run and an optional checkout."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    (tmp_path / "site").mkdir()
    database = f"sqlite:///{(tmp_path / 'web.sqlite').as_posix()}"
    app = create_app(
        catalog_path(tmp_path),
        workspace.storage.root,
        database,
        site_root=tmp_path / "site" if site else None,
    )
    return TestClient(app), workspace


def test_panel_needs_a_site_checkout(tmp_path: Path) -> None:
    """Without a checkout the page offers no comparison at all."""
    client, _ = build(tmp_path, site=False)

    page = client.get(CHAPTER_URL)

    assert page.status_code == 200
    assert f'hx-get="{CHAPTER_URL}/published"' not in page.text


def test_differing_text_shows_the_diff_and_imports(tmp_path: Path) -> None:
    """The diff compares approved and published; import approves it."""
    client, workspace = build(tmp_path)
    publish(tmp_path / "site", 1, EDITED)
    assert f'hx-get="{CHAPTER_URL}/published"' in client.get(CHAPTER_URL).text

    parsed, _ = panel(client)

    assert parsed.forms == [f"{CHAPTER_URL}/published/import"]
    assert parsed.lines == {
        "add": ["+++ published", "+" + EDITED],
        "del": ["--- approved", "-" + REVISED],
    }

    response = client.post(
        f"{CHAPTER_URL}/published/import",
        data={"run_choice": ""},
        follow_redirects=False,
    )

    assert response.status_code == 303
    records = workspace.revisions.revision_records(RUN)
    assert records[-1].revision_kind is RevisionKind.PUBLISHED_IMPORT
    approval = workspace.approvals.current_approval(RUN)
    assert approval is not None
    assert approval.artifact_id == records[-1].revision_id
    after, html = panel(client)
    assert after.forms == []
    assert "matches the approved artifact" in html


def test_matching_and_missing_text_degrade_in_place(tmp_path: Path) -> None:
    """Equal text says so; a missing file is a chapter notice, not a 500."""
    client, _ = build(tmp_path)

    _, missing = panel(client)
    publish(tmp_path / "site", 1, REVISED)
    parsed, matching = panel(client)

    assert "Not published at" in missing
    assert "matches the approved artifact" in matching
    assert parsed.forms == []


def test_stale_working_copy_is_flagged(tmp_path: Path) -> None:
    """An editing session over the old artifact stays, with a notice."""
    client, workspace = build(tmp_path)
    publish(tmp_path / "site", 1, EDITED)
    client.post(f"{CHAPTER_URL}/working-copy", data={"run_choice": ""})
    client.post(f"{CHAPTER_URL}/published/import", data={"run_choice": ""})

    _, html = panel(client)

    assert "working copy is based on another artifact" in html
    assert workspace.revisions.revision_records(RUN)


def test_reapproving_the_parent_offers_the_import_again(
    tmp_path: Path,
) -> None:
    """An existing import is approved again without a duplicate revision."""
    client, workspace = build(tmp_path)
    publish(tmp_path / "site", 1, EDITED)
    client.post(f"{CHAPTER_URL}/published/import", data={"run_choice": ""})
    parent, imported = workspace.revisions.revision_records(RUN)
    client.post(
        f"{CHAPTER_URL}/approval", data={"run_choice": "", "revision": "1"}
    )

    parsed, html = panel(client)
    client.post(f"{CHAPTER_URL}/published/import", data={"run_choice": ""})

    assert "imported before" in html
    assert parsed.forms == [f"{CHAPTER_URL}/published/import"]
    approval = workspace.approvals.current_approval(RUN)
    assert approval is not None
    assert approval.artifact_id == imported.revision_id
    assert len(workspace.revisions.revision_records(RUN)) == 2
    assert parent.revision_id != imported.revision_id
