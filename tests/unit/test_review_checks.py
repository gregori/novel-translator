"""Tests for deterministic review checks and their use case."""

import json
from pathlib import Path

import pytest
from test_bible_candidates import (
    BIBLE,
    DRAFT,
    SOURCE,
    add_run,
    catalog_path,
    registry,
)
from typer.testing import CliRunner

from novel_translator.application.review_checks import (
    ReviewChecks,
    ReviewChecksInput,
)
from novel_translator.cli.app import app
from novel_translator.domain.errors import IntegrityError
from novel_translator.domain.review_checks import (
    Finding,
    RecurringSubstitution,
    asterisk_italics,
    japanese_remnants,
    missing_terms,
    recurring_substitutions,
    repeated_paragraphs,
    reversed_names,
    run_checks,
    short_draft,
)
from novel_translator.domain.translation import TranslationBible
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text

TERMS = TranslationBible.model_validate(
    {
        "title": "Novel",
        "characters": [{"name": "Kariya Tsutomu"}],
        "terminology": {"文化祭": "school festival (annual event)"},
    }
)
FESTIVAL = RecurringSubstitution("cultural fair", "school festival")


def test_missing_term_only_when_source_has_it() -> None:
    """Terms flag only when present in the source and absent in English."""
    findings = missing_terms(TERMS, "今日は文化祭", "The fair began.")

    assert [(f.rule, f.suggestion, f.start) for f in findings] == [
        ("term-missing", "school festival", None)
    ]
    assert missing_terms(TERMS, "今日は文化祭", "The School Festival.") == []
    assert missing_terms(TERMS, "今日", "The fair began.") == []


def test_short_draft_flags_likely_omission() -> None:
    """A draft under 1.5x the source length is a chapter finding."""
    assert short_draft("あ" * 10, "x" * 14)[0].rule == "short-draft"
    assert short_draft("あ" * 10, "x" * 15) == []


def test_reversed_name_is_anchored_with_canonical_suggestion() -> None:
    """Given-name-first order quotes the exact span and its line."""
    draft = "Intro.\n\nTsutomu Kariya sighed."

    (finding,) = reversed_names(TERMS, draft)

    assert finding.quote == "Tsutomu Kariya"
    assert draft[finding.start : finding.end] == "Tsutomu Kariya"
    assert (finding.suggestion, finding.line) == ("Kariya Tsutomu", 3)
    assert reversed_names(TERMS, "Kariya Tsutomu sighed.") == []


def test_japanese_remnants_are_quoted() -> None:
    """Kana and kanji runs left in English are flagged."""
    findings = japanese_remnants("He called her 先輩 and ラブ.「Hi」")

    assert [f.quote for f in findings] == ["先輩", "ラブ"]


@pytest.mark.parametrize(
    ("draft", "quotes"),
    [
        ("*Why isn't she here?!*", ["*Why isn't she here?!*"]),
        (
            'I—*sniff*" and *Damn it!* *Whose is?*',
            ["*sniff*", "*Damn it!*", "*Whose is?*"],
        ),
        (
            "*we're under one umbrella*, she said",
            ["*we're under one umbrella*"],
        ),
        ('*Even "anything"...*', ['*Even "anything"...*']),
        ("**Chapter 33: Dinner Together**", []),
        ("* list item\n* other", []),
        ("2 * 3 * 4 and a*b*c", []),
        ("_Already fine._", []),
    ],
)
def test_asterisk_italics_match_real_draft_patterns(
    draft: str, quotes: list[str]
) -> None:
    """Single-asterisk italics are flagged; bold, lists and math are not."""
    assert [f.quote for f in asterisk_italics(draft)] == quotes


def test_italic_suggestion_swaps_markers_only() -> None:
    """The suggestion keeps the inner text and uses underscores."""
    (finding,) = asterisk_italics("He thought, *Well, that's fine.*")

    assert finding.suggestion == "_Well, that's fine._"
    assert finding.rule == "italic-style"


