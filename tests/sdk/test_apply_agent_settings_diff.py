"""Merge patches for active ACP settings and preserved legacy MCP catalogs."""

import pytest
from pydantic import SecretStr

from openhands.sdk.settings import ACPAgentSettings, apply_agent_settings_diff


def _server(name: str) -> dict:
    return {
        "transport": "http",
        "url": f"https://{name}.invalid/mcp",
        "headers": {"X-Api-Key": f"{name}-key"},
        "auth": {"strategy": "bearer", "value": f"{name}-token"},
    }


def _plain_catalog(settings: ACPAgentSettings) -> dict:
    dumped = settings.model_dump(mode="json", context={"expose_secrets": True})
    return dumped["mcp_config"]


def _legacy_catalog_patch() -> tuple[dict, dict]:
    """Return a non-empty base of the other variant and a switch to ``target``."""
    catalog = {"keep": _server("keep"), "other": _server("other")}
    return ({"agent_kind": "openhands", "mcp_config": catalog}, {"agent_kind": "acp"})


def test_switch_preserves_mcp_catalog_with_credentials() -> None:
    base, diff = _legacy_catalog_patch()

    result = apply_agent_settings_diff(base, diff)

    assert result.agent_kind == "acp"
    catalog = _plain_catalog(result)
    assert set(catalog) == {"keep", "other"}
    assert catalog["keep"]["url"] == "https://keep.invalid/mcp"
    assert catalog["keep"]["headers"] == {"X-Api-Key": "keep-key"}
    assert catalog["keep"]["auth"]["value"] == "keep-token"


def test_switch_null_mcp_config_deletes_catalog() -> None:
    base, diff = _legacy_catalog_patch()

    result = apply_agent_settings_diff(base, {**diff, "mcp_config": None})

    assert result.mcp_config == {}


def test_switch_null_server_entry_deletes_only_that_server() -> None:
    base, diff = _legacy_catalog_patch()

    result = apply_agent_settings_diff(base, {**diff, "mcp_config": {"other": None}})

    assert set(result.mcp_config) == {"keep"}


def test_switch_sparse_server_patch_keeps_rest_of_server() -> None:
    base, diff = _legacy_catalog_patch()

    result = apply_agent_settings_diff(
        base, {**diff, "mcp_config": {"keep": {"enabled": False}}}
    )

    catalog = _plain_catalog(result)
    assert set(catalog) == {"keep", "other"}
    assert catalog["keep"]["enabled"] is False
    assert catalog["keep"]["url"] == "https://keep.invalid/mcp"
    assert catalog["keep"]["headers"] == {"X-Api-Key": "keep-key"}
    assert catalog["keep"]["auth"]["value"] == "keep-token"


def test_switch_new_server_merges_into_catalog() -> None:
    base, diff = _legacy_catalog_patch()

    result = apply_agent_settings_diff(
        base, {**diff, "mcp_config": {"new": _server("new")}}
    )

    assert set(result.mcp_config) == {"keep", "other", "new"}


def test_restated_kind_is_not_a_switch_for_mcp_config() -> None:
    base = {"agent_kind": "acp", "mcp_config": {"keep": _server("keep")}}

    merged = apply_agent_settings_diff(
        base, {"agent_kind": "acp", "mcp_config": {"new": _server("new")}}
    )
    cleared = apply_agent_settings_diff(base, {"mcp_config": None})

    assert set(merged.mcp_config) == {"keep", "new"}
    assert cleared.mcp_config == {}


def test_diff_without_agent_kind_keeps_base_kind() -> None:
    base = {"agent_kind": "acp", "acp_server": "claude-code"}

    result = apply_agent_settings_diff(base, {"acp_model": "claude-opus-4-6"})

    assert isinstance(result, ACPAgentSettings)
    assert result.acp_server == "claude-code"
    assert result.acp_model == "claude-opus-4-6"


def test_none_in_diff_unsets_key_merge_patch() -> None:
    base = {"agent_kind": "acp", "acp_server": "claude-code", "acp_model": "x"}

    result = apply_agent_settings_diff(base, {"acp_model": None})

    assert isinstance(result, ACPAgentSettings)
    assert result.acp_model is None


def test_empty_diff_returns_validated_base() -> None:
    base = {"agent_kind": "acp", "acp_server": "claude-code"}

    for diff in ({}, None):
        result = apply_agent_settings_diff(base, diff)
        assert isinstance(result, ACPAgentSettings)
        assert result.acp_server == "claude-code"


def test_base_instance_keeps_verification_key_during_an_unrelated_patch():
    base = ACPAgentSettings.model_validate(
        {"verification": {"critic_api_key": "sample-key"}}
    )
    result = apply_agent_settings_diff(base, {"acp_model": "new"})
    key = result.verification.critic_api_key
    assert isinstance(key, SecretStr)
    assert key.get_secret_value() == "sample-key"
    assert result.acp_model == "new"


@pytest.mark.parametrize("patch", [{}, {"acp_model": "sonnet"}])
def test_diff_loads_unversioned_persisted_acp_base(patch) -> None:
    result = apply_agent_settings_diff(
        {"agent_kind": "acp", "llm": {"model": "old"}}, patch
    )
    assert isinstance(result, ACPAgentSettings)
    assert result.acp_model == patch.get("acp_model")
    assert "llm" not in result.model_dump()
