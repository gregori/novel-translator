"""Deterministic translation-bible signals between draft and approved text."""

import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

from novel_translator.domain.translation import TranslationBible

HONORIFICS = ("san", "kun", "sama", "chan", "senpai", "sensei")
_HONORIFIC = re.compile(r"(?<=\w)-(" + "|".join(HONORIFICS) + r")\b", re.I)
_WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")
MAX_SUBSTITUTION_WORDS = 3


@dataclass(frozen=True, slots=True)
class TermSignal:
    """Whether a bible term found in the source kept its expected form."""

    source_term: str
    expected: str
    in_draft: bool
    in_approved: bool


@dataclass(frozen=True, slots=True)
class FormCount:
    """Occurrences of one name, alias, or honorific in both texts."""

    form: str
    draft: int
    approved: int


@dataclass(frozen=True, slots=True)
class Substitution:
    """A short phrase the reviewer replaced, with its frequency."""

    draft: str
    approved: str
    count: int


@dataclass(frozen=True, slots=True)
class BibleSignals:
    """Bible-aware signals for one chapter."""

    terms: tuple[TermSignal, ...]
    names: tuple[FormCount, ...]
    honorifics: tuple[FormCount, ...]
    substitutions: tuple[Substitution, ...]


def expected_form(value: str) -> str:
    """Return a terminology value without its trailing explanation."""
    return value.split(" (", 1)[0].strip()


def _term_signals(
    bible: TranslationBible, source: str, draft: str, approved: str
) -> tuple[TermSignal, ...]:
    draft_folded, approved_folded = draft.casefold(), approved.casefold()
    signals: list[TermSignal] = []
    for term, value in bible.terminology.items():
        expected = expected_form(value)
        if term not in source or not expected:
            continue
        folded = expected.casefold()
        signals.append(
            TermSignal(
                term,
                expected,
                folded in draft_folded,
                folded in approved_folded,
            )
        )
    return tuple(signals)


def _count_form(form: str, text: str) -> int:
    return len(re.findall(r"(?<!\w)" + re.escape(form) + r"(?![\w-])", text))


def _name_counts(
    bible: TranslationBible, draft: str, approved: str
) -> tuple[FormCount, ...]:
    forms = [
        form
        for character in bible.characters
        for form in (character.name, *character.aliases)
    ]
    counts = (
        FormCount(form, _count_form(form, draft), _count_form(form, approved))
        for form in forms
    )
    return tuple(count for count in counts if count.draft or count.approved)


def _honorific_counts(draft: str, approved: str) -> tuple[FormCount, ...]:
    draft_counts = Counter(m.lower() for m in _HONORIFIC.findall(draft))
    approved_counts = Counter(m.lower() for m in _HONORIFIC.findall(approved))
    return tuple(
        FormCount(f"-{suffix}", draft_counts[suffix], approved_counts[suffix])
        for suffix in HONORIFICS
        if draft_counts[suffix] or approved_counts[suffix]
    )


def word_substitutions(draft: str, approved: str) -> tuple[Substitution, ...]:
    """Return short phrases replaced by the reviewer, most frequent first.

    Args:
        draft: Generated draft text.
        approved: Approved artifact text.

    Returns:
        Replacements of up to ``MAX_SUBSTITUTION_WORDS`` words per side.
        Punctuation is not tokenized, and case-only changes are ignored.
    """
    old, new = _WORD.findall(draft), _WORD.findall(approved)
    pairs: Counter[tuple[str, str]] = Counter()
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace" or max(i2 - i1, j2 - j1) > MAX_SUBSTITUTION_WORDS:
            continue
        before, after = " ".join(old[i1:i2]), " ".join(new[j1:j2])
        if before.casefold() != after.casefold():
            pairs[(before, after)] += 1
    return tuple(
        Substitution(before, after, count)
        for (before, after), count in sorted(
            pairs.items(), key=lambda item: (-item[1], item[0])
        )
    )


def compute_bible_signals(
    bible: TranslationBible, source: str, draft: str, approved: str
) -> BibleSignals:
    """Compute terminology, name, honorific and substitution signals.

    Args:
        bible: Bible snapshot recorded by the run.
        source: Japanese source text.
        draft: Generated draft text.
        approved: Approved artifact text.

    Returns:
        Signals derived only from the given texts.
    """
    return BibleSignals(
        terms=_term_signals(bible, source, draft, approved),
        names=_name_counts(bible, draft, approved),
        honorifics=_honorific_counts(draft, approved),
        substitutions=word_substitutions(draft, approved),
    )
