"""Tests for Kakuyomu episode listing and batch enqueueing."""

import threading
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_web import create_run
from typer.testing import CliRunner

from novel_translator.application.catalog import ListChapters
from novel_translator.application.episode_batch import (
    EnqueueBatchInput,
    EnqueueEpisodeBatch,
    ListEpisodesInput,
    ListKakuyomuEpisodes,
)
from novel_translator.application.jobs import EnqueueTranslation
from novel_translator.cli.app import app
from novel_translator.domain.errors import ValidationError
from novel_translator.domain.jobs import JobSourceKind
from novel_translator.domain.kakuyomu import KakuyomuEpisode
from novel_translator.infrastructure.catalog import NovelRegistry, load_catalog
from novel_translator.infrastructure.database import Database
from novel_translator.infrastructure.jobs import (
    SqlAlchemyTranslationJobRepository,
)
from novel_translator.infrastructure.kakuyomu import KakuyomuTableOfContents
from novel_translator.infrastructure.working_copies import (
    SqlAlchemyWorkingCopyRepository,
)
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.web.app import create_app

WORK_ID = "16816452220316242482"
CATALOG_YAML = f"""novels:
  novel:
    title: Test Novel
    bible: bible.yaml
    source_directory: sources
    kakuyomu_episode_root: https://kakuyomu.jp/works/{WORK_ID}/episodes
    export:
      repository: gregori/novels-site
      directory: src/content/novels/novel
      filename_template: "{{chapter:03}}.md"
    translation:
      provider: opencode-go
      model: catalog-model
      default_volume: 2
"""
EPISODES = (
    KakuyomuEpisode("101", "第1話　始まり", "2021-05-15T00:00:00Z"),
    KakuyomuEpisode("102", "第2話　続き", "2021-05-16T00:00:00Z"),
    KakuyomuEpisode("199", "第?？話　記念ＳＳ", "2021-05-17T00:00:00Z"),
    KakuyomuEpisode("103", "第３話　全角", "2021-05-18T00:00:00Z"),
    KakuyomuEpisode("104", "第4話　失敗", "2021-05-19T00:00:00Z"),
)


class FakeTableOfContents:
    """Return fixed episodes and record requested work IDs."""

    def __init__(
        self, episodes: tuple[KakuyomuEpisode, ...] = EPISODES
    ) -> None:
        self.episodes = episodes
        self.requested: list[str] = []

    def fetch(self, work_id: str) -> tuple[KakuyomuEpisode, ...]:
        """Return the configured episodes."""
        self.requested.append(work_id)
        return self.episodes


def write_catalog(tmp_path: Path) -> Path:
    """Write a catalog whose novel has a Kakuyomu episode root."""
    (tmp_path / "sources").mkdir(exist_ok=True)
    (tmp_path / "bible.yaml").write_text("title: Novel\n", encoding="utf-8")
    config = tmp_path / "novels.yaml"
    config.write_text(CATALOG_YAML, encoding="utf-8")
    return config


class Fixture:
    """Registry, workspace, job store and composed use cases."""

    def __init__(self, tmp_path: Path, toc: FakeTableOfContents) -> None:
        self.registry: NovelRegistry = load_catalog(write_catalog(tmp_path))
        self.root = tmp_path / "ws"
        self.root.mkdir()
        database = Database(f"sqlite:///{(tmp_path / 'db.sqlite').as_posix()}")
        database.prepare()
        self.jobs = SqlAlchemyTranslationJobRepository(database)
        self.listing = ListKakuyomuEpisodes(
            self.registry,
            toc,
            ListChapters(
                self.registry,
                Workspace(self.root),
                SqlAlchemyWorkingCopyRepository(database),
            ),
            self.jobs,
        )
        self.batch = EnqueueEpisodeBatch(
            self.registry, self.listing, EnqueueTranslation(self.jobs)
        )

    def enqueue(self, first: int, last: int):  # noqa: ANN201
        """Run one batch for the test novel."""
        return self.batch.execute(EnqueueBatchInput("novel", first, last))


@pytest.fixture
def fixture(tmp_path: Path) -> Fixture:
    """Compose the batch use cases over temporary stores."""
    return Fixture(tmp_path, FakeTableOfContents())


