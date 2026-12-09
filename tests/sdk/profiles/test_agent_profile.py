from __future__ import annotations

import pytest
from pydantic import ValidationError

from openhands.sdk.profiles import (
    ACPAgentProfile,
    AgentProfileInfo,
    AgentProfileListResponse,
    AgentProfileStore,
    validate_agent_profile,
)


def test_acp_profile_round_trips() -> None:
    profile = ACPAgentProfile(
        name="codex",
        acp_server="codex",
        acp_model="gpt-5.5",
        acp_args=["--foo"],
        mcp_server_refs=["github"],
    )

    assert validate_agent_profile(profile.model_dump(mode="json")) == profile


def test_minimal_profile_defaults_to_claude_code() -> None:
    profile = validate_agent_profile({"name": "default"})

    assert profile.agent_kind == "acp"
    assert profile.acp_server == "claude-code"


@pytest.mark.parametrize("field", ["llm_profile_ref", "persona", "tools"])
def test_acp_profile_rejects_builtin_agent_fields(field: str) -> None:
    with pytest.raises(ValidationError):
        validate_agent_profile({"name": "bad", field: "value"})


def test_acp_profile_rejects_unknown_server() -> None:
    with pytest.raises(ValidationError):
        validate_agent_profile({"name": "bad", "acp_server": "unknown"})


def test_profile_store_round_trips_acp(tmp_path) -> None:
    store = AgentProfileStore(tmp_path)
    profile = ACPAgentProfile(name="codex", acp_server="codex")

    store.save(profile)

    assert store.load("codex") == profile
    assert store.name_for_id(profile.id) == "codex"


def test_profile_summary_contract_accepts_acp() -> None:
    info = AgentProfileInfo(name="codex", agent_kind="acp")
    response = AgentProfileListResponse(profiles=[info])

    assert response.profiles[0].agent_kind == "acp"
    assert response.profiles[0].llm_profile_ref is None
