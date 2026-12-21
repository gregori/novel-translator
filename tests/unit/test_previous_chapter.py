"""Tests for previous-chapter continuity context resolution."""

from pathlib import Path

import pytest
from test_web import create_run

from novel_translator.application.approve import (
    ApproveArtifact,
    ArtifactApprovalInput,
)
from novel_translator.application.previous_chapter import (
    ContextAbsence,
    PreviousChapterInput,
    ResolvePreviousChapter,
)
from novel_translator.domain.models import ArtifactKind
from novel_translator.domain.translation import continuity_tail
from novel_translator.infrastructure.workspace import Workspace

IDENTITIES = frozenset({"novel", "old-novel"})


def resolve(root: Path, chapter: int):  # noqa: ANN201
    """Resolve the context for one chapter of the test novel."""
    return ResolvePreviousChapter(Workspace(root)).execute(
        PreviousChapterInput(IDENTITIES, chapter)
    )


def run(root: Path, letter: str, chapter: int, **kwargs: str) -> str:
    """Create one run and return its identifier."""
    run_id = letter * 32
    create_run(root, run_id, chapter=chapter, **kwargs)
    return run_id


@pytest.mark.parametrize("chapter", [1, 5])
def test_missing_previous_chapter_is_absent(
    tmp_path: Path, chapter: int
) -> None:
    """Chapter 1 and gaps translate without context."""
    run(tmp_path, "a", 3)

    context = resolve(tmp_path, chapter)

    assert context.text == ""
    assert context.absence is ContextAbsence.NONE


def test_latest_completed_draft_is_used(tmp_path: Path) -> None:
    """Without approvals, the newest completed draft wins; failures never."""
    run(tmp_path, "a", 2, draft="Older.", timestamp="2026-01-01T00:00:00")
    newest = run(
        tmp_path, "b", 2, draft="Newer.", timestamp="2026-02-01T00:00:00"
    )
    run(tmp_path, "c", 2, status="failed", timestamp="2026-03-01T00:00:00")

    context = resolve(tmp_path, 3)

    assert (context.text, context.run_id) == ("Newer.", newest)
    assert context.artifact is not None
    assert context.artifact.kind is ArtifactKind.GENERATED_DRAFT
    assert context.absence is None


def test_approved_run_beats_newer_draft(tmp_path: Path) -> None:
    """An approved artifact is preferred over any unapproved draft."""
    approved = run(
        tmp_path, "a", 2, draft="Approved.", timestamp="2026-01-01T00:00:00"
    )
    run(tmp_path, "b", 2, draft="Newer.", timestamp="2026-02-01T00:00:00")
    ApproveArtifact(Workspace(tmp_path)).execute(
        ArtifactApprovalInput(approved)
    )

    context = resolve(tmp_path, 3)

    assert (context.text, context.run_id) == ("Approved.", approved)


def test_alias_runs_count_and_other_novels_do_not(tmp_path: Path) -> None:
    """Runs recorded under an alias belong to the novel."""
    alias = run(tmp_path, "a", 2, novel="old-novel", draft="Alias.")
    run(
        tmp_path,
        "b",
        2,
        novel="other",
        draft="Other.",
        timestamp="2026-12-01T00:00:00",
    )

    assert resolve(tmp_path, 3).run_id == alias


def test_tampered_draft_is_reported_not_used(tmp_path: Path) -> None:
    """A hash mismatch drops the context and names the run."""
    run_id = run(tmp_path, "a", 2)
    (tmp_path / "runs" / run_id / "draft.md").write_text(
        "tampered", encoding="utf-8"
    )

    context = resolve(tmp_path, 3)

    assert context.text == ""
    assert (context.absence, context.run_id) == (
        ContextAbsence.INTEGRITY,
        run_id,
    )


@pytest.mark.parametrize(
    ("text", "limit", "expected"),
    [
        ("Short.", 100, "Short."),
        (
            "First para.\n\nSecond para.\n\nThird.",
            20,
            "Second para.\n\nThird.",
        ),
        ("First para.\n\nSecond para.\n\nThird.", 18, "Third."),
        ("abcdefghij", 4, "ghij"),
    ],
)
def test_continuity_tail(text: str, limit: int, expected: str) -> None:
    """The tail fits the limit and starts at a paragraph when possible."""
    assert continuity_tail(text, limit) == expected