def test_listing_numbers_states_and_specials(fixture: Fixture) -> None:
    """Entries carry chapter numbers, local state and queue flags."""
    create_run(
        fixture.root, "a" * 32, chapter=1, timestamp="2026-01-01T00:00:00"
    )
    create_run(
        fixture.root,
        "b" * 32,
        chapter=4,
        status="failed",
        timestamp="2026-01-01T00:00:00",
    )
    fixture.enqueue(2, 2)

    entries = fixture.listing.execute(ListEpisodesInput("novel"))

    assert [(e.chapter, e.translatable) for e in entries] == [
        (1, False),
        (2, False),
        (None, False),
        (3, True),
        (4, True),
    ]
    assert entries[0].translated
    assert entries[1].queued
    assert not entries[4].translated


def test_listing_uses_registered_work_id(tmp_path: Path) -> None:
    """The table of contents is requested for the registered work."""
    toc = FakeTableOfContents()
    Fixture(tmp_path, toc).listing.execute(ListEpisodesInput("novel"))

    assert toc.requested == [WORK_ID]


def test_duplicate_chapter_numbers_are_rejected(tmp_path: Path) -> None:
    """Ambiguous numbering is an explicit error, never a silent choice."""
    toc = FakeTableOfContents((*EPISODES, EPISODES[0]))

    with pytest.raises(ValidationError, match="more than once: 1"):
        Fixture(tmp_path, toc).listing.execute(ListEpisodesInput("novel"))


def test_batch_enqueues_new_chapters_and_skips_the_rest(
    fixture: Fixture,
) -> None:
    """Only new, listed chapters become episode jobs with catalog settings."""
    create_run(
        fixture.root, "a" * 32, chapter=1, timestamp="2026-01-01T00:00:00"
    )

    result = fixture.enqueue(1, 5)

    assert result.enqueued == (2, 3, 4)
    assert [(s.chapter, s.reason) for s in result.skipped] == [
        (1, "already translated"),
        (5, "not listed on Kakuyomu"),
    ]
    job = fixture.jobs.get(result.job_ids[1])
    assert job is not None
    assert (job.chapter, job.source_kind, job.source_ref) == (
        3,
        JobSourceKind.EPISODE,
        "103",
    )
    assert (job.model, job.volume) == ("catalog-model", 2)


def test_repeating_a_batch_creates_no_duplicates(fixture: Fixture) -> None:
    """Re-enqueueing the same range skips queued chapters."""
    first = fixture.enqueue(1, 3)
    second = fixture.enqueue(1, 3)

    assert first.enqueued == (1, 2, 3)
    assert second.enqueued == ()
    assert {s.reason for s in second.skipped} == {"already queued"}


@pytest.mark.parametrize(("first", "last"), [(3, 2), (0, 1), (1, 21)])
def test_invalid_ranges_are_rejected(
    fixture: Fixture, first: int, last: int
) -> None:
    """Descending, non-positive and oversized ranges fail before listing."""
    with pytest.raises(ValidationError):
        fixture.enqueue(first, last)


def test_toc_failure_creates_no_jobs(tmp_path: Path) -> None:
    """A table-of-contents failure leaves the queue untouched."""

    class Failing(FakeTableOfContents):
        def fetch(self, work_id: str) -> tuple[KakuyomuEpisode, ...]:
            raise ValidationError("down")

    fixture = Fixture(tmp_path, Failing())

    with pytest.raises(ValidationError, match="down"):
        fixture.enqueue(1, 3)
    assert fixture.jobs.list_recent() == []


