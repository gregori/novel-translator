"""Tests for importing novels-site chapters as approved revisions."""

from pathlib import Path

import pytest
from test_bible_candidates import REVISED, add_run, catalog_path, registry
from typer.testing import CliRunner

from novel_translator.application.published_import import (
    ImportOutcome,
    ImportPublishedInput,
    ImportPublishedResult,
    ImportPublishedText,
    import_revision_id,
)
from novel_translator.application.review import create_revision_from_artifact
from novel_translator.cli.app import app
from novel_translator.domain.errors import ValidationError
from novel_translator.domain.models import ArtifactKind, RevisionKind
from novel_translator.domain.published import published_body
from novel_translator.infrastructure.published_sources import (
    CheckoutPublishedSource,
)
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text

RUN = "a" * 32
EDITED = "The school festival started today."


def publish(site: Path, chapter: int, body: str, newline: str = "\n") -> None:
    """Write a chapter the way the export renders it."""
    path = site / "src" / "content" / "novels" / "novel" / f"{chapter:03}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = f'---\nchapterTitle: "T"\npublishDate: 2026-12-01\n---\n\n{body}\n'
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))


def run_import(
    workspace: Workspace, site: Path, dry_run: bool = False
) -> ImportPublishedResult:
    """Import the test novel."""
    catalog = registry(workspace.storage.root)
    return ImportPublishedText(
        catalog, workspace, CheckoutPublishedSource(catalog, site)
    ).execute(ImportPublishedInput("novel", dry_run=dry_run))


def outcomes(result: ImportPublishedResult) -> list[ImportOutcome]:
    """Return the outcome of each compared chapter."""
    return [item.outcome for item in result.chapters]


def test_published_body_drops_the_front_matter() -> None:
    """Only the export front matter and surrounding blank lines go."""
    text = '---\ntitle: "x"\n---\n\n**Chapter 1**\n\nText.\n\n'

    assert published_body(text) == "**Chapter 1**\n\nText."
    with pytest.raises(ValidationError):
        published_body("No front matter.")
    with pytest.raises(ValidationError):
        published_body("---\ntitle: x\nText.")


def test_identical_crlf_publication_is_unchanged(tmp_path: Path) -> None:
    """CRLF and the front matter alone never create a revision."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    publish(tmp_path / "site", 1, REVISED, newline="\r\n")

    result = run_import(workspace, tmp_path / "site")

    assert outcomes(result) == [ImportOutcome.UNCHANGED]
    assert len(workspace.revisions.revision_records(RUN)) == 1


def test_edited_publication_becomes_an_approved_child(tmp_path: Path) -> None:
    """Dry run writes nothing; import approves a child of the artifact."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    (parent,) = workspace.revisions.revision_records(RUN)
    publish(tmp_path / "site", 1, EDITED)

    dry = run_import(workspace, tmp_path / "site", dry_run=True)
    assert outcomes(dry) == [ImportOutcome.WOULD_IMPORT]
    assert len(workspace.revisions.revision_records(RUN)) == 1

    result = run_import(workspace, tmp_path / "site")

    assert outcomes(result) == [ImportOutcome.IMPORTED]
    imported = workspace.revisions.revision_records(RUN)[-1]
    assert imported.revision_id == result.chapters[0].revision_id
    assert imported.revision_kind is RevisionKind.PUBLISHED_IMPORT
    assert imported.parent.revision_id == parent.revision_id
    assert imported.parent.content_hash == parent.content_hash
    approval = workspace.approvals.current_approval(RUN)
    assert approval is not None
    assert approval.content_hash == sha256_text(EDITED)


def test_repeated_import_writes_nothing(tmp_path: Path) -> None:
    """A second import compares against the imported revision."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    publish(tmp_path / "site", 1, EDITED)
    run_import(workspace, tmp_path / "site")
    events = len(workspace.approvals.approval_events(RUN))

    again = run_import(workspace, tmp_path / "site")

    assert outcomes(again) == [ImportOutcome.UNCHANGED]
    assert len(workspace.revisions.revision_records(RUN)) == 2
    assert len(workspace.approvals.approval_events(RUN)) == events


def test_interrupted_import_finishes_the_approval(tmp_path: Path) -> None:
    """A revision written before a crash is approved, not duplicated."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    (parent,) = workspace.revisions.revision_records(RUN)
    publish(tmp_path / "site", 1, EDITED)
    revision_id = import_revision_id(RUN, parent.content_hash, EDITED)
    create_revision_from_artifact(
        workspace,
        RUN,
        EDITED,
        ArtifactKind.REVISION,
        parent.revision_id,
        parent.content_hash,
        None,
        revision_id,
        RevisionKind.PUBLISHED_IMPORT,
    )

    result = run_import(workspace, tmp_path / "site")

    assert outcomes(result) == [ImportOutcome.ALREADY_IMPORTED]
    assert len(workspace.revisions.revision_records(RUN)) == 2
    approval = workspace.approvals.current_approval(RUN)
    assert approval is not None
    assert approval.artifact_id == revision_id


def test_missing_file_and_ambiguous_runs_degrade(tmp_path: Path) -> None:
    """Each problem is an issue of its chapter; others still import."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    add_run(workspace, "b" * 32, 2)
    add_run(workspace, "c" * 32, 2, novel="old-novel")
    add_run(workspace, "d" * 32, 3)
    add_run(workspace, "e" * 32, 1, novel="other")
    publish(tmp_path / "site", 1, EDITED)
    publish(tmp_path / "site", 2, EDITED)

    result = run_import(workspace, tmp_path / "site")

    assert [(c.chapter, c.outcome) for c in result.chapters] == [
        (1, ImportOutcome.IMPORTED)
    ]
    assert [issue.chapter for issue in result.issues] == [2, 3]
    assert "several approved runs" in result.issues[0].reason
    assert "Not published" in result.issues[1].reason


def test_cli_dry_run_lists_chapters(tmp_path: Path) -> None:
    """The CLI prints one line per approved chapter."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    publish(tmp_path / "site", 1, EDITED)

    result = CliRunner().invoke(
        app,
        [
            "site",
            "import",
            "novel",
            "--dry-run",
            "--site-root",
            str(tmp_path / "site"),
            "--config",
            str(catalog_path(tmp_path / "ws")),
            "--workspace",
            str(tmp_path / "ws"),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "chapter 1 (aaaaaaaa): would import" in result.output
