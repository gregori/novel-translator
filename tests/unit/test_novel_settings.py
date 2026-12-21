"""Behavior tests for editing novel settings in the catalog."""

import re
from pathlib import Path

import pytest
import yaml
from test_episode_batch import input_values, web_client
from test_novels_register import create_registry

from novel_translator.domain.errors import ValidationError
from novel_translator.infrastructure.catalog import (
    TranslationConfig,
    load_catalog,
)


def test_update_settings_rewrites_only_editable_fields(tmp_path: Path) -> None:
    """Translation defaults change; aliases, paths and export survive."""
    registry = create_registry(tmp_path)

    registry.update_settings(
        "test-novel", TranslationConfig(provider="p", model="new-model"), None
    )

    novel = load_catalog(registry.path).novel("test-novel")
    assert registry.novel("test-novel").translation.model == "new-model"
    assert novel.translation == TranslationConfig(
        provider="p", model="new-model"
    )
    assert novel.kakuyomu_episode_root is None
    assert novel.run_aliases == ("legacy-test-novel",)
    assert novel.export.repository == "gregori/novels-site"
    assert novel.bible == Path("bible.yaml")


def test_invalid_settings_leave_the_catalog_untouched(tmp_path: Path) -> None:
    """A bad Kakuyomu root is rejected before the file is rewritten."""
    registry = create_registry(tmp_path)
    before = registry.path.read_text(encoding="utf-8")

    with pytest.raises(ValidationError, match="kakuyomu_episode_root"):
        registry.update_settings(
            "test-novel",
            TranslationConfig(provider="p", model="m"),
            "https://example.com/works/1/episodes",
        )

    assert registry.path.read_text(encoding="utf-8") == before


def test_settings_form_changes_the_model_used_by_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saving the form switches the model of the next batch jobs."""
    client = web_client(tmp_path, monkeypatch)
    assert "/novels/novel/settings" in client.get("/novels/novel").text
    form = input_values(client.get("/novels/novel/settings").text)
    assert form["model"] == "catalog-model"

    saved = client.post(
        "/novels/novel/settings",
        data={**form, "model": "  new-model  "},
    )
    batch = client.post(
        "/novels/novel/episodes/batch", data={"first": "1", "last": "1"}
    )
    job_url = re.search(r"/translate/jobs/[0-9a-f]+", batch.text)

    assert saved.status_code == 200
    assert "Saved." in saved.text
    assert input_values(saved.text)["model"] == "new-model"
    stored = yaml.safe_load((tmp_path / "novels.yaml").read_text("utf-8"))
    assert stored["novels"]["novel"]["translation"]["model"] == "new-model"
    assert job_url is not None
    assert "opencode-go · new-model" in client.get(job_url.group()).text


def test_settings_form_reports_errors_and_keeps_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A blank model is rejected with the typed values preserved."""
    client = web_client(tmp_path, monkeypatch)

    response = client.post(
        "/novels/novel/settings",
        data={"provider": "opencode-go", "model": " ", "volume": "4"},
    )

    assert response.status_code == 400
    assert "model are required" in response.text
    assert input_values(response.text)["volume"] == "4"
    assert client.get("/novels/unknown/settings").status_code == 404
