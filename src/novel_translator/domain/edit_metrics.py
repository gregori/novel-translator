"""Deterministic edit metrics between a draft and its approved text."""

from dataclasses import dataclass
from difflib import SequenceMatcher

METRICS_VERSION = 1


@dataclass(frozen=True, slots=True)
class EditCounts:
    """Line and word edits needed to turn a draft into approved text."""

    lines_added: int
    lines_removed: int
    lines_changed: int
    words_changed: int
    draft_words: int

    @property
    def edit_rate(self) -> float:
        """Return changed words relative to draft words."""
        if self.draft_words == 0:
            return 0.0
        return self.words_changed / self.draft_words


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _line_counts(
    draft: list[str], approved: list[str]
) -> tuple[int, int, int]:
    added = removed = changed = 0
    matcher = SequenceMatcher(None, draft, approved, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        old, new = i2 - i1, j2 - j1
        if tag == "replace":
            paired = min(old, new)
            changed += paired
            removed += old - paired
            added += new - paired
        elif tag == "delete":
            removed += old
        elif tag == "insert":
            added += new
    return added, removed, changed


def _words_changed(draft: list[str], approved: list[str]) -> int:
    matcher = SequenceMatcher(None, draft, approved, autojunk=False)
    return sum(
        max(i2 - i1, j2 - j1)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    )


def compute_edit_counts(draft: str, approved: str) -> EditCounts:
    """Count line and word edits from a draft to its approved text.

    Args:
        draft: Generated draft text.
        approved: Approved artifact text.

    Returns:
        Edit counts after normalizing line endings to ``\\n``.
    """
    draft_text, approved_text = _normalize(draft), _normalize(approved)
    added, removed, changed = _line_counts(
        draft_text.split("\n"), approved_text.split("\n")
    )
    draft_words = draft_text.split()
    return EditCounts(
        lines_added=added,
        lines_removed=removed,
        lines_changed=changed,
        words_changed=_words_changed(draft_words, approved_text.split()),
        draft_words=len(draft_words),
    )
