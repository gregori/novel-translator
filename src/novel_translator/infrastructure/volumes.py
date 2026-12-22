"""Filesystem repository for append-only run volume corrections."""

import json
from dataclasses import asdict
from pathlib import Path
from typing import cast

from novel_translator.domain.errors import IntegrityError
from novel_translator.domain.models import RUN_ID_PATTERN, VolumeCorrection
from novel_translator.infrastructure.filesystem import WorkspaceStorage


def volume_ledger_name(run_id: str) -> str:
    """Return the workspace-relative ledger path of one run.

    Each run has its own file so damage never hides other chapters.
    """
    return f"editorial/volumes/{run_id}.jsonl"


class VolumeRepository:
    """Persist volume corrections without rewriting run metadata."""

    def __init__(self, storage: WorkspaceStorage) -> None:
        self._storage = storage

    def append(self, correction: VolumeCorrection) -> None:
        """Append one correction event."""
        path = self._storage.safe(Path(volume_ledger_name(correction.run_id)))
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(asdict(correction), sort_keys=True) + "\n")

    def corrected(self, run_id: str) -> int | None:
        """Return the most recent corrected volume, if there is one."""
        if RUN_ID_PATTERN.fullmatch(run_id) is None:
            return None
        path = self._storage.safe(Path(volume_ledger_name(run_id)))
        if not path.exists():
            return None
        try:
            events = [
                _parse(line, run_id)
                for line in path.read_text(encoding="utf-8").splitlines()
            ]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise IntegrityError("Volume corrections are invalid.") from error
        # Bundle imports append older events after newer local ones.
        latest = max(
            reversed(events), key=lambda event: event.timestamp, default=None
        )
        return latest.volume if latest is not None else None


def _parse(line: str, run_id: str) -> VolumeCorrection:
    raw = cast(dict[str, object], json.loads(line))
    volume = raw["volume"]
    timestamp = raw["timestamp"]
    if (
        raw["run_id"] != run_id
        or type(volume) is not int
        or volume < 1
        or not isinstance(timestamp, str)
    ):
        raise ValueError("invalid volume correction")
    return VolumeCorrection(run_id, volume, timestamp)
