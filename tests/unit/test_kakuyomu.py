"""Tests for Kakuyomu table-of-contents parsing and numbering."""

import json

import pytest

from novel_translator.domain.errors import ValidationError
from novel_translator.domain.kakuyomu import KakuyomuEpisode, chapter_number
from novel_translator.infrastructure.kakuyomu import parse_table_of_contents

WORK_ID = "123"


def work_page(chapters: list[list[tuple[str, str]]]) -> str:
    """Render a minimal work page with a Next.js Apollo state."""
    state: dict[str, object] = {}
    toc = []
    for index, episodes in enumerate(chapters):
        key = f"TableOfContentsChapter:{index}"
        state[key] = {
            "episodeUnions": [
                {"__ref": f"Episode:{episode_id}"}
                for episode_id, _ in episodes
            ]
        }
        toc.append({"__ref": key})
        for episode_id, title in episodes:
            state[f"Episode:{episode_id}"] = {
                "id": episode_id,
                "title": title,
                "publishedAt": "2021-05-15T21:12:30.000Z",
            }
    state[f"Work:{WORK_ID}"] = {"tableOfContentsV2": toc}
    data = {"props": {"pageProps": {"__APOLLO_STATE__": state}}}
    return (
        '<html><script id="__NEXT_DATA__" type="application/json">'
        f"{json.dumps(data, ensure_ascii=False)}</script></html>"
    )


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("第1話　ＲＩＫＡ＠裏垢　その１", 1),
        ("第３４話　全角数字", 34),
        ("第089話　ゼロ埋め", 89),
        ("第?？話　一周年記念ＳＳ！", None),
        ("第？？？話　記念ＳＳ", None),
        ("第0話　プロローグ", None),
        ("プロローグ", None),
    ],
)
def test_chapter_number_from_title(title: str, expected: int | None) -> None:
    """Only positive 第N話 numbers become chapter numbers."""
    assert chapter_number(title) == expected


def test_parse_keeps_reading_order_across_toc_chapters() -> None:
    """Episodes follow the table-of-contents order."""
    html = work_page(
        [[("11", "第1話　A"), ("12", "第2話　B")], [("13", "第?？話　SS")]]
    )

    episodes = parse_table_of_contents(html, WORK_ID)

    assert episodes == (
        KakuyomuEpisode("11", "第1話　A", "2021-05-15T21:12:30.000Z"),
        KakuyomuEpisode("12", "第2話　B", "2021-05-15T21:12:30.000Z"),
        KakuyomuEpisode("13", "第?？話　SS", "2021-05-15T21:12:30.000Z"),
    )


@pytest.mark.parametrize(
    "html",
    [
        "<html>no data</html>",
        '<script id="__NEXT_DATA__">{broken</script>',
        work_page([[("11", "第1話")]]).replace(f"Work:{WORK_ID}", "Work:9"),
    ],
)
def test_unexpected_layout_is_a_validation_error(html: str) -> None:
    """Layout changes produce an orienting error, never partial data."""
    with pytest.raises(ValidationError, match="layout may have changed"):
        parse_table_of_contents(html, WORK_ID)
