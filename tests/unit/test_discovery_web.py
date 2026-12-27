"""Discovery import, filters, export and registration boundaries."""

import csv
import io
import json
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from novel_translator.application.discovery import (
    candidate_revision,
    draft_bible,
)
from novel_translator.domain.translation import TranslationBible
from novel_translator.web.app import create_app

CATALOG = """novels:
  existing:
    title: Existing Novel
    bible: existing.yaml
    source_directory: existing-sources
    export:
      repository: gregori/novels-site
      directory: src/content/novels/existing
    translation:
      provider: opencode-go
      model: test-model
"""


def client_for(tmp_path: Path) -> TestClient:
    catalog = tmp_path / "novels.yaml"
    if not catalog.exists():
        catalog.write_text(CATALOG, encoding="utf-8")
    return TestClient(
        create_app(
            catalog,
            tmp_path / "workspace",
            f"sqlite:///{(tmp_path / 'web.sqlite').as_posix()}",
        )
    )


def candidate(
    candidate_id: str = "test-kakuyomu",
    work_url: str = "https://kakuyomu.jp/works/123",
    **overrides: object,
) -> dict[str, object]:
    return {
        "candidate_id": candidate_id,
        "title": "Test candidate",
        "edition": "web_novel",
        "decision": "candidate",
        "priority": "high",
        "work_url": work_url,
        "original_episodes": 80,
        "original_main_chapters": 79,
        "original_status": "complete",
        "gap_status": "apparent",
        "estimated_gap": 72,
        "latest_translation": "c7",
        "latest_translation_date": "2022-11-19",
        "checked_at": "2026-12-27",
        "synopsis": "Cooking and school romance",
        "evidence": [{"label": "Original", "url": work_url}],
        **overrides,
    }


def imported(
    client: TestClient,
    candidates: list[dict[str, object]],
    generated_at: str = "2026-12-27T11:00:00Z",
    **overrides: object,
):
    return client.post(
        "/discovery/import",
        files={
            "file": (
                "catalog.json",
                json.dumps(
                    {
                        "schema_version": 1,
                        "generated_at": generated_at,
                        "candidates": candidates,
                        **overrides,
                    }
                ).encode(),
                "application/json",
            ),
        },
        follow_redirects=False,
    )


