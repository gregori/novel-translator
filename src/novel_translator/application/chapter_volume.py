"""Correct the volume of an already translated chapter."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from novel_translator.domain.errors import ValidationError
from novel_translator.domain.models import VolumeCorrection
from novel_translator.infrastructure.workspace import Workspace


@dataclass(frozen=True, slots=True)
class CorrectVolumeInput:
    """Select one run and its correct volume."""

    run_id: str
    volume: int


class CorrectVolume:
    """Record a run's correct volume, leaving the run itself immutable."""

    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace

    def execute(self, request: CorrectVolumeInput) -> bool:
        """Record the volume and report whether it changed."""
        if request.volume < 1:
            raise ValidationError("Volume must be a positive number.")
        if self._workspace.reader.volume(request.run_id) == request.volume:
            return False
        self._workspace.volumes.append(
            VolumeCorrection(
                run_id=request.run_id,
                volume=request.volume,
                timestamp=datetime.now(UTC).isoformat(timespec="microseconds"),
            )
        )
        return True
