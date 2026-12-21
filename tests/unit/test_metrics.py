"""Use-case and CLI tests for chapter edit metrics."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from novel_translator.application.approve import (
    ApproveArtifact,
    ArtifactApprovalInput,
    RevokeApproval,
)
from novel_translator.application.metrics import (
    ChapterEditMetrics,
    ChapterEditMetricsInput,
)
from novel_translator.application.review import (
    CreateRevision,
    CreateRevisionInput,
)
from novel_translator.cli.app import app
from novel_translator.domain.errors import ApprovalRequired, IntegrityError
from novel_translator.domain.models import ApprovalEvent, ArtifactKind
from novel_translator.domain.translation import (
    BibleCharacter,
    TranslationBible,
)
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text

RUN_ID = "2" * 32
DRAFT = "Episode 1: Test\n\nHaruto-san looked at the sky.\nIt was blue."
SOURCE = "第1話\n\n春人さんは空を見た。"
BIBLE = TranslationBible(
    title="Novel",
    characters=[BibleCharacter(name="Haruto", aliases=["Haruto-san"])],
    terminology={"空": "sky", "海": "sea"},
    version="1.0",
)


def make_run(tmp_path: Path, run_id: str = RUN_ID) -> Workspace:
    """Create a run with complete metadata and a verified draft."""
    workspace = Workspace(tmp_path)
    run_dir = tmp_path / "runs" / run_id
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": run_id,
        "identity": {"novel": "novel", "chapter": 3},
        "provider": "opencode-go",
        "model": "model-a",
        "prompt_version": "v2",
        "bible_version": "1.0",
        "bible_hash": sha256_text(BIBLE.model_dump_json()),
        "source_hash": sha256_text(SOURCE),
        "timestamp": "2026-12-01T10:00:00+00:00",
    }
    (run_dir / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
    (run_dir / "source.txt").write_text(SOURCE, encoding="utf-8")
    (run_dir / "bible.json").write_text(
        BIBLE.model_dump_json(indent=2), encoding="utf-8"
    )
    workspace.runs.save_draft(run_id, DRAFT)
    return workspace


def revise(
    workspace: Workspace, content: str, parent: str | None = None
) -> str:
    """Create a revision and return its ID."""
    return (
        CreateRevision(workspace)
        .execute(CreateRevisionInput(RUN_ID, content, parent))
        .revision_id
    )


def approve(workspace: Workspace, revision_id: str | None = None) -> None:
    """Approve the selected artifact."""
    ApproveArtifact(workspace).execute(
        ArtifactApprovalInput(RUN_ID, revision_id)
    )


def measure(workspace: Workspace):  # noqa: ANN201
    """Compute metrics for the default run."""
    return ChapterEditMetrics(workspace).execute(
        ChapterEditMetricsInput(RUN_ID)
    )


def test_approved_revision_chain_metrics(tmp_path: Path) -> None:
    """Metrics measure draft to the approved revision with provenance."""
    workspace = make_run(tmp_path)
    first = revise(workspace, DRAFT.replace("Haruto-san", "Haruto"))
    second = revise(
        workspace,
        DRAFT.replace("Haruto-san", "Haruto") + "\nA new line.",
        first,
    )
    approve(workspace, second)

    result = measure(workspace)

    assert result.approved_kind is ArtifactKind.REVISION
    assert result.approved_id == second
    assert result.revision_count == 2
    assert (result.counts.lines_changed, result.counts.lines_added) == (1, 1)
    assert result.counts.words_changed == 4
    assert result.model == "model-a"
    assert result.identity.chapter == 3
    assert result.translated_at == "2026-12-01T10:00:00+00:00"
    assert result.seconds_to_approval > 0


def test_draft_approved_without_revision_has_zero_edits(
    tmp_path: Path,
) -> None:
    """A directly approved draft is a legitimate zero-edit result."""
    workspace = make_run(tmp_path)
    approve(workspace)

    result = measure(workspace)

    assert result.approved_kind is ArtifactKind.GENERATED_DRAFT
    assert result.revision_count == 0
    assert result.counts.words_changed == 0
    assert result.approved_hash == result.draft_hash


def test_latest_still_approved_artifact_wins(tmp_path: Path) -> None:
    """Revoking the newest approval falls back to the earlier approval."""
    workspace = make_run(tmp_path)
    revision = revise(workspace, DRAFT + "\nMore.")
    approve(workspace)
    approve(workspace, revision)
    assert measure(workspace).approved_id == revision

    RevokeApproval(workspace).execute(ArtifactApprovalInput(RUN_ID, revision))

    assert measure(workspace).approved_kind is ArtifactKind.GENERATED_DRAFT


def test_revoked_only_approval_is_rejected(tmp_path: Path) -> None:
    """A run whose only approval was revoked has no metrics."""
    workspace = make_run(tmp_path)
    approve(workspace)
    RevokeApproval(workspace).execute(ArtifactApprovalInput(RUN_ID))

    with pytest.raises(ApprovalRequired):
        measure(workspace)


def test_tampered_draft_is_an_integrity_error(tmp_path: Path) -> None:
    """Draft bytes are verified before measuring."""
    workspace = make_run(tmp_path)
    revision = revise(workspace, DRAFT + "\nMore.")
    approve(workspace, revision)
    (tmp_path / "runs" / RUN_ID / "draft.md").write_text(
        "tampered", encoding="utf-8"
    )

    with pytest.raises(IntegrityError):
        measure(workspace)


def test_metrics_do_not_write_to_workspace(tmp_path: Path) -> None:
    """Computing metrics leaves every workspace file untouched."""
    workspace = make_run(tmp_path)
    approve(workspace, revise(workspace, DRAFT + "\nMore."))
    before = {
        path: path.read_bytes()
        for path in tmp_path.rglob("*")
        if path.is_file()
    }

    measure(workspace)

    after = {
        path: path.read_bytes()
        for path in tmp_path.rglob("*")
        if path.is_file()
    }
    assert after == before


def test_cli_metrics_chapter_text_and_json(tmp_path: Path) -> None:
    """The CLI renders readable output and a JSON payload."""
    workspace = make_run(tmp_path / "ws")
    approve(
        workspace, revise(workspace, DRAFT.replace("Haruto-san", "Haruto"))
    )
    args = ["metrics", "chapter", RUN_ID, "--workspace", str(tmp_path / "ws")]

    text = CliRunner().invoke(app, args)
    as_json = CliRunner().invoke(app, [*args, "--json"])

    assert text.exit_code == 0, text.output
    assert "Words changed: 1/11 (9.1%)" in text.output
    assert "Approved: revision (1 in chain)" in text.output
    payload = json.loads(as_json.output)
    assert payload["counts"]["words_changed"] == 1
    assert payload["counts"]["edit_rate"] == pytest.approx(1 / 11)
    assert payload["approved_kind"] == "revision"
    assert payload["metrics_version"] == 2


def test_cli_metrics_without_approval_fails_cleanly(tmp_path: Path) -> None:
    """A run without approval exits with an expected error."""
    make_run(tmp_path / "ws")

    result = CliRunner().invoke(
        app,
        ["metrics", "chapter", RUN_ID, "--workspace", str(tmp_path / "ws")],
    )

    assert result.exit_code == 2
    assert "no approved artifact" in result.output


def test_legacy_v1_draft_approval_is_supported(tmp_path: Path) -> None:
    """Schema-v1 draft approvals select the generated draft."""
    workspace = make_run(tmp_path)
    draft_hash = workspace.runs.generated_draft(RUN_ID).content_hash
    workspace.approvals.append_approval(
        ApprovalEvent(RUN_ID, draft_hash, True, "2026-12-02T10:00:00+00:00")
    )

    result = measure(workspace)

    assert result.approved_kind is ArtifactKind.GENERATED_DRAFT
    assert result.seconds_to_approval == 86400.0


def test_bible_signals_are_part_of_metrics(tmp_path: Path) -> None:
    """Signals use the run's bible snapshot and source."""
    workspace = make_run(tmp_path)
    approve(
        workspace, revise(workspace, DRAFT.replace("Haruto-san", "Haruto"))
    )

    signals = measure(workspace).signals

    assert [(t.source_term, t.in_draft) for t in signals.terms] == [
        ("空", True)
    ]
    assert [(n.form, n.draft, n.approved) for n in signals.names] == [
        ("Haruto", 0, 1),
        ("Haruto-san", 1, 0),
    ]
    assert [(s.draft, s.approved) for s in signals.substitutions] == [
        ("Haruto-san", "Haruto")
    ]


