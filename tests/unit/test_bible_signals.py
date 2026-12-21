"""Unit tests for translation-bible signals."""

from novel_translator.domain.bible_signals import (
    FormCount,
    Substitution,
    TermSignal,
    compute_bible_signals,
    expected_form,
    word_substitutions,
)
from novel_translator.domain.translation import (
    BibleCharacter,
    TranslationBible,
)

BIBLE = TranslationBible(
    title="Novel",
    characters=[
        BibleCharacter(
            name="Kariya Tsutomu", aliases=["Tsutomu", "Kariya-kun"]
        )
    ],
    terminology={
        "裏アカ": "secret account",
        "ガリ勉": "studious boy (but keep Gariben as the alias)",
        "文化祭": "school festival",
    },
)


def test_expected_form_drops_trailing_explanation() -> None:
    """Explanations in parentheses are not part of the expected form."""
    assert expected_form("studious boy (but keep Gariben)") == "studious boy"
    assert expected_form("Golden Week") == "Golden Week"


def test_terms_only_when_source_contains_them() -> None:
    """Adherence is reported only for terms present in the source."""
    signals = compute_bible_signals(
        BIBLE,
        source="裏アカとガリ勉",
        draft="His hidden account. The Studious Boy.",
        approved="His secret account. The studious boy.",
    )

    assert signals.terms == (
        TermSignal("裏アカ", "secret account", False, True),
        TermSignal("ガリ勉", "studious boy", True, True),
    )


def test_name_counts_distinguish_aliases_with_honorifics() -> None:
    """A bare alias does not match inside an honorific form."""
    signals = compute_bible_signals(
        BIBLE,
        source="",
        draft="Tsutomu-kun waved. Tsutomu sat.",
        approved="Kariya-kun waved. Tsutomu sat.",
    )

    assert signals.names == (
        FormCount("Tsutomu", 1, 1),
        FormCount("Kariya-kun", 0, 1),
    )


def test_honorific_counts() -> None:
    """Honorific suffixes are counted case-insensitively in both texts."""
    signals = compute_bible_signals(
        BIBLE,
        source="",
        draft="Matsurika-San and Tsutomu-kun met Sato-sensei.",
        approved="Matsurika-san and Tsutomu met Sato-sensei.",
    )

    assert signals.honorifics == (
        FormCount("-san", 1, 1),
        FormCount("-kun", 1, 0),
        FormCount("-sensei", 1, 1),
    )


def test_substitutions_ignore_punctuation_case_and_long_rewrites() -> None:
    """Only short, substantive replacements are reported."""
    draft = (
        "The cultural fair began. The cultural fair ended. "
        "Hello! one two three four five end."
    )
    approved = (
        "The school festival began. The school festival ended. "
        "hello. six seven eight nine ten end."
    )

    assert word_substitutions(draft, approved) == (
        Substitution("cultural fair", "school festival", 2),
    )


def test_formatting_and_deletions_are_not_substitutions() -> None:
    """Markdown italics, punctuation and deleted words are not reported."""
    draft = "Why? He was really hungry\u2014(the rest). Haruto-san left."
    approved = "_Why?_ He was really...(the rest). Haruto left."

    assert word_substitutions(draft, approved) == (
        Substitution("Haruto-san", "Haruto", 1),
    )
