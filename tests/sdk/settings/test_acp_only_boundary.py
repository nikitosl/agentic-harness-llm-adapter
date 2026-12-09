from __future__ import annotations

import pytest
from pydantic import ValidationError

import openhands.sdk as sdk
import openhands.sdk.agent as agent_module
import openhands.sdk.profiles as profiles_module
from openhands.sdk.profiles import ACPAgentProfile, validate_agent_profile
from openhands.sdk.settings import (
    ACPAgentSettings,
    default_agent_settings,
    export_agent_settings_schema,
    validate_agent_settings,
)


def test_default_agent_settings_use_acp() -> None:
    settings = default_agent_settings()

    assert isinstance(settings, ACPAgentSettings)
    assert settings.agent_kind == "acp"
    assert settings.acp_server == "claude-code"


def test_agent_settings_reject_builtin_openhands_agent() -> None:
    with pytest.raises(ValidationError):
        validate_agent_settings({"agent_kind": "openhands"})


def test_agent_settings_without_discriminator_use_acp() -> None:
    settings = validate_agent_settings({})

    assert isinstance(settings, ACPAgentSettings)


def test_persisted_builtin_settings_migrate_to_acp() -> None:
    settings = validate_agent_settings(
        {
            "schema_version": 10,
            "agent_kind": "openhands",
            "llm": {"model": "legacy-model"},
        },
        persisted=True,
    )

    assert isinstance(settings, ACPAgentSettings)
    assert settings.acp_server == "claude-code"
    assert settings.schema_version == 11
    assert (
        ACPAgentSettings.from_persisted(
            {"schema_version": 10, "agent_kind": "openhands"}
        )
        == settings
    )


def test_versioned_native_settings_cannot_launch():
    with pytest.raises(ValidationError):
        validate_agent_settings({"schema_version": 10, "agent_kind": "openhands"})


def test_exported_settings_schema_contains_only_acp_variant() -> None:
    schema = export_agent_settings_schema()

    assert {section.variant for section in schema.sections} <= {None, "acp"}


def test_agent_profile_rejects_builtin_openhands_agent() -> None:
    with pytest.raises(ValidationError):
        validate_agent_profile({"name": "default", "agent_kind": "openhands"})


def test_agent_profile_without_discriminator_uses_acp() -> None:
    profile = validate_agent_profile({"name": "default"})

    assert isinstance(profile, ACPAgentProfile)
    assert profile.agent_kind == "acp"
    assert profile.acp_server == "claude-code"


def test_builtin_agent_is_not_public() -> None:
    assert "Agent" not in sdk.__all__
    assert "OpenHandsAgentSettings" not in sdk.__all__
    assert "Agent" not in agent_module.__all__
    assert not hasattr(sdk, "Agent")
    assert not hasattr(sdk, "OpenHandsAgentSettings")
    assert not hasattr(agent_module, "Agent")
    assert "OpenHandsAgentProfile" not in profiles_module.__all__
    assert not hasattr(profiles_module, "OpenHandsAgentProfile")
