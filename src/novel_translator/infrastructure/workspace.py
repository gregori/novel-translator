"""Composition root for filesystem workspace repositories."""

from pathlib import Path

from novel_translator.infrastructure.approvals import ApprovalRepository
from novel_translator.infrastructure.exports import ExportRepository
from novel_translator.infrastructure.filesystem import WorkspaceStorage
from novel_translator.infrastructure.review_decisions import (
    ReviewDecisionRepository,
)
from novel_translator.infrastructure.revisions import RevisionRepository
from novel_translator.infrastructure.run_reader import RunReader
from novel_translator.infrastructure.runs import RunRepository
from novel_translator.infrastructure.volumes import VolumeRepository


class Workspace:
    """Expose cohesive repositories over one persistent workspace root."""

    def __init__(self, root: Path) -> None:
        storage = WorkspaceStorage(root)
        self.storage = storage
        self.runs = RunRepository(storage)
        self.exports = ExportRepository(storage)
        self.volumes = VolumeRepository(storage)
        self.reader = RunReader(storage, self.volumes)
        self.revisions = RevisionRepository(storage)
        self.approvals = ApprovalRepository(storage)
        self.review_decisions = ReviewDecisionRepository(storage)
