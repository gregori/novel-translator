"""Tests for evaluating review checks against human edits."""

from pathlib import Path

from test_bible_candidates import add_run, catalog_path, registry
from typer.testing import CliRunner

from novel_translator.application.review_evaluation import (
    EvaluateReviewChecks,
    ReviewEvaluationInput,
    RulePrecision,
)
from novel_translator.cli.app import app
from novel_translator.domain.review_checks import Finding
from novel_translator.domain.review_evaluation import (
    Edit,
    confirmed,
    edited_spans,
    overlaps,
)
from novel_translator.infrastructure.workspace import Workspace


def test_edited_spans_map_replacements_deletions_and_insertions() -> None:
    """Diff regions point back into the draft."""
    draft = "One two three four."
    edits = edited_spans(draft, "One TWO three four. Five.")

    assert [draft[e.start : e.end] for e in edits] == ["two", ""]
    assert edits[1] == Edit(len(draft), len(draft))
    (insertion,) = edited_spans("One three.", "One two three.")
    assert insertion == Edit(4, 4)
    assert edited_spans(draft, draft) == ()


def test_overlap_rules_for_ranges_and_insertions() -> None:
    """Touching an insertion point counts; disjoint ranges do not."""
    finding = Finding("rule", "m", 4, 7, "two")

    assert overlaps(finding, Edit(6, 10))
    assert not overlaps(finding, Edit(7, 10))
    assert overlaps(finding, Edit(7, 7))
    assert not overlaps(Finding("rule", "m"), Edit(0, 100))


def test_chapter_findings_are_confirmed_by_the_approved_text() -> None:
    """Missing terms and short drafts check the approved outcome."""
    term = Finding("term-missing", "m", suggestion="school festival")
    short = Finding("short-draft", "m")

    assert confirmed(term, "", "The School Festival.", ())
    assert not confirmed(term, "", "The fair.", ())
    assert confirmed(short, "あ" * 2, "x" * 3, ())
    assert not confirmed(short, "あ" * 2, "x" * 2, ())


def evaluate(workspace: Workspace):  # noqa: ANN201
    """Evaluate the test novel."""
    return EvaluateReviewChecks(
        registry(workspace.storage.root), workspace
    ).execute(ReviewEvaluationInput("novel"))


def test_recurring_substitution_precision_is_leave_one_out(
    tmp_path: Path,
) -> None:
    """Each chapter is judged only by the other chapters' history."""
    workspace = Workspace(tmp_path)
    for index, letter in enumerate("abc", start=1):
        add_run(workspace, letter * 32, index)

    assert evaluate(workspace).rules == ()

    add_run(workspace, "d" * 32, 4, novel="old-novel")
    result = evaluate(workspace)

    assert result.runs == 4
    assert result.rules == (RulePrecision("recurring-substitution", 4, 4, 4),)
    assert result.rules[0].precision == 1.0
    assert (result.edits, result.covered_edits, result.coverage) == (4, 4, 1)


def test_damaged_runs_degrade_and_cli_reports(tmp_path: Path) -> None:
    """A tampered draft becomes an issue; the CLI prints precision."""
    workspace = Workspace(tmp_path / "ws")
    for index, letter in enumerate("abcde", start=1):
        add_run(workspace, letter * 32, index)
    (tmp_path / "ws" / "runs" / ("a" * 32) / "draft.md").write_text(
        "tampered", encoding="utf-8"
    )

    result = CliRunner().invoke(
        app,
        [
            "review",
            "evaluate",
            "novel",
            "--config",
            str(catalog_path(tmp_path / "ws")),
            "--workspace",
            str(tmp_path / "ws"),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "4 approved runs" in result.output
    assert (
        "recurring-substitution: 4/4 confirmed (precision 100%)"
        in result.output
    )
    assert f"Issue: run {'a' * 8}" in result.output
