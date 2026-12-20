"""Aggregation and web tests for novel editorial metrics."""

import json
from html.parser import HTMLParser
from pathlib import Path

import pytest
from test_bible_candidates import add_run, registry
from test_web import build_client

from novel_translator.application.novel_metrics import (
    NovelMetrics,
    NovelMetricsInput,
)
from novel_translator.infrastructure.workspace import Workspace


def set_model(workspace: Workspace, run_id: str, model: str) -> None:
    """Rewrite the model recorded in one run's metadata."""
    path = workspace.storage.root / "runs" / run_id / "run.json"
    metadata = json.loads(path.read_text(encoding="utf-8"))
    metadata["model"] = model
    path.write_text(json.dumps(metadata), encoding="utf-8")


def seed(workspace: Workspace) -> None:
    """Two model-a chapters with edits and one model-b chapter without."""
    add_run(workspace, "a" * 32, 1)
    add_run(workspace, "b" * 32, 2)
    add_run(workspace, "c" * 32, 3, revised="The cultural fair began today.")
    set_model(workspace, "c" * 32, "model-b")


def test_groups_by_model_and_prompt(tmp_path: Path) -> None:
    """Runs are summarized overall and per model and prompt version."""
    workspace = Workspace(tmp_path)
    seed(workspace)

    result = NovelMetrics(registry(tmp_path), workspace).execute(
        NovelMetricsInput("novel")
    )

    assert [r.identity.chapter for r in result.chapters] == [1, 2, 3]
    assert [(g.model, g.prompt_version, g.runs) for g in result.groups] == [
        ("model-a", "v2", 2),
        ("model-b", "v2", 1),
    ]
    model_a, model_b = result.groups
    assert model_a.median_edit_rate == pytest.approx(2 / 5)
    assert model_b.mean_edit_rate == 0.0
    assert result.overall is not None
    assert result.overall.runs == 3
    assert result.overall.median_edit_rate == pytest.approx(2 / 5)
    assert result.overall.draft_term_adherence is None


def test_novel_without_approvals_has_no_summary(tmp_path: Path) -> None:
    """An empty novel yields no overall group instead of failing."""
    result = NovelMetrics(registry(tmp_path), Workspace(tmp_path)).execute(
        NovelMetricsInput("novel")
    )

    assert result.overall is None
    assert result.groups == ()


class _Page(HTMLParser):
    """Collect links, table cells and technical-details text."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.cells: list[str] = []
        self.tech_text = ""
        self._cell = False
        self._tech_depth = 0

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = dict(attrs)
        if tag == "a" and values.get("href"):
            self.links.append(values["href"] or "")
        if tag == "td":
            self._cell = True
            self.cells.append("")
        if tag == "details" and "tech" in (values.get("class") or ""):
            self._tech_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "td":
            self._cell = False
        if tag == "details" and self._tech_depth:
            self._tech_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._cell:
            self.cells[-1] += data.strip()
        if self._tech_depth:
            self.tech_text += data


def parse(html: str) -> _Page:
    """Parse one rendered page."""
    page = _Page()
    page.feed(html)
    return page


def test_metrics_page_renders_groups_chapters_and_details(
    tmp_path: Path,
) -> None:
    """The page links chapters and keeps hashes in technical details."""
    client, root = build_client(tmp_path)
    workspace = Workspace(root)
    seed(workspace)
    add_run(workspace, "d" * 32, 4)
    (root / "runs" / ("d" * 32) / "draft.md").write_text(
        "tampered", encoding="utf-8"
    )

    response = client.get("/novels/novel/metrics")

    assert response.status_code == 200
    page = parse(response.text)
    assert "/novels/novel/chapters/3" in page.links
    assert "model-b" in page.cells
    assert "40.0%" in page.cells
    assert "a" * 32 in page.tech_text
    assert "d" * 32 in page.tech_text
    assert "a" * 32 not in "".join(page.cells)


def test_metrics_page_empty_state_and_unknown_novel(tmp_path: Path) -> None:
    """Empty novels show guidance; unknown novels are 404."""
    client, _ = build_client(tmp_path)

    empty = client.get("/novels/novel/metrics")
    missing = client.get("/novels/missing/metrics")

    assert empty.status_code == 200
    assert "No measurable approved chapters yet." in empty.text
    assert missing.status_code == 404


def test_dashboard_and_novel_page_link_to_metrics(tmp_path: Path) -> None:
    """Metrics are reachable from the dashboard and the novel page."""
    client, _ = build_client(tmp_path)

    for url in ("/", "/novels/novel"):
        assert "/novels/novel/metrics" in parse(client.get(url).text).links
