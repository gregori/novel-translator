"""Edit a registered novel's translation defaults."""

from __future__ import annotations

from dataclasses import dataclass

from novel_translator.domain.errors import ValidationError
from novel_translator.infrastructure.catalog import (
    NovelRegistry,
    TranslationConfig,
)


@dataclass(frozen=True, slots=True)
class NovelSettings:
    """Editable catalog fields of one novel."""

    novel_id: str
    title: str
    provider: str
    model: str
    default_volume: int | None
    kakuyomu_episode_root: str | None
    syosetu_episode_root: str | None = None


class ReadNovelSettings:
    """Read one novel's editable settings from the live catalog."""

    def __init__(self, registry: NovelRegistry) -> None:
        self._registry = registry

    def execute(self, novel_id: str) -> NovelSettings:
        """Return the current settings of a registered novel."""
        config = self._registry.reload().novel(novel_id)
        return NovelSettings(
            novel_id=novel_id,
            title=config.title,
            provider=config.translation.provider,
            model=config.translation.model,
            default_volume=config.translation.default_volume,
            kakuyomu_episode_root=config.kakuyomu_episode_root,
            syosetu_episode_root=config.syosetu_episode_root,
        )


class UpdateNovelSettings:
    """Validate and persist one novel's editable settings."""

    def __init__(self, registry: NovelRegistry) -> None:
        self._registry = registry

    def execute(self, settings: NovelSettings) -> NovelSettings:
        """Rewrite the catalog entry and return the persisted settings."""
        registry = self._registry.reload()
        registry.novel(settings.novel_id)
        try:
            translation = TranslationConfig(
                provider=settings.provider.strip(),
                model=settings.model.strip(),
                default_volume=settings.default_volume,
            )
        except ValueError as error:
            raise ValidationError(
                "Provider and model are required; volume must be positive."
            ) from error
        registry.update_settings(
            settings.novel_id,
            translation,
            settings.kakuyomu_episode_root,
            settings.syosetu_episode_root,
        )
        return ReadNovelSettings(registry).execute(settings.novel_id)