def test_novel_without_kakuyomu_root_is_rejected(tmp_path: Path) -> None:
    """Listing requires a registered Kakuyomu episode root."""
    config = write_catalog(tmp_path)
    config.write_text(
        CATALOG_YAML.replace(
            f"    kakuyomu_episode_root: https://kakuyomu.jp/works/{WORK_ID}"
            "/episodes\n",
            "",
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValidationError, match="kakuyomu_episode_root"):
        load_catalog(config).kakuyomu_work_id("novel")


def test_cli_lists_and_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI lists episodes and queues a batch over the workspace DB."""
    monkeypatch.setattr(
        KakuyomuTableOfContents, "fetch", lambda self, work_id: EPISODES
    )
    config = write_catalog(tmp_path)
    common = ["--config", str(config), "--workspace", str(tmp_path / "ws")]

    listing = CliRunner().invoke(
        app, ["kakuyomu", "episodes", "novel", *common]
    )
    batch = CliRunner().invoke(
        app,
        ["translate-batch", "--novel", "novel", "--from", "2", "--to", "3"]
        + common,
    )

    assert listing.exit_code == 0, listing.output
    assert "special (not batchable)" in listing.output
    assert "第３話　全角" in listing.output
    assert batch.exit_code == 0, batch.output
    assert "Queued chapter 2\nQueued chapter 3\n" in batch.output
    assert "novel-translator-worker" in batch.output


class _Inputs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.values: dict[str, str] = {}

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        found = dict(attrs)
        name = found.get("name")
        if tag == "input" and name:
            self.values[name] = found.get("value") or ""


def input_values(html: str) -> dict[str, str]:
    """Return form input values by name."""
    parser = _Inputs()
    parser.feed(html)
    return parser.values


def web_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Compose the web app over a fake Kakuyomu table of contents."""
    monkeypatch.setattr(
        KakuyomuTableOfContents, "fetch", lambda self, work_id: EPISODES
    )
    workspace = tmp_path / "ws"
    workspace.mkdir()
    database_url = f"sqlite:///{(tmp_path / 'web.sqlite').as_posix()}"
    return TestClient(
        create_app(write_catalog(tmp_path), workspace, database_url)
    )


def test_episodes_page_lists_states_and_suggests_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page lists every episode and prefills the first new chapters."""
    client = web_client(tmp_path, monkeypatch)
    create_run(
        tmp_path / "ws", "a" * 32, chapter=1, timestamp="2026-01-01T00:00:00"
    )

    response = client.get("/novels/novel/episodes")

    assert response.status_code == 200
    assert "記念ＳＳ" in response.text
    assert input_values(response.text) == {
        "first": "2",
        "last": "4",
        "volume": "2",
    }
    assert "/novels/novel/chapters/1" in response.text
    assert "/novels/novel/episodes" in client.get("/novels/novel").text


def test_batch_form_queues_and_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Posting a range queues jobs and links each one."""
    client = web_client(tmp_path, monkeypatch)

    first = client.post(
        "/novels/novel/episodes/batch", data={"first": "2", "last": "5"}
    )
    again = client.post(
        "/novels/novel/episodes/batch", data={"first": "2", "last": "3"}
    )

    assert first.status_code == 200
    assert first.text.count("/translate/jobs/") == 3
    assert "not listed on Kakuyomu" in first.text
    assert "already queued" in again.text
    assert "0 queued" in again.text


@pytest.mark.parametrize(
    "data", [{"first": "x", "last": "2"}, {"first": "1", "last": "30"}]
)
def test_batch_form_rejects_bad_ranges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: dict[str, str]
) -> None:
    """Invalid ranges answer an orienting 400 page."""
    response = web_client(tmp_path, monkeypatch).post(
        "/novels/novel/episodes/batch", data=data
    )

    assert response.status_code == 400


def test_concurrent_batches_create_one_job_per_chapter(
    tmp_path: Path,
) -> None:
    """Double submissions racing past the active-job check never duplicate."""
    barrier = threading.Barrier(2)

    class Racing(FakeTableOfContents):
        def fetch(self, work_id: str) -> tuple[KakuyomuEpisode, ...]:
            barrier.wait()
            return EPISODES

    fixture = Fixture(tmp_path, Racing())
    threads = [
        threading.Thread(target=fixture.enqueue, args=(1, 4)) for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    chapters = sorted(job.chapter for job in fixture.jobs.list_recent())
    assert chapters == [1, 2, 3, 4]


class _Links(HTMLParser):
    """Collect the href of every link styled as a button."""

    def __init__(self) -> None:
        super().__init__()
        self.buttons: list[str] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        names = dict(attrs)
        if tag == "a" and "btn" in (names.get("class") or "").split():
            self.buttons.append(names.get("href") or "")


def button_links(html: str) -> list[str]:
    """Return the hrefs of button-styled links."""
    parser = _Links()
    parser.feed(html)
    return parser.buttons


def test_batch_is_reachable_from_novel_and_translate_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both pages offer a visible button to the Kakuyomu batch."""
    client = web_client(tmp_path, monkeypatch)

    novel = button_links(client.get("/novels/novel").text)
    translate = button_links(client.get("/translate").text)

    assert "/novels/novel/episodes" in novel
    assert "/novels/novel/episodes" in translate
