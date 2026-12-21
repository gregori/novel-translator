"""Read-only sources of the chapters as published on the novels-site."""

import subprocess
from pathlib import Path

from novel_translator.infrastructure.catalog import NovelRegistry
from novel_translator.infrastructure.github import GitHubSitePublisher


class CheckoutPublishedSource:
    """Read published chapters from a local novels-site checkout."""

    def __init__(self, registry: NovelRegistry, root: Path) -> None:
        self._registry = registry
        self._root = root

    def revision(self, novel: str) -> str | None:
        """Return the checkout HEAD commit, or None outside a git checkout."""
        result = subprocess.run(
            ["git", "-C", str(self._root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else None

    def read(
        self, novel: str, chapter: int, revision: str | None
    ) -> str | None:
        """Return the working tree file, or None when it does not exist."""
        path = self._path(novel, chapter)
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def location(self, novel: str, chapter: int) -> str:
        """Return the file path inside the checkout."""
        return str(self._path(novel, chapter))

    def _path(self, novel: str, chapter: int) -> Path:
        return self._registry.export_destination(novel, chapter, self._root)


class GitHubPublishedSource:
    """Read published chapters from the default branch on GitHub."""

    def __init__(
        self, registry: NovelRegistry, github: GitHubSitePublisher
    ) -> None:
        self._registry = registry
        self._github = github

    def revision(self, novel: str) -> str:
        """Return the default branch head that every read is pinned to."""
        return self._github.head(repository=self._repository(novel))

    def read(
        self, novel: str, chapter: int, revision: str | None
    ) -> str | None:
        """Return the file at the pinned commit, or None when absent."""
        return self._github.read_at(
            repository=self._repository(novel),
            path=self._registry.site_path(novel, chapter),
            ref=revision or self.revision(novel),
        )

    def location(self, novel: str, chapter: int) -> str:
        """Return the repository and path of the chapter."""
        path = self._registry.site_path(novel, chapter)
        return f"{self._repository(novel)}/{path}"

    def _repository(self, novel: str) -> str:
        return self._registry.novel(novel).export.repository