@pytest.mark.parametrize("name", ["bible.json", "source.txt"])
def test_tampered_bible_or_source_is_an_integrity_error(
    tmp_path: Path, name: str
) -> None:
    """Bible snapshot and source bytes are verified before measuring."""
    workspace = make_run(tmp_path)
    approve(workspace)
    path = tmp_path / "runs" / RUN_ID / name
    if name == "bible.json":
        tampered = BIBLE.model_copy(update={"title": "Other"})
        path.write_text(tampered.model_dump_json(), encoding="utf-8")
    else:
        path.write_text("改ざん", encoding="utf-8")

    with pytest.raises(IntegrityError, match="integrity check failed"):
        measure(workspace)


def test_cli_renders_signal_changes(tmp_path: Path) -> None:
    """The text output lists changed names and substitutions."""
    workspace = make_run(tmp_path / "ws")
    approve(
        workspace, revise(workspace, DRAFT.replace("Haruto-san", "Haruto"))
    )

    result = CliRunner().invoke(
        app,
        ["metrics", "chapter", RUN_ID, "--workspace", str(tmp_path / "ws")],
    )

    assert "Terms in source: 1  draft adherent: 1  approved adherent: 1" in (
        result.output
    )
    assert "  Haruto-san: 1 -> 0" in result.output
    assert "  -san: 1 -> 0" in result.output
    assert "  substitution: Haruto-san -> Haruto (x1)" in result.output
