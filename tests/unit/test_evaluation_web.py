"""HTTP tests for the reviewer evaluation on the metrics page."""

from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient
from test_bible_candidates import add_run, catalog_path

from novel_translator.infrastructure.workspace import Workspace
from novel_translator.web.app import create_app

METRICS_URL = "/novels/novel/metrics"


class Panel(HTMLParser):
    """Collect table cells, uncovered edits and technical issues."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.changes: list[tuple[str, str]] = []
        self.issues: list[str] = []
        self._tag: str | None = None
        self._before = ""

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag == "tr":
            self.rows.append([])
        classes = (dict(attrs).get("class") or "").split()
        self._tag = "code" if "code" in classes else tag

    def handle_endtag(self, tag: str) -> None:
        self._tag = None
        if tag == "tr" and not self.rows[-1]:
            self.rows.pop()

    def handle_data(self, data: str) -> None:
        if self._tag == "td":
            self.rows[-1].append(data.strip())
        elif self._tag == "del":
            self._before = data
        elif self._tag == "ins":
            self.changes.append((self._before, data))
        elif self._tag == "code":
            self.issues.append(data)


def build(tmp_path: Path, chapters: int) -> TestClient:
    """Compose the app over approved runs of chapters 1..N."""
    workspace = Workspace(tmp_path / "ws")
    for chapter in range(1, chapters + 1):
        add_run(workspace, "abcde"[chapter - 1] * 32, chapter)
    database = f"sqlite:///{(tmp_path / 'web.sqlite').as_posix()}"
    app = create_app(catalog_path(tmp_path), workspace.storage.root, database)
    return TestClient(app)


def panel(client: TestClient) -> tuple[Panel, str]:
    """Fetch and parse the evaluation panel."""
    html = client.get(f"{METRICS_URL}/evaluation").text
    parser = Panel()
    parser.feed(html)
    return parser, html


def test_metrics_page_loads_the_evaluation_lazily(tmp_path: Path) -> None:
    """The replay runs in its own request, not in the page."""
    page = build(tmp_path, 1).get(METRICS_URL)

    assert page.status_code == 200
    assert f'hx-get="{METRICS_URL}/evaluation"' in page.text


def test_uncovered_edits_are_listed_by_chapter(tmp_path: Path) -> None:
    """With no history the only edit is uncovered and no rule shows."""
    parsed, html = panel(build(tmp_path, 1))

    assert parsed.changes == [("cultural fair", "school festival")]
    assert parsed.rows == []
    assert "1 approved runs · 1 edits · coverage 0.0%" in html


def test_rule_table_matches_the_cli_numbers(tmp_path: Path) -> None:
    """Four chapters confirm the recurring substitution everywhere."""
    parsed, _ = panel(build(tmp_path, 4))

    assert parsed.rows == [
        ["recurring-substitution", "4", "4", "100.0%", "4", "0"],
    ]
    assert parsed.changes == []


def test_damaged_run_degrades_in_place(tmp_path: Path) -> None:
    """A tampered draft is an issue, while the other run still counts."""
    client = build(tmp_path, 2)
    draft = tmp_path / "ws" / "runs" / ("a" * 32) / "draft.md"
    draft.write_text("tampered", encoding="utf-8")

    parsed, html = panel(client)

    assert parsed.issues == ["a" * 32]
    assert "1 approved runs" in html