def test_discovery_flow(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    assert "No discovery catalogue" in client.get("/discovery").text
    assert imported(client, [candidate()]).status_code == 303
    page = client.get("/discovery")
    assert page.status_code == 200
    assert "72</strong> potential missing" in page.text
    assert "Cooking and school romance" in page.text
    assert "Prepare new novel" in page.text
    assert (
        client.get("/discovery?q=Cooking&decision=&priority=").status_code
        == 200
    )
    assert "Test candidate" not in client.get("/discovery?q=missing").text
    assert (
        "Test candidate" not in client.get("/discovery?decision=excluded").text
    )
    assert "Test candidate" in client.get("/discovery?priority=high").text
    assert "Test candidate" not in client.get("/discovery?priority=low").text
    assert (
        client.get("/discovery/export.json").json()["candidates"][0][
            "candidate_id"
        ]
        == "test-kakuyomu"
    )
    export = client.get("/discovery/export.csv?decision=candidate")
    data = list(
        csv.DictReader(io.StringIO(export.content.decode("utf-8-sig")))
    )
    assert data[0]["estimated_gap"] == "72"
    before = (tmp_path / "novels.yaml").read_bytes()
    preview = client.get("/novels/new?discovery_id=test-kakuyomu")
    assert preview.status_code == 200
    assert 'value="https://kakuyomu.jp/works/123"' in preview.text
    assert "Discovery draft" in preview.text
    assert (tmp_path / "novels.yaml").read_bytes() == before
    assert not (tmp_path / "config").exists()
    bible = client.app.state.services.discovery.candidate("test-kakuyomu")

    text = draft_bible(bible)
    assert (
        TranslationBible.model_validate(yaml.safe_load(text)).characters == []
    )
    result = client.post(
        "/novels/new",
        data={
            "discovery_id": "test-kakuyomu",
            "discovery_revision": candidate_revision(bible),
            "novel_id": "test-kakuyomu",
            "title": "Test candidate",
            "kakuyomu_work": "https://kakuyomu.jp/works/123",
            "model": "test-model",
            "bible_text": text,
        },
        follow_redirects=False,
    )
    assert result.status_code == 303
    assert "Already registered" in client.get("/discovery").text
    assert (
        client.get("/novels/new?discovery_id=test-kakuyomu").status_code == 400
    )
    assert "No chapters yet" in client.get("/novels/test-kakuyomu").text
    assert not list((tmp_path / "workspace" / "runs").glob("*"))


def test_syosetu_prefill_and_licensed_exclusion(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    items = [
        candidate("syosetu", "https://ncode.syosetu.com/n1234ab/"),
        candidate(
            "licensed",
            "https://kakuyomu.jp/works/456",
            rights_status="licensed",
        ),
        candidate(
            "excluded", "https://kakuyomu.jp/works/789", decision="excluded"
        ),
    ]
    assert imported(client, items).status_code == 303
    preview = client.get("/novels/new?discovery_id=syosetu")
    assert (
        'name="syosetu_work" type="url" value="https://ncode.syosetu.com/n1234ab/"'
        in preview.text
    )
    assert client.get("/novels/new?discovery_id=licensed").status_code == 400
    assert client.get("/novels/new?discovery_id=excluded").status_code == 400
    assert client.get("/novels/new?discovery_id=missing").status_code == 400


def test_merge_is_idempotent_and_persistent(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    first = candidate()
    assert imported(client, [first]).status_code == 303
    path = tmp_path / "workspace" / "discovery" / "catalog.json"
    same_bytes = path.read_bytes()
    assert imported(client, [first]).status_code == 303
    assert path.read_bytes() == same_bytes
    assert (
        imported(
            client,
            [candidate("new", "https://kakuyomu.jp/works/456", title="New")],
            "2026-12-27T12:00:00Z",
        ).status_code
        == 303
    )
    assert (
        len(
            client_for(tmp_path)
            .get("/discovery/export.json")
            .json()["candidates"]
        )
        == 2
    )
    assert imported(client, [first]).status_code == 400
    before = path.read_bytes()
    assert (
        imported(
            client,
            [candidate("duplicate", "https://kakuyomu.jp/works/123/")],
            "2026-12-27T13:00:00Z",
        ).status_code
        == 400
    )
    assert path.read_bytes() == before


def test_invalid_or_unsafe_batch_preserves_data(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    assert imported(client, [candidate()]).status_code == 303
    before = client.get("/discovery/export.json").content
    unsafe = [
        candidate("bad", "https://bad.example/works/123"),
        candidate(
            "bad", evidence=[{"label": "bad", "url": "javascript:alert(1)"}]
        ),
        candidate("bad", gap_status="verified", evidence=[]),
        candidate("bad", gap_status="unknown", estimated_gap=4),
        candidate("bad", original_main_chapters=100),
    ]
    for item in unsafe:
        assert (
            imported(client, [item], "2026-12-27T13:00:00Z").status_code == 400
        )
        assert client.get("/discovery/export.json").content == before
    assert imported(client, [candidate()], schema_version=2).status_code == 400
    assert (
        client.post(
            "/discovery/import", files={"file": ("bad.json", b"x" * 5_000_001)}
        ).status_code
        == 400
    )


def test_html_and_csv_escape_imported_text(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    entry = candidate(
        title="=HYPERLINK(1)", synopsis="<script>alert(1)</script>"
    )
    assert imported(client, [entry]).status_code == 303
    assert "<script>alert(1)</script>" not in client.get("/discovery").text
    csv_text = client.get("/discovery/export.csv").content.decode("utf-8-sig")
    assert "'=HYPERLINK" in csv_text


def test_updated_preview_and_source_change_are_rejected(
    tmp_path: Path,
) -> None:
    client = client_for(tmp_path)
    assert imported(client, [candidate()]).status_code == 303
    item = client.app.state.services.discovery.candidate("test-kakuyomu")
    before = (tmp_path / "novels.yaml").read_bytes()
    form = {
        "discovery_id": item.candidate_id,
        "discovery_revision": candidate_revision(item),
        "novel_id": "custom-slug",
        "title": item.title,
        "model": "test-model",
        "kakuyomu_work": "https://kakuyomu.jp/works/999",
        "bible_text": draft_bible(item),
    }
    assert client.post("/novels/new", data=form).status_code == 400
    assert (tmp_path / "novels.yaml").read_bytes() == before
    form["kakuyomu_work"] = "https://kakuyomu.jp/works/123"
    assert (
        imported(
            client, [candidate(notes="New evidence")], "2026-12-27T12:00:00Z"
        ).status_code
        == 303
    )
    stale = client.post("/novels/new", data=form)
    assert stale.status_code == 400
    assert "Discovery has changed" in stale.text
    assert (tmp_path / "novels.yaml").read_bytes() == before


def test_pagination_does_not_truncate_export(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    items = [
        candidate(f"example-{n}", f"https://kakuyomu.jp/works/{n}")
        for n in range(1, 41)
    ]
    assert imported(client, items).status_code == 303
    first = client.get("/discovery?decision=candidate")
    second = client.get("/discovery?decision=candidate&page=2")
    assert "40 matching entries" in first.text
    assert first.text.count("Prepare new novel") == 30
    assert second.text.count("Prepare new novel") == 10
    result = client.get("/discovery/export.csv?decision=candidate&page=2")
    rows = list(
        csv.DictReader(io.StringIO(result.content.decode("utf-8-sig")))
    )
    assert len(rows) == 40


def test_unique_source_registration_is_enforced_under_catalog_lock(
    tmp_path: Path,
) -> None:
    import pytest

    from novel_translator.application.novels import RegisterNovelInput
    from novel_translator.domain.errors import ValidationError

    client = client_for(tmp_path)
    register = client.app.state.services.register_novel
    args = {
        "title": "Discovery test",
        "model": "test-model",
        "export_repository": "gregori/novels-site",
        "bible_text": "title: Discovery test\n",
        "kakuyomu_episode_root": "https://kakuyomu.jp/works/123/episodes",
        "require_unique_source": True,
    }
    register.execute(RegisterNovelInput(novel_id="first-choice", **args))
    with pytest.raises(ValidationError, match="source is already registered"):
        register.execute(RegisterNovelInput(novel_id="second-choice", **args))
    assert not (
        tmp_path / "config" / "second-choice.translation-bible.yaml"
    ).exists()
