"""Build the default :class:`~openhands.sdk.profiles.AgentProfile` from live settings.

The inverse of ``openhands.sdk.launch.resolve``: turns the
current ``AgentSettingsConfig`` into the single profile used by the one-time
migration (lazy on the local agent-server, eager backfill on the cloud one).
"""

from __future__ import annotations

import shlex
from typing import TYPE_CHECKING

from openhands.sdk.profiles.agent_profile import (
    ACPAgentProfile,
)


if TYPE_CHECKING:
    from openhands.sdk.settings import AgentSettingsConfig


# Name of the lazily-seeded default / migration profile and the soft LLM-ref
# fallback (a "default" LLM profile the resolver checks at materialize time).
SEED_PROFILE_NAME = "default"


def build_seed_profile(
    agent_settings: AgentSettingsConfig,
    active_llm_profile: str | None,
    *,
    name: str = SEED_PROFILE_NAME,
) -> ACPAgentProfile:
    """Build an ACP profile from the current ACP settings."""
    del active_llm_profile
    return ACPAgentProfile(
        name=name,
        acp_server=agent_settings.acp_server,
        acp_model=agent_settings.acp_model,
        acp_effort=agent_settings.acp_effort,
        acp_ultracode=agent_settings.acp_ultracode,
        acp_session_mode=agent_settings.acp_session_mode,
        acp_prompt_timeout=agent_settings.acp_prompt_timeout,
        acp_startup_timeout=agent_settings.acp_startup_timeout,
        acp_command=(
            shlex.join(agent_settings.acp_command)
            if agent_settings.acp_command
            else None
        ),
        acp_args=list(agent_settings.acp_args) or None,
        mcp_server_refs=None,
    )
