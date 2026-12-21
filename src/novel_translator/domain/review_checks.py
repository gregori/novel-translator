"""Deterministic review checks that flag likely problems in a draft."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from novel_translator.domain.bible_signals import expected_form
from novel_translator.domain.translation import TranslationBible

CHECKS_VERSION = 2
MIN_REPEATED_CHARS = 20
MIN_LENGTH_RATIO = 1.5
"""English drafts run about 2.3-2.6x the Japanese source length."""
_JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+")
_ASTERISK_ITALIC = re.compile(
    r"(?<![*\w])\*(?![\s*])([^*\n]+?)(?<!\s)\*(?![*\w])"
)
_PARAGRAPH = re.compile(r"[^\n]+(?:\n(?!\n)[^\n]+)*")


@dataclass(frozen=True, slots=True)
class Finding:
    """One likely problem; anchored findings quote an exact draft span."""

    rule: str
    message: str
    start: int | None = None
    end: int | None = None
    quote: str | None = None
    suggestion: str | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True)
class RecurringSubstitution:
    """A replacement the reviewer applied across several chapters."""

    draft: str
    approved: str


def finding_target(finding: Finding) -> str:
    """Return what a dismissal of this finding refers to."""
    return finding.quote if finding.quote is not None else finding.message


def _anchored(
    rule: str, match: re.Match[str], message: str, suggestion: str | None
) -> Finding:
    return Finding(
        rule,
        message,
        match.start(),
        match.end(),
        match.group(),
        suggestion,
        match.string.count("\n", 0, match.start()) + 1,
    )


def _phrase(text: str) -> re.Pattern[str]:
    words = (re.escape(word) for word in text.split())
    return re.compile(r"(?<!\w)" + r"\W+".join(words) + r"(?!\w)")


def missing_terms(
    bible: TranslationBible, source: str, draft: str
) -> list[Finding]:
    """Flag bible terms in the source whose expected form is absent."""
    folded = draft.casefold()
    findings: list[Finding] = []
    for term, value in bible.terminology.items():
        expected = expected_form(value)
        if expected and term in source and expected.casefold() not in folded:
            findings.append(
                Finding(
                    "term-missing",
                    f"Source has {term}; expected '{expected}' is absent.",
                    suggestion=expected,
                )
            )
    return findings


def short_draft(source: str, draft: str) -> list[Finding]:
    """Flag a draft far shorter than its source, a likely omission."""
    if not source.strip() or len(draft) >= MIN_LENGTH_RATIO * len(source):
        return []
    ratio = len(draft) / len(source)
    return [
        Finding(
            "short-draft",
            f"Draft is {ratio:.1f}x the source length; "
            f"expected at least {MIN_LENGTH_RATIO}x. Check for omissions.",
        )
    ]


def reversed_names(bible: TranslationBible, draft: str) -> list[Finding]:
    """Flag two-word canonical names written in the reversed order."""
    findings: list[Finding] = []
    for character in bible.characters:
        parts = character.name.split()
        if len(parts) != 2:
            continue
        pattern = _phrase(f"{parts[1]} {parts[0]}")
        findings += [
            _anchored(
                "name-order",
                match,
                f"Name order differs from '{character.name}'.",
                character.name,
            )
            for match in pattern.finditer(draft)
        ]
    return findings


def japanese_remnants(draft: str) -> list[Finding]:
    """Flag kana or kanji left in the English draft."""
    return [
        _anchored("japanese-remnant", match, "Untranslated Japanese.", None)
        for match in _JAPANESE.finditer(draft)
    ]


def asterisk_italics(draft: str) -> list[Finding]:
    """Flag single-asterisk italics; the site uses underscores."""
    return [
        _anchored(
            "italic-style",
            match,
            "Italics use underscores on the site.",
            f"_{match.group(1)}_",
        )
        for match in _ASTERISK_ITALIC.finditer(draft)
    ]


def repeated_paragraphs(draft: str) -> list[Finding]:
    """Flag a paragraph that literally repeats the one before it."""
    findings: list[Finding] = []
    previous = ""
    for match in _PARAGRAPH.finditer(draft):
        text = match.group().strip()
        if text == previous and len(text) >= MIN_REPEATED_CHARS:
            findings.append(
                _anchored(
                    "repetition", match, "Paragraph repeats the previous.", ""
                )
            )
        previous = text
    return findings


def recurring_substitutions(
    draft: str, substitutions: Sequence[RecurringSubstitution]
) -> list[Finding]:
    """Flag phrases the reviewer has repeatedly replaced elsewhere."""
    findings: list[Finding] = []
    seen: set[str] = set()
    for item in substitutions:
        if item.draft in seen:
            continue
        seen.add(item.draft)
        findings += [
            _anchored(
                "recurring-substitution",
                match,
                f"Often replaced by '{item.approved}' in review.",
                item.approved,
            )
            for match in _phrase(item.draft).finditer(draft)
        ]
    return findings


def run_checks(
    bible: TranslationBible,
    source: str,
    draft: str,
    substitutions: Sequence[RecurringSubstitution] = (),
) -> tuple[Finding, ...]:
    """Run every deterministic check over one draft.

    Args:
        bible: Bible snapshot recorded by the run.
        source: Japanese source text.
        draft: English text under review.
        substitutions: Recurring reviewer replacements, most frequent first.

    Returns:
        Chapter-level findings first, then anchored findings by position.
    """
    findings = [
        *missing_terms(bible, source, draft),
        *short_draft(source, draft),
        *reversed_names(bible, draft),
        *japanese_remnants(draft),
        *asterisk_italics(draft),
        *repeated_paragraphs(draft),
        *recurring_substitutions(draft, substitutions),
    ]
    return tuple(
        sorted(
            findings,
            key=lambda f: (f.start is not None, f.start or 0, f.rule),
        )
    )
