"""Tests for the exportable evaluation dataset."""

import json
from pathlib import Path

from test_bible_candidates import (
    DRAFT,
    REVISED,
    SOURCE,
    add_run,
    catalog_path,
    registry,
)
from typer.testing import CliRunner

from novel_translator.application.evaluation_dataset import (
    EvaluationDatasetInput,
    ExportEvaluationDataset,
)
from novel_translator.cli.app import app
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text


def export(tmp_path: Path, *extra: str):  # noqa: ANN201
    """Invoke the CLI export into tmp_path/out.jsonl."""
    output = tmp_path / "out.jsonl"
    args = ["metrics", "export", "novel", "--output", str(output)]
    args += ["--workspace", str(tmp_path / "ws")]
    args += ["--config", str(catalog_path(tmp_path)), *extra]
    return CliRunner().invoke(app, args), output


def test_one_record_per_approved_run_with_texts(tmp_path: Path) -> None:
    """Records carry texts, metrics and provenance, ordered by chapter."""
    workspace = Workspace(tmp_path)
    add_run(workspace, "b" * 32, 2)
    add_run(workspace, "a" * 32, 1)
    add_run(workspace, "c" * 32, 3, novel="other")

    result = ExportEvaluationDataset(registry(tmp_path), workspace).execute(
        EvaluationDatasetInput("novel")
    )

    assert [r.metrics.identity.chapter for r in result.records] == [1, 2]
    record = result.records[0]
    assert (record.source, record.draft, record.approved) == (
        SOURCE,
        DRAFT,
        REVISED,
    )
    assert record.schema_version == 1
    assert result.issues == ()


def test_cli_writes_jsonl_with_verifiable_hashes(tmp_path: Path) -> None:
    """Each line parses and its hashes match its texts."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, "a" * 32, 1)
    add_run(workspace, "b" * 32, 2)

    result, output = export(tmp_path)

    assert result.exit_code == 0, result.output
    assert "Records written: 2" in result.output
    raw = output.read_bytes()
    assert b"\r\n" not in raw
    lines = raw.decode("utf-8").splitlines()
    assert len(lines) == 2
    for line in lines:
        record = json.loads(line)
        metrics = record["metrics"]
        assert sha256_text(record["source"]) == metrics["source_hash"]
        assert sha256_text(record["draft"]) == metrics["draft_hash"]
        assert sha256_text(record["approved"]) == metrics["approved_hash"]
        assert metrics["counts"]["edit_rate"] == 0.4
    assert "文化祭" in lines[0]


def test_cli_refuses_to_overwrite_without_flag(tmp_path: Path) -> None:
    """An existing output file is kept unless --overwrite is given."""
    add_run(Workspace(tmp_path / "ws"), "a" * 32, 1)
    (tmp_path / "out.jsonl").write_text("keep", encoding="utf-8")

    refused, output = export(tmp_path)
    assert refused.exit_code == 2
    assert output.read_text(encoding="utf-8") == "keep"

    replaced, _ = export(tmp_path, "--overwrite")
    assert replaced.exit_code == 0
    assert len(output.read_text(encoding="utf-8").splitlines()) == 1


def test_cli_reports_corrupt_runs_and_exports_the_rest(
    tmp_path: Path,
) -> None:
    """A damaged run becomes an issue on stderr, not a failed export."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, "a" * 32, 1)
    add_run(workspace, "b" * 32, 2)
    (tmp_path / "ws" / "runs" / ("b" * 32) / "source.txt").write_text(
        "改ざん", encoding="utf-8"
    )

    result, output = export(tmp_path)

    assert result.exit_code == 0
    assert "Records written: 1" in result.output
    assert "Issue: run bbbbbbbb" in result.output
    assert len(output.read_text(encoding="utf-8").splitlines()) == 1
