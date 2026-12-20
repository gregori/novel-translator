"""Kakuyomu work table-of-contents adapter."""

import json
import re
from typing import Any, cast

import httpx

from novel_translator.domain.errors import ValidationError
from novel_translator.domain.kakuyomu import KakuyomuEpisode

_NEXT_DATA = re.compile(
    r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL
)
_WORK_ID = re.compile(r"[0-9]{1,32}")


def _invalid() -> ValidationError:
    return ValidationError(
        "Kakuyomu table of contents could not be read; "
        "the page layout may have changed."
    )


def parse_table_of_contents(
    html: str, work_id: str
) -> tuple[KakuyomuEpisode, ...]:
    """Extract episodes, in reading order, from a Kakuyomu work page.

    Args:
        html: Work page HTML containing the ``__NEXT_DATA__`` script.
        work_id: Numeric work identifier whose table of contents is read.

    Returns:
        Every listed episode in table-of-contents order.
    """
    match = _NEXT_DATA.search(html)
    if match is None:
        raise _invalid()
    try:
        data = cast(dict[str, Any], json.loads(match.group(1)))
        state = cast(dict[str, Any], data["props"]["pageProps"])
        state = cast(dict[str, Any], state["__APOLLO_STATE__"])
        chapters = state[f"Work:{work_id}"]["tableOfContentsV2"]
        episodes: list[KakuyomuEpisode] = []
        for chapter in chapters:
            for union in state[chapter["__ref"]]["episodeUnions"]:
                entry = state[union["__ref"]]
                episodes.append(
                    KakuyomuEpisode(
                        str(entry["id"]),
                        str(entry["title"]),
                        str(entry["publishedAt"]),
                    )
                )
    except (ValueError, KeyError, TypeError) as error:
        raise _invalid() from error
    return tuple(episodes)


class KakuyomuTableOfContents:
    """Download and parse one Kakuyomu work's table of contents."""

    def fetch(self, work_id: str) -> tuple[KakuyomuEpisode, ...]:
        """Return the episodes listed for a numeric work identifier."""
        if _WORK_ID.fullmatch(work_id) is None:
            raise ValidationError("Kakuyomu work identifier must be numeric.")
        try:
            response = httpx.get(
                f"https://kakuyomu.jp/works/{work_id}",
                timeout=60.0,
                follow_redirects=True,
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise ValidationError(
                "Could not download the Kakuyomu table of contents: "
                f"{type(error).__name__}."
            ) from error
        return parse_table_of_contents(response.text, work_id)
