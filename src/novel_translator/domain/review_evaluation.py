"""Compare review findings with the edits a human reviewer actually made."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from novel_translator.domain.review_checks import MIN_LENGTH_RATIO, Finding

_TOKEN = re.compile(r"\S+")


@dataclass(frozen=True, slots=True)
class Edit:
    """A draft character range the reviewer changed; empty for insertions.

    `after` is the approved text that replaced the range, tokens joined by
    single spaces; empty for deletions.
    """

    start: int
    end: int
    after: str = ""


def edited_spans(draft: str, approved: str) -> tuple[Edit, ...]:
    """Return draft ranges changed between draft and approved text.

    Args:
        draft: Generated draft.
        approved: Approved artifact.

    Returns:
        Whitespace-token diff regions mapped back to draft offsets.
    """
    old = list(_TOKEN.finditer(draft))
    new = [m.group() for m in _TOKEN.finditer(approved)]
    matcher = SequenceMatcher(
        None, [m.group() for m in old], new, autojunk=False
    )
    edits: list[Edit] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        start = old[i1].start() if i1 < len(old) else len(draft)
        end = old[i2 - 1].end() if i2 > i1 else start
        edits.append(Edit(start, end, " ".join(new[j1:j2])))
    return tuple(edits)


def overlaps(finding: Finding, edit: Edit) -> bool:
    """Return whether an anchored finding touches an edited range."""
    if finding.start is None or finding.end is None:
        return False
    if edit.start == edit.end:
        return finding.start <= edit.start <= finding.end
    return edit.start < finding.end and finding.start < edit.end


def confirmed(
    finding: Finding, source: str, approved: str, edits: tuple[Edit, ...]
) -> bool:
    """Return whether the human review agrees with one finding.

    Anchored findings are confirmed when the reviewer edited their span.
    A missing term is confirmed when the approved text has its expected
    form; a short draft when the approved text is no longer short.
    """
    if finding.start is not None:
        return any(overlaps(finding, edit) for edit in edits)
    if finding.rule == "term-missing" and finding.suggestion:
        return finding.suggestion.casefold() in approved.casefold()
    if finding.rule == "short-draft":
        return len(approved) >= MIN_LENGTH_RATIO * len(source)
    return False
