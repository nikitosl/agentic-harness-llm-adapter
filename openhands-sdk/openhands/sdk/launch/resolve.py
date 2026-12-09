from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from openhands.sdk.launch.errors import (
    AgentLaunchError,
    LaunchStoreError,
    UnresolvedProfileReferences,
)
from openhands.sdk.marketplace import MarketplaceRegistration
from openhands.sdk.mcp.config import MCPServer
from openhands.sdk.profiles.agent_profile import (
    ACPAgentProfile,
    LaunchedAgentProfile,
)
from openhands.sdk.profiles.resolver import (
    ProfileNotFound,
    _build_acp_settings,
    _compute_mcp_filter,
    _select_skills,
)
from openhands.sdk.settings.model import ACPAgentSettings
from openhands.sdk.skills import Skill


if TYPE_CHECKING:
    from openhands.sdk.llm.llm_profile_store import LLMProfileLoader
    from openhands.sdk.utils.cipher import Cipher


class AgentProfileLoader(Protocol):
    def name_for_id(self, profile_id: str | UUID) -> str | None: ...

    def load(self, name: str) -> ACPAgentProfile: ...


@dataclass(frozen=True, kw_only=True)
class LaunchStores:
    """The stores a launch reads, as seen by the process that holds them."""

    llm_profiles: LLMProfileLoader
    mcp_config: Mapping[str, MCPServer]
    skills: Callable[[], Sequence[Skill]]
    # Names of the public catalog tier that `public_skills` filters; None
    # counts every catalog skill as public.
    public_skill_names: Callable[[], Collection[str]] | None = None
    agent_profiles: AgentProfileLoader | None = None
    llm_profile_names: Callable[[], Sequence[str]] | None = None
    cipher: Cipher | None = None
    # Marketplaces an OpenHands profile launch loads auto_load plugins and
    # skills from at conversation start; ACP launches ignore them.
    registered_marketplaces: Sequence[MarketplaceRegistration] = ()


@dataclass(frozen=True)
class ResolvedLaunch:
    """Reference-free agent settings plus the provenance of the launch."""

    settings: ACPAgentSettings
    profile: LaunchedAgentProfile | None = None

    @property
    def allowed_secrets(self) -> frozenset[str] | None:
        if self.profile is None or self.profile.secret_refs is None:
            return None
        return frozenset(self.profile.secret_refs)


AgentProfileSource = UUID | ACPAgentProfile


def resolve(
    source: AgentProfileSource,
    stores: LaunchStores,
    *,
    llm_profile_ref: str | None = None,
) -> ResolvedLaunch:
    """Resolve a stored profile id or a profile into a ``ResolvedLaunch``.

    Every reference is copied into the result, so the runtime that finalizes it
    needs no store. All dangling references are raised together as
    :class:`UnresolvedProfileReferences`; a store that cannot be read raises
    :class:`LaunchStoreError`; an unknown profile id raises ``ProfileNotFound``.
    """
    profile = (
        _load_stored_profile(source, stores) if isinstance(source, UUID) else source
    )
    if llm_profile_ref is not None:
        raise AgentLaunchError(
            "ACP agents select their own model; llm_profile_ref is unsupported"
        )

    mcp_config, _, dangling_mcp = _compute_mcp_filter(
        dict(stores.mcp_config), profile.mcp_server_refs
    )
    catalog = _load_skills(stores)
    if dangling_mcp:
        raise UnresolvedProfileReferences(mcp_server_refs=dangling_mcp)
    try:
        settings = _build_acp_settings(profile, mcp_config, _select_skills(catalog, []))
    except ValueError as exc:
        raise AgentLaunchError(str(exc)) from exc
    return ResolvedLaunch(
        settings=settings,
        profile=LaunchedAgentProfile(
            agent_profile_id=profile.id,
            revision=profile.revision,
            secret_refs=profile.secret_refs,
            integration_refs=profile.integration_refs,
            llm_profile_ref=llm_profile_ref,
        ),
    )


def _load_stored_profile(profile_id: UUID, stores: LaunchStores) -> ACPAgentProfile:
    if stores.agent_profiles is None:
        raise ProfileNotFound(f"Agent profile with id '{profile_id}' not found")
    try:
        name = stores.agent_profiles.name_for_id(profile_id)
        if name is None:
            raise ProfileNotFound(f"Agent profile with id '{profile_id}' not found")
        return stores.agent_profiles.load(name)
    except ProfileNotFound:
        raise
    except FileNotFoundError as exc:
        raise ProfileNotFound(
            f"Agent profile with id '{profile_id}' not found"
        ) from exc
    except TimeoutError as exc:
        raise LaunchStoreError("Agent profile store is busy", retryable=True) from exc
    except (OSError, ValueError) as exc:
        raise LaunchStoreError(f"Could not load agent profile: {exc}") from exc


def _load_skills(stores: LaunchStores) -> list[Skill]:
    try:
        return list(stores.skills())
    except Exception as exc:
        raise LaunchStoreError(f"Skill discovery failed: {exc}") from exc
