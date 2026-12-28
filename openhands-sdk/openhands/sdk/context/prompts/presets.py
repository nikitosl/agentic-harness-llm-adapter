"""The :class:`PromptRegistry` composition used for the agent's context block.

``create_registry()`` registers the dynamic-tier sections (repo skills, memory,
available skills, custom suffix, secrets, datetime) that an ACP agent receives
as its per-conversation context.
"""

from typing import Final

from openhands.sdk.context.prompts.registry import PromptRegistry
from openhands.sdk.context.prompts.section import PromptSection
from openhands.sdk.context.prompts.sections.dynamic import (
    AvailableSkillsSection,
    CustomSecretsSection,
    CustomSuffixSection,
    DateTimeSection,
    MemoryContextSection,
    RepoContextSection,
)


__all__ = ["create_registry"]


_DYNAMIC_SECTIONS: Final[tuple[PromptSection, ...]] = (
    RepoContextSection(),  # guard: gated repo skills present
    MemoryContextSection(),  # guard: resolved memory present
    AvailableSkillsSection(),  # guard: available_skills_prompt
    CustomSuffixSection(),  # guard: system_message_suffix
    CustomSecretsSection(),  # guard: secret_infos present
    # DateTimeSection is intentionally last: it is the only per-conversation
    # volatile value, so the stable dynamic content stays a cache-friendly prefix.
    DateTimeSection(),
)


def create_registry() -> PromptRegistry:
    """Build the section registry. Sections are stateless, so the sequence is
    reused across calls."""
    r = PromptRegistry()
    for section in _DYNAMIC_SECTIONS:
        r.register(section)
    return r
