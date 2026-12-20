"""HTTP tests for the reviewer findings panel."""

import json
from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient
from test_bible_candidates import BIBLE, SOURCE, catalog_path

from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text
from novel_translator.web.app import asset_version, create_app

CHAPTER_URL = "/novels/novel/chapters/1"
DRAFT = "He sighed.\n\n*Well, that's fine.*\n"


class FindingRows(HTMLParser):
    """Collect finding rows and whether each one offers Apply."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict[str, str | None]] = []
        self.apply_buttons = 0

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        names = dict(attrs)
        if "data-quote" in names:
            self.rows.append(names)
        if "data-apply-finding" in names:
            self.apply_buttons += 1


def parse(html: str) -> FindingRows:
    """Parse the findings panel."""
    parser = FindingRows()
    parser.feed(html)
    return parser


def client_with_run(tmp_path: Path) -> tuple[TestClient, Path]:
    """Compose the app over one unapproved, verifiable run."""
    root = tmp_path / "ws"
    workspace = Workspace(root)
    run_dir = root / "runs" / ("a" * 32)
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": "a" * 32,
        "identity": {"novel": "novel", "chapter": 1},
        "provider": "opencode-go",
        "model": "model-a",
        "prompt_version": "v2",
        "status": "draft_completed",
        "bible_hash": sha256_text(BIBLE.model_dump_json()),
        "source_hash": sha256_text(SOURCE),
        "timestamp": "2026-12-01T10:00:00+00:00",
    }
    (run_dir / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
    (run_dir / "source.txt").write_text(SOURCE, encoding="utf-8")
    (run_dir / "bible.json").write_text(
        BIBLE.model_dump_json(), encoding="utf-8"
    )
    workspace.runs.save_draft("a" * 32, DRAFT)
    database = f"sqlite:///{(tmp_path / 'web.sqlite').as_posix()}"
    app = create_app(catalog_path(tmp_path), root, database)
    return TestClient(app), root


def test_chapter_page_loads_the_panel_lazily(tmp_path: Path) -> None:
    """The page defers the checks to a separate request."""
    client, _ = client_with_run(tmp_path)

    page = client.get(CHAPTER_URL)

    assert page.status_code == 200
    assert f'hx-get="{CHAPTER_URL}/findings"' in page.text
    assert f'src="/static/app.js?v={asset_version()}"' in page.text


def test_draft_findings_are_read_only(tmp_path: Path) -> None:
    """Without a working copy the panel lists but cannot apply."""
    client, _ = client_with_run(tmp_path)

    panel = parse(client.get(f"{CHAPTER_URL}/findings").text)

    assert [row["data-quote"] for row in panel.rows] == [
        "*Well, that's fine.*"
    ]
    assert panel.rows[0]["data-suggestion"] == "_Well, that's fine._"
    assert panel.apply_buttons == 0


def test_working_copy_findings_follow_saved_text(tmp_path: Path) -> None:
    """With a working copy the saved text is checked and Apply appears."""
    client, _ = client_with_run(tmp_path)
    client.post(f"{CHAPTER_URL}/working-copy", data={"run_choice": ""})
    page = client.get(CHAPTER_URL).text
    copy_id = page.split('name="working_copy_id" value="')[1][:32]
    client.post(
        f"{CHAPTER_URL}/working-copy/save",
        data={
            "working_copy_id": copy_id,
            "version": "1",
            "content": "_Fine._ and *Hmm.*",
            "run_choice": "",
        },
        headers={"X-Requested-With": "fetch"},
    )

    panel = parse(client.get(f"{CHAPTER_URL}/findings").text)

    assert [row["data-quote"] for row in panel.rows] == ["*Hmm.*"]
    assert panel.rows[0]["data-start"] == "12"
    assert panel.apply_buttons == 1


def test_dismissal_hides_the_finding_and_is_logged(tmp_path: Path) -> None:
    """A dismissed finding stays hidden and the log is append-only."""
    client, root = client_with_run(tmp_path)

    response = client.post(
        f"{CHAPTER_URL}/findings/dismiss",
        data={
            "rule": "italic-style",
            "target": "*Well, that's fine.*",
            "run_choice": "",
        },
    )

    assert response.status_code == 200
    assert parse(response.text).rows == []
    assert "1 dismissed" in client.get(f"{CHAPTER_URL}/findings").text
    log = root / "editorial" / "review_decisions.jsonl"
    (record,) = [json.loads(x) for x in log.read_text().splitlines()]
    assert record["run_id"] == "a" * 32
    assert record["checks_version"] == 2


def test_dismissal_requires_a_target(tmp_path: Path) -> None:
    """A blank target is rejected and nothing is logged."""
    client, root = client_with_run(tmp_path)

    response = client.post(
        f"{CHAPTER_URL}/findings/dismiss",
        data={"rule": "italic-style", "target": "", "run_choice": ""},
    )

    assert response.status_code >= 400
    assert not (root / "editorial" / "review_decisions.jsonl").exists()


def test_unverifiable_run_degrades_inside_the_panel(tmp_path: Path) -> None:
    """A run failing integrity explains itself without a full error page."""
    client, root = client_with_run(tmp_path)
    (root / "runs" / ("a" * 32) / "draft.md").write_text("x", encoding="utf-8")

    response = client.get(f"{CHAPTER_URL}/findings")

    assert response.status_code == 200
    assert "Checks unavailable" in response.text
    assert "<html" not in response.text
