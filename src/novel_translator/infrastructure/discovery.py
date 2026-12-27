"""Private discovery catalogue persisted atomically inside the workspace."""

from pathlib import Path

from filelock import FileLock, Timeout

from novel_translator.domain.discovery import DiscoveryCatalog
from novel_translator.domain.errors import ValidationError
from novel_translator.infrastructure.filesystem import WorkspaceStorage


class FilesystemDiscovery:
    """Merge batches without dropping rows or overwriting newer ones."""

    def __init__(self, storage: WorkspaceStorage) -> None:
        self.storage = storage

    @property
    def path(self) -> Path:
        return self.storage.safe(Path("discovery") / "catalog.json")

    def read(self) -> DiscoveryCatalog | None:
        path = self.path
        if not path.exists():
            return None
        try:
            return DiscoveryCatalog.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except (ValueError, OSError) as error:
            raise ValidationError(
                "Stored discovery catalogue is invalid."
            ) from error

    def merge(self, incoming: DiscoveryCatalog) -> DiscoveryCatalog:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.storage.safe(Path("discovery") / "catalog.lock")
        try:
            with FileLock(str(lock), timeout=10):
                current = self.read()
                if current is None:
                    merged = incoming
                else:
                    if incoming.generated_at < current.generated_at:
                        raise ValidationError(
                            "Import predates the current discovery catalogue."
                        )
                    indexed = {
                        item.candidate_id: item for item in current.candidates
                    }
                    for item in incoming.candidates:
                        previous = indexed.get(item.candidate_id)
                        if (
                            previous is not None
                            and item.checked_at < previous.checked_at
                        ):
                            raise ValidationError(
                                f"Stale candidate: {item.candidate_id}."
                            )
                        if (
                            previous is not None
                            and incoming.generated_at == current.generated_at
                            and item != previous
                        ):
                            raise ValidationError(
                                "Conflicting import with the same timestamp."
                            )
                        indexed[item.candidate_id] = item
                    try:
                        merged = DiscoveryCatalog(
                            schema_version=1,
                            generated_at=incoming.generated_at,
                            candidates=list(indexed.values()),
                        )
                    except ValueError as error:
                        raise ValidationError(
                            f"Discovery identity conflict: {error}"
                        ) from error
                if merged != current:
                    self.storage.atomic_replace(
                        path, merged.model_dump_json(indent=2) + "\n"
                    )
                return merged
        except Timeout as error:
            raise ValidationError(
                "Discovery catalogue is busy; retry."
            ) from error
