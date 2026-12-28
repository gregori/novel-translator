"""Register a series in the publication site's title collection."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from pathlib import PurePosixPath
from typing import Protocol

import yaml

from novel_translator.domain.errors import ValidationError
from novel_translator.infrastructure.catalog import NovelRegistry


@dataclass(frozen=True, slots=True)
class SiteTitleTarget:
    repository: str
    index_path: str
    branch: str


@dataclass(frozen=True, slots=True)
class SiteTitleStatus:
    registered: bool = False
    pull_request_url: str | None = None


class SiteTitlePublisher(Protocol):
    def title_status(self, target: SiteTitleTarget) -> SiteTitleStatus: ...

    def register_title(
        self, target: SiteTitleTarget, files: dict[str, bytes], title: str
    ) -> SiteTitleStatus: ...


@dataclass(frozen=True, slots=True)
class SiteTitleDetails:
    title: str
    author: str
    categories: str
    synopsis: str
    credits: str


_COVER_TYPES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"))
MAX_COVER_BYTES = 2_000_000


def _required(value: str, label: str, limit: int) -> str:
    value = value.strip()
    if not value or len(value) > limit or "\0" in value:
        raise ValidationError(
            f"{label} must be between 1 and {limit} characters."
        )
    return value


def _cover(title: str, image: bytes | None) -> tuple[str, bytes]:
    if image is None:
        label = escape(title)
        return "cover.svg", (
            '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="440" '
            'viewBox="0 0 320 440">'
            f"<title>{label}</title>"
            '<rect width="320" height="440" fill="#263e36"/>'
            '<rect x="16" y="16" width="288" height="408" fill="none" '
            'stroke="#d3b67b" stroke-width="2"/>'
            '<path d="M112 165q24-8 48 4q24-12 48-4v66q-24-4-48 8q-24-12-48-8z'
            'M160 169v70" fill="none" stroke="#d3b67b" stroke-width="2"/>'
            '<text x="160" y="310" text-anchor="middle" '
            'font-family="Georgia, serif" font-size="18" fill="#ffefce">'
            "Forgotten Translations</text></svg>\n"
        ).encode()
    if len(image) > MAX_COVER_BYTES:
        raise ValidationError("The cover must be at most 2 MB.")
    for signature, extension in _COVER_TYPES:
        if image.startswith(signature):
            return f"cover.{extension}", image
    raise ValidationError("Upload a PNG or JPEG cover.")


class RegisterSiteTitle:
    """Publish confirmed metadata to the site configured in the catalog."""

    def __init__(
        self, registry: NovelRegistry, publisher: SiteTitlePublisher
    ) -> None:
        self._registry = registry
        self._publisher = publisher

    def _target(self, novel: str) -> SiteTitleTarget:
        export = self._registry.novel(novel).export
        directory = PurePosixPath(export.directory.as_posix())
        if directory.parts[:-1] != ("src", "content", "titles"):
            raise ValidationError(
                "Site registration requires an export directory under "
                "src/content/titles/."
            )
        slug = directory.name
        if not slug.isascii() or any(
            not part.isalnum() or part.lower() != part
            for part in slug.split("-")
        ):
            raise ValidationError(
                "The publication directory must use a lowercase title slug."
            )
        return SiteTitleTarget(
            export.repository,
            str(directory / "index.md"),
            f"novel-translator/title-{slug}",
        )

    def status(self, novel: str) -> SiteTitleStatus:
        return self._publisher.title_status(self._target(novel))

    def execute(
        self, novel: str, details: SiteTitleDetails, cover: bytes | None
    ) -> SiteTitleStatus:
        target = self._target(novel)
        status = self._publisher.title_status(target)
        if status.registered or status.pull_request_url:
            return status
        title = _required(details.title, "Title", 200)
        author = _required(details.author, "Author", 200)
        synopsis = _required(details.synopsis, "Synopsis", 4_000)
        credits = _required(details.credits, "Credits", 2_000)
        categories = list(
            dict.fromkeys(
                part.strip()
                for part in details.categories.split(",")
                if part.strip()
            )
        )
        if len(categories) > 12 or any(
            len(category) > 80 for category in categories
        ):
            raise ValidationError(
                "Use at most 12 categories of up to 80 characters each."
            )
        filename, cover_content = _cover(title, cover)
        frontmatter = yaml.safe_dump(
            {
                "title": title,
                "originalAuthor": author,
                "categories": categories,
                "status": "ongoing",
                "synopsis": synopsis,
                "coverImage": f"./{filename}",
                "credits": credits,
            },
            allow_unicode=True,
            sort_keys=False,
        )
        cover_path = str(PurePosixPath(target.index_path).with_name(filename))
        return self._publisher.register_title(
            target,
            {
                target.index_path: f"---\n{frontmatter}---\n".encode(),
                cover_path: cover_content,
            },
            title,
        )
