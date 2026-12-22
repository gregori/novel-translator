"""Behavior tests for correcting the volume of a translated chapter."""

import re
from pathlib import Path

import pytest
from test_bundles import RUN_ID as BUNDLE_RUN
from test_bundles import export_payload, seed_run
from test_episode_batch import input_values, web_client
from test_publish import RUN_ID, FakePublisher, make_workspace, publish
from test_web import create_run

from novel_translator.application.bundles import (
    ImportRunBundle,
    ImportRunBundleInput,
)
from novel_translator.application.chapter_volume import (
    CorrectVolume,
    CorrectVolumeInput,
)
from novel_translator.domain.errors import IntegrityError, ValidationError
from novel_translator.domain.models import VolumeCorrection
from novel_translator.infrastructure.workspace import Workspace


def correct(workspace: Workspace, volume: int, run_id: str = RUN_ID) -> bool:
    """Correct one run's volume through the use case."""
    return CorrectVolume(workspace).execute(CorrectVolumeInput(run_id, volume))


def test_corrected_volume_is_published_without_touching_the_run(
    tmp_path: Path,
) -> None:
    """Republishing renders the new volume on the same approved text."""
    workspace = make_workspace(tmp_path / "workspace")
    metadata = tmp_path / "workspace" / "runs" / RUN_ID / "run.json"
    metadata.write_text(
        '{"identity": {"chapter": 1}, "volume": 3}', encoding="utf-8"
    )
    before = metadata.read_bytes()
    publisher = FakePublisher()
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()

    first = publish(workspace, publisher, tmp_path / "a")
    assert correct(workspace, 4)
    second = publish(workspace, publisher, tmp_path / "b")

    old, new = (call["content"] for call in publisher.calls)
    assert "\nvolume: 3\n" in old
    assert new == old.replace("\nvolume: 3\n", "\nvolume: 4\n")
    assert first.content_hash == second.content_hash
    assert metadata.read_bytes() == before


def test_latest_correction_wins_and_repeats_are_ignored(
    tmp_path: Path,
) -> None:
    """Corrections can be redone; an unchanged volume records nothing."""
    workspace = make_workspace(tmp_path)

    assert correct(workspace, 4)
    assert not correct(workspace, 4)
    assert correct(workspace, 5)
    workspace.volumes.append(VolumeCorrection(RUN_ID, 2, "2020-01-01"))

    assert workspace.reader.volume(RUN_ID) == 5
    with pytest.raises(ValidationError, match="positive"):
        correct(workspace, 0)


def test_damaged_ledger_affects_only_its_run(tmp_path: Path) -> None:
    """A corrupt correction never hides the volume of another run."""
    other = "d" * 32
    workspace = make_workspace(tmp_path)
    create_run(tmp_path, other)
    correct(workspace, 4)
    correct(workspace, 6, other)
    ledger = tmp_path / "editorial" / "volumes" / f"{RUN_ID}.jsonl"
    ledger.write_text("{broken\n", encoding="utf-8")

    with pytest.raises(IntegrityError, match="Volume corrections"):
        workspace.reader.volume(RUN_ID)
    assert workspace.reader.inspect_run(other)["volume"] == 6


def test_bundle_carries_the_correction(tmp_path: Path) -> None:
    """Syncing a run to another machine keeps its corrected volume."""
    source = tmp_path / "source"
    seed_run(source)
    correct(Workspace(source), 4, BUNDLE_RUN)
    target = Workspace(tmp_path / "target")
    payload = export_payload(source)

    ImportRunBundle(target).execute(ImportRunBundleInput(payload))
    correct(target, 5, BUNDLE_RUN)
    ImportRunBundle(target).execute(ImportRunBundleInput(payload))

    assert target.reader.volume(BUNDLE_RUN) == 5


def test_chapter_page_updates_the_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The form corrects the selected run and shows the new volume."""
    client = web_client(tmp_path, monkeypatch)
    create_run(tmp_path / "ws", "a" * 32, timestamp="2026-01-01T00:00:00")
    create_run(tmp_path / "ws", "b" * 32, timestamp="2026-01-02T00:00:00")
    url = "/novels/novel/chapters/1"

    saved = client.post(f"{url}/volume", data={"volume": "4", "run_choice": 1})
    blank = client.post(f"{url}/volume", data={"run_choice": "1"})

    assert saved.status_code == 200
    assert "Volume updated." in saved.text
    assert input_values(saved.text)["volume"] == "4"
    other = client.get(f"{url}?run_choice=2").text
    assert input_values(other)["volume"] == ""
    assert "vol. 4" in client.get(url).text
    assert blank.status_code == 400


def test_batch_form_overrides_the_default_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The batch form starts at the default and queues the chosen volume."""
    client = web_client(tmp_path, monkeypatch)
    page = "/novels/novel/episodes"
    assert input_values(client.get(page).text)["volume"] == "2"

    for chapter, volume in (("1", "7"), ("2", "")):
        batch = client.post(
            f"{page}/batch",
            data={"first": chapter, "last": chapter, "volume": volume},
        )
        assert re.search(r"/translate/jobs/[0-9a-f]+", batch.text)

    services = client.app.state.services  # type: ignore[attr-defined]
    jobs = services.list_translation_jobs.execute()
    assert {job.chapter: job.volume for job in jobs} == {1: 7, 2: 2}