def test_repeated_paragraph_is_flagged_once() -> None:
    """Only long, consecutive duplicates count as model loops."""
    long = "She looked at the phone again."
    findings = repeated_paragraphs(f"{long}\n\n{long}\n\nYes.\n\nYes.")

    assert [(f.rule, f.line, f.suggestion) for f in findings] == [
        ("repetition", 3, "")
    ]


def test_recurring_substitution_matches_whole_phrases() -> None:
    """Phrases match across punctuation but never inside longer words."""
    draft = "The cultural fair, the cultural-fair, cultural fairs."

    findings = recurring_substitutions(draft, [FESTIVAL])

    assert [f.quote for f in findings] == ["cultural fair", "cultural-fair"]
    assert findings[0].suggestion == "school festival"


def test_run_checks_lists_chapter_findings_first() -> None:
    """Unanchored findings precede anchored ones in position order."""
    findings = run_checks(
        TERMS, "文化祭" * 20, "Tsutomu Kariya. 先輩", [FESTIVAL]
    )

    assert [f.rule for f in findings] == [
        "short-draft",
        "term-missing",
        "name-order",
        "japanese-remnant",
    ]


def draft_run(workspace: Workspace, run_id: str, novel: str = "novel") -> None:
    """Persist an unapproved run of chapter 4 with the shared draft."""
    run_dir = workspace.storage.root / "runs" / run_id
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": run_id,
        "identity": {"novel": novel, "chapter": 4},
        "provider": "opencode-go",
        "model": "model-a",
        "prompt_version": "v2",
        "bible_hash": sha256_text(BIBLE.model_dump_json()),
        "source_hash": sha256_text(SOURCE),
        "timestamp": "2026-12-02T10:00:00+00:00",
    }
    (run_dir / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
    (run_dir / "source.txt").write_text(SOURCE, encoding="utf-8")
    (run_dir / "bible.json").write_text(
        BIBLE.model_dump_json(), encoding="utf-8"
    )
    workspace.runs.save_draft(run_id, DRAFT)


def check(workspace: Workspace, run_id: str) -> tuple[Finding, ...]:
    """Run the use case for one run."""
    return (
        ReviewChecks(registry(workspace.storage.root), workspace)
        .execute(ReviewChecksInput(run_id))
        .findings
    )


def test_recurrence_excludes_the_reviewed_chapter(tmp_path: Path) -> None:
    """Three other chapters make a substitution recurring; its own does not."""
    workspace = Workspace(tmp_path)
    for letter, chapter in (("a", 1), ("b", 2), ("c", 3)):
        add_run(workspace, letter * 32, chapter)
    draft_run(workspace, "d" * 32, novel="old-novel")

    assert check(workspace, "a" * 32) == ()
    (finding,) = check(workspace, "d" * 32)
    assert (finding.rule, finding.quote, finding.suggestion) == (
        "recurring-substitution",
        "cultural fair",
        "school festival",
    )


def test_tampered_draft_is_an_integrity_error(tmp_path: Path) -> None:
    """Checks never run on unverified text."""
    workspace = Workspace(tmp_path)
    draft_run(workspace, "d" * 32)
    (tmp_path / "runs" / ("d" * 32) / "draft.md").write_text(
        "tampered", encoding="utf-8"
    )

    with pytest.raises(IntegrityError):
        check(workspace, "d" * 32)


def test_cli_prints_findings(tmp_path: Path) -> None:
    """The CLI reports each finding on one readable line."""
    workspace = Workspace(tmp_path / "ws")
    for letter, chapter in (("a", 1), ("b", 2), ("c", 3)):
        add_run(workspace, letter * 32, chapter)
    draft_run(workspace, "d" * 32)

    result = CliRunner().invoke(
        app,
        [
            "review",
            "checks",
            "d" * 32,
            "--config",
            str(catalog_path(tmp_path / "ws")),
            "--workspace",
            str(tmp_path / "ws"),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "novel chapter 4 · checks v2 · 1 findings" in result.output
    assert (
        '[recurring-substitution] line 1: "cultural fair" -> school festival'
        in result.output
    )
