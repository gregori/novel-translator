"""Tests for recurring substitutions suggested as bible candidates."""

import json
from pathlib import Path

from typer.testing import CliRunner

from novel_translator.application.approve import (
    ApproveArtifact,
    ArtifactApprovalInput,
)
from novel_translator.application.bible_candidates import (
    BibleCandidate,
    BibleCandidatesInput,
    ListBibleCandidates,
)
from novel_translator.application.review import (
    CreateRevision,
    CreateRevisionInput,
)
from novel_translator.cli.app import app
from novel_translator.domain.translation import TranslationBible
from novel_translator.infrastructure.catalog import NovelRegistry, load_catalog
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text

BIBLE = TranslationBible(title="Novel")
CATALOG_YAML = """novels:
  novel:
    title: Test Novel
    run_aliases:
      - old-novel
    bible: bible.yaml
    source_directory: sources
    export:
      repository: gregori/novels-site
      directory: src/content/novels/novel
      filename_template: "{chapter:03}.md"
    translation:
      provider: opencode-go
      model: catalog-model
"""


def catalog_path(tmp_path: Path) -> Path:
    """Write a catalog registering "novel" with the alias "old-novel"."""
    root = tmp_path / "catalog"
    (root / "sources").mkdir(parents=True, exist_ok=True)
    (root / "bible.yaml").write_text("title: Novel\n", encoding="utf-8")
    config = root / "novels.yaml"
    config.write_text(CATALOG_YAML, encoding="utf-8")
    return config


def registry(tmp_path: Path) -> NovelRegistry:
    """Load the test catalog."""
    return load_catalog(catalog_path(tmp_path))


SOURCE = "文化祭"
DRAFT = "The cultural fair began today."
REVISED = "The school festival began today."


def add_run(
    workspace: Workspace,
    run_id: str,
    chapter: int,
    novel: str = "novel",
    revised: str = REVISED,
) -> None:
    """Persist a complete run and approve its single revision."""
    run_dir = workspace.storage.root / "runs" / run_id
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": run_id,
        "identity": {"novel": novel, "chapter": chapter},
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
    workspace.runs.save_draft(run_id, DRAFT)
    revision = (
        CreateRevision(workspace)
        .execute(CreateRevisionInput(run_id, revised))
        .revision_id
    )
    ApproveArtifact(workspace).execute(ArtifactApprovalInput(run_id, revision))


def candidates(workspace: Workspace, min_chapters: int = 3):  # noqa: ANN201
    """Run the use case for the default novel."""
    catalog = registry(workspace.storage.root)
    return ListBibleCandidates(catalog, workspace).execute(
        BibleCandidatesInput("novel", min_chapters)
    )


def test_substitution_in_three_chapters_is_a_candidate(tmp_path: Path) -> None:
    """Recurrence counts distinct chapters, not runs."""
    workspace = Workspace(tmp_path)
    add_run(workspace, "a" * 32, 1)
    add_run(workspace, "b" * 32, 2)
    add_run(workspace, "c" * 32, 2)

    assert candidates(workspace).candidates == ()

    add_run(workspace, "d" * 32, 3)
    result = candidates(workspace)

    assert result.candidates == (
        BibleCandidate("cultural fair", "school festival", (1, 2, 3)),
    )
    assert result.measured_runs == 4


def test_other_novels_are_ignored_and_damage_degrades(tmp_path: Path) -> None:
    """A corrupt run is reported without hiding the remaining runs."""
    workspace = Workspace(tmp_path)
    add_run(workspace, "a" * 32, 1)
    add_run(workspace, "b" * 32, 2)
    add_run(workspace, "e" * 32, 3, novel="other")
    add_run(workspace, "f" * 32, 4)
    (tmp_path / "runs" / ("f" * 32) / "draft.md").write_text(
        "tampered", encoding="utf-8"
    )

    result = candidates(workspace, min_chapters=2)

    assert result.measured_runs == 2
    assert [issue.run_id for issue in result.issues] == ["f" * 32]
    assert result.candidates[0].chapters == (1, 2)


def test_cli_lists_candidates(tmp_path: Path) -> None:
    """The CLI prints candidates with their chapters."""
    workspace = Workspace(tmp_path)
    for index, run_id in enumerate(("a" * 32, "b" * 32, "c" * 32), start=1):
        add_run(workspace, run_id, index)

    result = CliRunner().invoke(
        app,
        [
            "metrics",
            "candidates",
            "novel",
            "--workspace",
            str(tmp_path),
            "--config",
            str(catalog_path(tmp_path)),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Approved runs measured: 3" in result.output
    assert "cultural fair -> school festival (chapters 1, 2, 3)" in (
        result.output
    )


def test_runs_recorded_under_an_alias_belong_to_the_novel(
    tmp_path: Path,
) -> None:
    """Historical run identities declared as run_aliases are measured."""
    workspace = Workspace(tmp_path)
    add_run(workspace, "a" * 32, 1, novel="old-novel")
    add_run(workspace, "b" * 32, 2)

    result = candidates(workspace, min_chapters=2)

    assert result.measured_runs == 2
    assert result.candidates[0].chapters == (1, 2)
