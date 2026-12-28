"""Typed core for the system-prompt section registry.

Pure data types -- no I/O -- so they unit-test in isolation.
"""

from enum import StrEnum
from typing import NamedTuple, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


__all__ = [
    "CacheTier",
    "PromptBlocks",
    "PromptContext",
    "PromptSection",
    "SecretInfo",
]


class CacheTier(StrEnum):
    """Block a section renders into; maps 1:1 onto ``SystemPromptEvent``'s two
    content blocks. ``STATIC`` is cache-stable across conversations, ``DYNAMIC``
    is per-conversation."""

    STATIC = "static"
    DYNAMIC = "dynamic"


class SecretInfo(NamedTuple):
    """One advertised secret entry, consumed by ``CustomSecretsSection``.

    ``scope`` groups secrets when rendering (the SDK attaches no meaning to the
    value); ``scope_description`` is shown once above the group. Both default
    to ``None`` to preserve the legacy flat rendering when no secret carries a
    scope.
    """

    name: str
    description: str | None = None
    scope: str | None = None
    scope_description: str | None = None


class PromptContext(BaseModel):
    """Frozen snapshot of the per-conversation signals that shape the context
    block."""

    model_config = ConfigDict(frozen=True)

    now: str | None = None
    # Resolved dynamic-tier data (skills gated + secrets merged before assembly),
    # consumed by the dynamic sections. ``repo_skills`` is (name, content) pairs;
    # ``secret_infos`` carries name, description, scope, and scope_description.
    repo_skills: tuple[tuple[str, str], ...] = Field(default_factory=tuple)
    available_skills_prompt: str | None = None
    custom_suffix: str | None = None
    memory_context: str | None = None
    secret_infos: tuple[SecretInfo, ...] = Field(default_factory=tuple)


@runtime_checkable
class PromptSection(Protocol):
    """One pure unit of system-prompt text -- a guarded block that contributes
    text only when it applies.

    Assembled in two steps against the frozen :class:`PromptContext`:
    :meth:`guard` decides whether the section applies (if ``False`` it is
    skipped and :meth:`render` never runs), then :meth:`render` produces the
    text. The split is intentional -- ``guard`` returning ``False`` means "not
    applicable here" (e.g. security policy disabled), while ``render`` returning
    ``None`` means "applicable, but nothing to add right now" (e.g. no skills
    present).

    Both must be pure -- read-only on ``ctx``, no I/O -- so sections are
    testable in isolation. ``name`` is the registry's unique key for
    dedup/override; ``cache_tier`` selects the static or dynamic block.
    """

    @property
    def name(self) -> str: ...

    @property
    def cache_tier(self) -> CacheTier: ...

    def guard(self, ctx: PromptContext) -> bool:
        """Return ``True`` if this section applies to ``ctx``."""
        ...

    def render(self, ctx: PromptContext) -> str | None:
        """Return the section's text, or ``None``/blank to contribute nothing."""
        ...


class PromptBlocks(NamedTuple):
    """The two content blocks a registry assembles.

    Maps 1:1 onto ``SystemPromptEvent``: ``static`` becomes the cache-stable
    ``system_prompt`` block and ``dynamic`` the optional ``dynamic_context``
    (``None`` when no dynamic section produced output). It is a tuple, so it
    still unpacks as ``static, dynamic = registry.build(ctx)``.
    """

    static: str
    dynamic: str | None = None
