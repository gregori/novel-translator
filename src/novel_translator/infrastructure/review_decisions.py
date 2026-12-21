"""Filesystem repository for append-only review finding decisions."""

import json
from dataclasses import asdict
from pathlib import Path
from typing import cast

from novel_translator.domain.errors import IntegrityError
from novel_translator.domain.models import ReviewDismissal
from novel_translator.infrastructure.filesystem import WorkspaceStorage

_PATH = Path("editorial") / "review_decisions.jsonl"


class ReviewDecisionRepository:
    """Persist dismissals of review findings without rewriting history."""

    def __init__(self, storage: WorkspaceStorage) -> None:
        self._storage = storage

    def append_dismissal(self, dismissal: ReviewDismissal) -> None:
        """Append one dismissal event."""
        path = self._storage.safe(_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    asdict(dismissal), ensure_ascii=False, sort_keys=True
                )
                + "\n"
            )

    def dismissed(self, run_id: str) -> set[tuple[str, str]]:
        """Return the (rule, target) pairs dismissed for one run."""
        path = self._storage.safe(_PATH)
        if not path.exists():
            return set()
        found: set[tuple[str, str]] = set()
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                raw = cast(dict[str, object], json.loads(line))
                if raw.get("run_id") == run_id:
                    found.add((str(raw["rule"]), str(raw["target"])))
        except (
            OSError,
            UnicodeError,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            raise IntegrityError("Review decisions are invalid.") from error
        return found
