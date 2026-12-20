"""Kakuyomu table-of-contents entries and chapter numbering rules."""

import re
import unicodedata
from dataclasses import dataclass

_NUMBERED_TITLE = re.compile(r"^\s*第0*([1-9][0-9]*)話")


@dataclass(frozen=True, slots=True)
class KakuyomuEpisode:
    """One episode listed in a Kakuyomu work's table of contents."""

    episode_id: str
    title: str
    published_at: str


def chapter_number(title: str) -> int | None:
    """Return N from a ``第N話`` title, or None for unnumbered episodes.

    Args:
        title: Episode title as listed by Kakuyomu.

    Returns:
        The chapter number after NFKC normalization of full-width digits.
    """
    match = _NUMBERED_TITLE.match(unicodedata.normalize("NFKC", title))
    return int(match.group(1)) if match else None
