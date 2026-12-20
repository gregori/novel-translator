"""Unit tests for deterministic draft-to-approved edit metrics."""

from novel_translator.domain.edit_metrics import (
    EditCounts,
    compute_edit_counts,
)


def test_identical_text_has_no_edits() -> None:
    """An unchanged draft yields zero edits."""
    counts = compute_edit_counts("One two.\nThree.", "One two.\nThree.")

    assert counts == EditCounts(0, 0, 0, 0, 3)
    assert counts.edit_rate == 0.0


def test_crlf_only_difference_is_not_an_edit() -> None:
    """Line endings submitted by browsers do not count as edits."""
    counts = compute_edit_counts("A b.\nC d.", "A b.\r\nC d.")

    assert counts.lines_changed == 0
    assert counts.words_changed == 0


def test_counts_changed_added_and_removed_lines() -> None:
    """Replaced, inserted and deleted lines are counted separately."""
    draft = "Title\nKeep.\nOld line.\nDrop me."
    approved = "Title\nKeep.\nNew line.\nExtra one."

    counts = compute_edit_counts(draft, approved)

    assert (
        counts.lines_changed,
        counts.lines_added,
        counts.lines_removed,
    ) == (
        2,
        0,
        0,
    )
    inserted = compute_edit_counts("A\nB", "A\nX\nB")
    assert (inserted.lines_added, inserted.lines_removed) == (1, 0)
    deleted = compute_edit_counts("A\nX\nB", "A\nB")
    assert (deleted.lines_added, deleted.lines_removed) == (0, 1)


def test_word_edit_rate() -> None:
    """Edit rate is changed words over draft words."""
    counts = compute_edit_counts(
        "Haruto-san looked at the sky.", "Haruto looked at the sky."
    )

    assert counts.words_changed == 1
    assert counts.draft_words == 5
    assert counts.edit_rate == 0.2


def test_empty_draft_has_zero_rate() -> None:
    """An empty draft does not divide by zero."""
    counts = compute_edit_counts("", "Something new")

    assert counts.draft_words == 0
    assert counts.words_changed == 2
    assert counts.edit_rate == 0.0
