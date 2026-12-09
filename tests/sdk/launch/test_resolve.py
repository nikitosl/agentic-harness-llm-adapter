from uuid import uuid4

import pytest

from openhands.sdk.launch import (
    AgentLaunchError,
    LaunchStoreError,
    LaunchStores,
    UnresolvedProfileReferences,
    resolve,
)
from openhands.sdk.mcp.config import MCPServer
from openhands.sdk.profiles.agent_profile import (
    ACPAgentProfile,
    ProfileSandboxSettings,
)
from openhands.sdk.profiles.resolver import ProfileNotFound
from openhands.sdk.settings.model import ACPAgentSettings
from openhands.sdk.skills import Skill
from tests.sdk.launch import fakes


def _profile(**kwargs) -> ACPAgentProfile:
    return ACPAgentProfile(name=kwargs.pop("name", "p"), **kwargs)


def _mcp(*names: str) -> dict[str, MCPServer]:
    return {name: MCPServer(command="echo", args=[name]) for name in names}


def test_a_stored_profile_resolves_with_its_provenance():
    profile = _profile(revision=4, secret_refs=["GITHUB_TOKEN"])

    resolved = resolve(profile.id, fakes.stores(profile))

    assert resolved.profile is not None
    assert resolved.profile.agent_profile_id == profile.id
    assert resolved.profile.revision == 4
    assert resolved.profile.secret_refs == ["GITHUB_TOKEN"]
    assert resolved.allowed_secrets == frozenset({"GITHUB_TOKEN"})


def test_sandbox_metadata_does_not_change_the_resolved_settings():
    plain = _profile(name="plain")
    with_sandbox = _profile(
        name="plain", sandbox=ProfileSandboxSettings(spec_id="image:custom")
    )

    def dump(profile: ACPAgentProfile) -> dict:
        settings = resolve(profile, fakes.stores()).settings.model_dump(mode="json")
        settings["agent_context"].pop("current_datetime")
        return settings

    assert dump(with_sandbox) == dump(plain)


def test_sandbox_grouping_strategy_does_not_change_the_resolved_settings():
    plain = _profile(name="plain")
    grouped = _profile(name="plain", sandbox_grouping_strategy="GROUP_BY_NEWEST")

    def dump(profile: ACPAgentProfile) -> dict:
        settings = resolve(profile, fakes.stores()).settings.model_dump(mode="json")
        settings["agent_context"].pop("current_datetime")
        return settings

    assert dump(grouped) == dump(plain)


def test_an_unknown_profile_id_is_not_found():
    with pytest.raises(ProfileNotFound):
        resolve(uuid4(), fakes.stores())


def test_a_profile_object_resolves_without_being_stored():
    draft = _profile(name="draft")
    stores = fakes.stores()

    resolved = resolve(draft, stores)

    assert resolved.profile is not None
    assert resolved.profile.agent_profile_id == draft.id
    assert stores.agent_profiles is not None
    assert stores.agent_profiles.name_for_id(draft.id) is None


def test_every_dangling_reference_is_reported_together():
    profile = ACPAgentProfile(
        name="p",
        mcp_server_refs=["present", "missing-mcp"],
    )

    with pytest.raises(UnresolvedProfileReferences) as exc_info:
        resolve(profile, fakes.stores(mcp=_mcp("present")))

    detail = exc_info.value.to_detail()
    assert detail["code"] == "unresolved_profile_references"
    assert detail["dangling_mcp_server_refs"] == ["missing-mcp"]


def test_an_llm_override_for_an_acp_profile_is_rejected():
    with pytest.raises(AgentLaunchError, match="ACP"):
        resolve(ACPAgentProfile(name="a"), fakes.stores(), llm_profile_ref="fast")


@pytest.mark.parametrize(
    ("refs", "expected"),
    [(None, ["a", "b"]), ([], []), (["b"], ["b"])],
)
def test_mcp_server_refs_filter_the_user_servers(refs, expected):
    resolved = resolve(_profile(mcp_server_refs=refs), fakes.stores(mcp=_mcp("a", "b")))

    assert list(resolved.settings.mcp_config) == expected


def test_an_acp_profile_gets_the_whole_catalog_whatever_the_runtime():
    catalog = [Skill(name="alpha", content="a")]

    resolved = resolve(ACPAgentProfile(name="a"), fakes.stores(skills=catalog))

    assert isinstance(resolved.settings, ACPAgentSettings)
    context = resolved.settings.agent_context
    assert context is not None
    assert [s.name for s in context.skills] == ["alpha"]
    assert context.current_datetime is None
    assert context.load_project_skills is False


def test_a_failing_skill_discovery_is_a_store_error():
    base = fakes.stores()

    def broken() -> list[Skill]:
        raise RuntimeError("clone failed")

    stores = LaunchStores(llm_profiles=base.llm_profiles, mcp_config={}, skills=broken)
    with pytest.raises(LaunchStoreError, match="clone failed"):
        resolve(_profile(), stores)


def test_a_custom_acp_profile_without_a_command_is_rejected():
    with pytest.raises(AgentLaunchError, match="acp_command"):
        resolve(ACPAgentProfile(name="a", acp_server="custom"), fakes.stores())
