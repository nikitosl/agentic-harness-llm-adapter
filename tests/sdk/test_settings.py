import json
import shutil
import warnings
from typing import Any

import pytest
from deprecation import DeprecatedWarning
from pydantic import SecretStr, ValidationError

from openhands.agent_server.models import StartConversationRequest
from openhands.sdk import (
    LLM,
    ACPAgentSettings,
    AgentContext,
    ConversationSettings,
    SettingProminence,
    export_agent_settings_schema,
    validate_agent_settings,
)
from openhands.sdk.agent.acp_agent import ACP_SENTINEL_USAGE_ID, ACPAgent
from openhands.sdk.context.condenser import LLMSummarizingCondenser
from openhands.sdk.mcp.config import MCPServer, coerce_mcp_config, dump_mcp_config
from openhands.sdk.secret import StaticSecret
from openhands.sdk.security.confirmation_policy import AlwaysConfirm
from openhands.sdk.settings import (
    AGENT_SETTINGS_SCHEMA_VERSION,
    CondenserSettings,
    LLMSummarizingCondenserSettings,
    NoOpCondenserSettings,
    VerificationSettings,
)
from openhands.sdk.settings.model import (
    ACPServerKind,
    _condenser_settings_discriminator,
    _migrate_agent_settings_payload,
)
from openhands.sdk.workspace import LocalWorkspace
from tests.fixtures.agents import FixtureAgent


# Fields on LLM that have ``exclude=True`` and should not appear in the schema.
_LLM_EXCLUDED_FIELDS = {name for name, fi in LLM.model_fields.items() if fi.exclude}


# ---------------------------------------------------------------------------
# Schema export — per-variant
# ---------------------------------------------------------------------------


def test_acp_agent_settings_export_schema_has_acp_section() -> None:
    schema = ACPAgentSettings.export_schema()
    assert schema.model_name == "ACPAgentSettings"

    section_keys = [section.key for section in schema.sections]
    assert "acp" in section_keys
    assert "llm" not in section_keys
    assert "verification" not in section_keys

    sections = {s.key: s for s in schema.sections}
    acp_fields = {f.key: f for f in sections["acp"].fields}
    assert set(acp_fields) == {
        "acp_server",
        "acp_command",
        "acp_args",
        "acp_model",
        "acp_effort",
        "acp_ultracode",
        "acp_session_mode",
        "acp_prompt_timeout",
        "acp_startup_timeout",
    }
    # Server picker + model are both critical — users pick server then
    # model. Raw command is a minor override for power users.
    assert acp_fields["acp_server"].prominence is SettingProminence.CRITICAL
    assert acp_fields["acp_model"].prominence is SettingProminence.CRITICAL
    assert acp_fields["acp_command"].prominence is SettingProminence.MINOR

    # mcp_config is exposed as a single object field (matching the OpenHands
    # variant) rather than being expanded into nested per-server fields. The
    # servers are forwarded to the ACP subprocess at session creation.
    general_fields = {f.key: f for f in sections["general"].fields}
    assert "mcp_config" in general_fields
    assert general_fields["mcp_config"].prominence is SettingProminence.MINOR


def test_conversation_settings_export_schema_groups_sections() -> None:
    schema = ConversationSettings.export_schema()

    assert schema.model_name == "ConversationSettings"
    section_keys = [section.key for section in schema.sections]
    assert section_keys == ["general", "verification", "runtime"]

    sections = {s.key: s for s in schema.sections}
    general_fields = {f.key: f for f in sections["general"].fields}
    assert set(general_fields) == {"max_iterations"}
    assert general_fields["max_iterations"].default == 500
    assert general_fields["max_iterations"].prominence is SettingProminence.MAJOR

    verification_fields = {f.key: f for f in sections["verification"].fields}
    assert set(verification_fields) == {
        "confirmation_mode",
        "security_analyzer",
    }
    assert verification_fields["confirmation_mode"].default is False
    assert (
        verification_fields["confirmation_mode"].prominence
        is SettingProminence.CRITICAL
    )
    assert verification_fields["security_analyzer"].default == "llm"
    assert verification_fields["security_analyzer"].choices[0].value == "llm"
    assert verification_fields["security_analyzer"].depends_on == ["confirmation_mode"]

    runtime_fields = {f.key: f for f in sections["runtime"].fields}
    assert [c.value for c in runtime_fields["default_runtime"].choices] == [
        "local",
        "worktree",
        "docker",
    ]
    assert runtime_fields["default_runtime"].default == "local"
    # Each runtime's options show only while that runtime is the default.
    assert {key: f.depends_on for key, f in runtime_fields.items()} == {
        "default_runtime": [],
        "worktree_base": ["default_runtime=worktree"],
        "worktree_base_ref": ["default_runtime=worktree", "worktree_base=ref"],
        "worktree_branch_prefix": ["default_runtime=worktree"],
        "container_memory": ["default_runtime=docker"],
        "container_cpus": ["default_runtime=docker"],
        "container_browser": ["default_runtime=docker"],
    }
    assert [c.value for c in runtime_fields["worktree_base"].choices] == [
        "default_branch",
        "head",
        "ref",
    ]
    assert runtime_fields["worktree_branch_prefix"].default == "openhands/"
    assert runtime_fields["container_browser"].default is True
    # One tier: the page has a few fields, none worth hiding behind "All".
    assert {f.prominence for f in runtime_fields.values()} == {SettingProminence.MAJOR}


def test_runtime_settings_stay_out_of_create_request() -> None:
    # They are Canvas launcher defaults; create_request() callers such as the
    # OpenAI gateway start in-process and must keep running locally.
    settings = ConversationSettings(
        default_runtime="worktree",
        worktree_base="head",
        container_memory="4g",
    )

    request = settings.create_request(
        StartConversationRequest,
        agent=FixtureAgent(llm=LLM(model="test-model", usage_id="test-llm"), tools=[]),
        workspace=LocalWorkspace(working_dir="/tmp"),
    )

    assert request.worktree is False
    assert request.conversation_runtime is None
    assert request.worktree_options is None
    assert request.container is None


@pytest.mark.parametrize(
    "values",
    [
        # "Other ref" needs the ref itself.
        {"worktree_base": "ref"},
        # git would read a leading "-" as an option.
        {"worktree_base": "ref", "worktree_base_ref": "--orphan"},
        {"worktree_branch_prefix": "-b"},
    ],
)
def test_unusable_worktree_settings_are_refused(values: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        ConversationSettings.model_validate(values)


@pytest.mark.parametrize(
    ("field", "value", "valid"),
    [
        ("container_memory", "512m", True),
        ("container_memory", "4 GB", True),
        ("container_memory", "2GiB", True),
        # `docker run --memory` refuses these, so every start would fail.
        ("container_memory", "lots", False),
        ("container_memory", "", False),
        ("container_cpus", 0.01, True),
        ("container_cpus", 0.001, False),
    ],
)
def test_container_limits_are_checked_when_saved(
    field: str, value: str | float, valid: bool
) -> None:
    if valid:
        ConversationSettings.model_validate({field: value})
    else:
        with pytest.raises(ValidationError):
            ConversationSettings.model_validate({field: value})


def test_conversation_settings_validates_observability_metadata() -> None:
    settings = ConversationSettings(observability_metadata={"repo": "OpenHands/sdk"})
    assert settings.observability_metadata == {"repo": "OpenHands/sdk"}

    with pytest.raises(ValidationError):
        ConversationSettings(observability_metadata={"": "missing-key"})

    with pytest.raises(ValidationError):
        ConversationSettings(observability_metadata=[])  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        ConversationSettings(observability_tags=[1, 2])  # type: ignore[list-item]


def test_conversation_settings_model_dump_roundtrip() -> None:
    settings = ConversationSettings(
        max_iterations=42,
        confirmation_mode=True,
        security_analyzer="none",
    )

    restored = ConversationSettings.model_validate(settings.model_dump(mode="json"))

    assert restored == settings


def test_conversation_settings_create_request_with_acp_agent() -> None:
    settings = ConversationSettings(
        max_iterations=77,
        confirmation_mode=True,
        security_analyzer="none",
    )
    workspace = LocalWorkspace(working_dir="/tmp")
    agent = ACPAgent(acp_command=["echo", "test"])

    request = settings.create_request(
        StartConversationRequest,
        agent=agent,
        workspace=workspace,
    )

    assert isinstance(request, StartConversationRequest)
    assert request.workspace == workspace
    assert request.max_iterations == 77
    assert isinstance(request.confirmation_policy, AlwaysConfirm)
    assert request.security_analyzer is None


def test_acp_create_request_lifts_context_secrets_into_request_secrets() -> None:
    # End-to-end: provider creds supplied as agent_context.secrets (keyed by
    # the provider's env var name) are lifted into request.secrets by
    # create_request — the channel that lands them in state.secret_registry
    # on the agent-server, from where _start_acp_server injects them into the
    # subprocess env. llm.api_key is no longer read (deprecated, #3632).
    agent = ACPAgentSettings(
        acp_server="claude-code",
        agent_context=AgentContext(
            secrets={
                "ANTHROPIC_API_KEY": StaticSecret(value=SecretStr("sk-provider")),
                "GITHUB_TOKEN": StaticSecret(value=SecretStr("ghp_x")),
            }
        ),
    ).create_agent()

    request = ConversationSettings().create_request(
        StartConversationRequest,
        agent=agent,
        workspace=LocalWorkspace(working_dir="/tmp"),
    )

    assert set(request.secrets) == {"ANTHROPIC_API_KEY", "GITHUB_TOKEN"}
    assert request.secrets["ANTHROPIC_API_KEY"].get_value() == "sk-provider"
    assert request.secrets["GITHUB_TOKEN"].get_value() == "ghp_x"


# ---------------------------------------------------------------------------
# Schema export — combined (discriminated union)
# ---------------------------------------------------------------------------


def test_export_agent_settings_schema_emits_variant_tagged_sections() -> None:
    schema = export_agent_settings_schema()
    assert schema.model_name == "AgentSettings"

    by_keyvariant = {(s.key, s.variant): s for s in schema.sections}

    assert {f.key for f in by_keyvariant[("general", None)].fields} == {"mcp_config"}
    assert all(variant in {None, "acp"} for _, variant in by_keyvariant)

    # ACP-variant sections.
    acp_section = by_keyvariant.get(("acp", "acp"))
    assert acp_section is not None
    acp_keys = {f.key for f in acp_section.fields}
    assert "acp_server" in acp_keys
    assert "acp_command" in acp_keys
    assert "acp_model" in acp_keys

    # acp_server is the critical user-visible field (the command is a
    # minor override).
    server_field = next(f for f in acp_section.fields if f.key == "acp_server")
    assert server_field.prominence is SettingProminence.CRITICAL
    server_choices = {c.value for c in server_field.choices}
    assert server_choices == {
        "claude-code",
        "codex",
        "gemini-cli",
        "antigravity",
        "kimi-code",
        "pi",
        "opencode",
        "custom",
    }

    command_field = next(f for f in acp_section.fields if f.key == "acp_command")
    assert command_field.prominence is SettingProminence.MINOR

    assert ("llm", "acp") not in by_keyvariant


# ---------------------------------------------------------------------------
# Discriminator + validation
# ---------------------------------------------------------------------------


def test_condenser_settings_discriminator_declared_on_base():
    """CondenserSettings base declares condenser_kind.

    The discriminator accesses it directly without getattr.
    """
    base = CondenserSettings(enabled=True)
    assert base.condenser_kind == "llm_summarizing"
    assert _condenser_settings_discriminator(base) == "llm_summarizing"

    summarizing = LLMSummarizingCondenserSettings(enabled=True)
    assert summarizing.condenser_kind == "llm_summarizing"
    assert _condenser_settings_discriminator(summarizing) == "llm_summarizing"

    noop = NoOpCondenserSettings(enabled=True)
    assert noop.condenser_kind == "no_op"
    assert _condenser_settings_discriminator(noop) == "no_op"


def test_validate_agent_settings_dispatches_current_acp_payload() -> None:
    settings = validate_agent_settings(
        {
            "schema_version": 1,
            "agent_kind": "acp",
            "acp_command": ["npx", "-y", "claude-agent-acp"],
            "acp_model": "claude-opus-4-6",
        }
    )

    assert isinstance(settings, ACPAgentSettings)
    # Migrations keep ACP payloads intact while bumping schema_version.
    assert settings.schema_version == AGENT_SETTINGS_SCHEMA_VERSION
    assert settings.acp_command == ["npx", "-y", "claude-agent-acp"]


@pytest.fixture
def acp_llm_deprecated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "openhands.sdk.utils.deprecation._current_version", lambda: "1.51.0"
    )


@pytest.mark.usefixtures("acp_llm_deprecated")
def test_validate_agent_settings_migrates_v6_acp_llm_without_warning() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecatedWarning)
        settings = validate_agent_settings(
            {
                "schema_version": 6,
                "agent_kind": "acp",
                "acp_model": "claude-opus-4-7",
                "llm": {"model": "gpt-5.6", "api_key": "sk-stored"},
            }
        )

    assert isinstance(settings, ACPAgentSettings)
    assert settings.schema_version == AGENT_SETTINGS_SCHEMA_VERSION
    assert "llm" not in settings.model_fields_set


def test_validate_agent_settings_migrates_legacy_mcp_auth_shapes() -> None:
    settings = validate_agent_settings(
        {
            "schema_version": 4,
            "agent_kind": "acp",
            "mcp_config": {
                "mcpServers": {
                    "oauth-top-level": {
                        "url": "https://mcp.oauth.example.com/mcp",
                        "unknown_secret": "drop-me",
                        "auth": "oauth",
                        "authentication": {
                            "type": "oauth",
                            "client_auth_method": "none",
                        },
                        "oauth_credentials": {
                            "mcp-oauth-token": {
                                "https://mcp.oauth.example.com/mcp/tokens": {
                                    "value": {
                                        "access_token": "access-secret",
                                        "refresh_token": "refresh-secret",
                                    }
                                }
                            },
                            "mcp-oauth-client-info": {
                                "https://mcp.oauth.example.com/mcp/client_info": {
                                    "value": {
                                        "client_id": "client-id",
                                        "client_secret": "client-secret",
                                    }
                                }
                            },
                            "mcp-oauth-token-expiry": {
                                "https://mcp.oauth.example.com/mcp/token_expiry": {
                                    "value": {"expires_at": 1234.5},
                                    "expires_at": 9999.0,
                                }
                            },
                        },
                    },
                    "oauth-auth-field": {
                        "url": "https://mcp.auth.example.com/mcp",
                        "auth": {
                            "strategy": "oauth2",
                            "credentials": {
                                "mcp-oauth-token": {
                                    "https://mcp.auth.example.com/mcp/tokens": {
                                        "value": {"access_token": "field-secret"}
                                    }
                                }
                            },
                        },
                    },
                    "fastmcp-fields": {
                        "url": "https://mcp.fields.example.com/mcp",
                        "type": "streamable-http",
                        "description": "Fields server",
                        "icon": "https://example.com/icon.png",
                        "timeout": 10,
                        "sse_read_timeout": 20,
                        "keep_alive": True,
                        "unknown_secret": "drop-me",
                    },
                    "bearer": {
                        "url": "https://mcp.bearer.example.com/mcp",
                        "auth": "bearer-secret",
                    },
                    "api-key": {
                        "url": "https://mcp.api.example.com/mcp",
                        "api_key": "api-secret",
                    },
                    "authorization": {
                        "url": "https://mcp.header.example.com/mcp",
                        "headers": {
                            "Authorization": "Bearer header-secret",
                            "X-Other": "other",
                        },
                    },
                    "sse": {
                        "url": "https://mcp.linear.app/sse",
                        "transport": "sse",
                        "auth": {"strategy": "bearer", "value": "linear-secret"},
                    },
                }
            },
        }
    )

    assert isinstance(settings, ACPAgentSettings)
    assert settings.schema_version == AGENT_SETTINGS_SCHEMA_VERSION
    servers = dump_mcp_config(settings.mcp_config)

    assert servers["oauth-top-level"]["auth"] == {
        "strategy": "oauth2",
        "authentication": {"type": "oauth", "client_auth_method": "none"},
        "state": {
            "tokens": {
                "access_token": "access-secret",
                "refresh_token": "refresh-secret",
            },
            "client_info": {
                "client_id": "client-id",
                "client_secret": "client-secret",
            },
            "token_expires_at": 1234.5,
        },
    }
    assert "oauth_credentials" not in servers["oauth-top-level"]
    assert "authentication" not in servers["oauth-top-level"]
    assert "unknown_secret" not in servers["oauth-top-level"]

    assert servers["fastmcp-fields"] == {
        "url": "https://mcp.fields.example.com/mcp",
        "transport": "streamable-http",
        "description": "Fields server",
        "icon": "https://example.com/icon.png",
        "timeout": 10.0,
        "sse_read_timeout": 20.0,
        "keep_alive": True,
    }

    assert servers["oauth-auth-field"]["auth"] == {
        "strategy": "oauth2",
        "state": {"tokens": {"access_token": "field-secret"}},
    }
    assert servers["bearer"]["auth"] == {
        "strategy": "bearer",
        "value": "bearer-secret",
    }
    assert servers["api-key"]["auth"] == {
        "strategy": "api_key",
        "value": "api-secret",
    }
    assert servers["authorization"]["auth"] == {
        "strategy": "bearer",
        "value": "header-secret",
    }
    assert servers["authorization"]["headers"] == {"X-Other": "other"}
    assert "sse" not in servers
    assert servers["shttp"] == {
        "url": "https://mcp.linear.app/mcp",
        "auth": {"strategy": "bearer", "value": "linear-secret"},
    }


def test_validate_agent_settings_migrates_mcp_type_to_transport() -> None:
    settings = validate_agent_settings(
        {
            "schema_version": 4,
            "agent_kind": "acp",
            "mcp_config": {
                "http": {
                    "url": "https://mcp.example.com/mcp",
                    "type": "streamable-http",
                },
                "shttp-alias": {
                    "url": "https://mcp.alias.example.com/mcp",
                    "type": "shttp",
                },
            },
        }
    )

    assert isinstance(settings, ACPAgentSettings)
    assert settings.schema_version == AGENT_SETTINGS_SCHEMA_VERSION
    assert dump_mcp_config(settings.mcp_config) == {
        "http": {
            "url": "https://mcp.example.com/mcp",
            "transport": "streamable-http",
        },
        "shttp-alias": {
            "url": "https://mcp.alias.example.com/mcp",
            "transport": "http",
        },
    }


def test_configured_mcp_config_reject_unknown_server_fields() -> None:
    with pytest.raises(ValidationError):
        ACPAgentSettings.model_validate(
            {
                "mcp_config": {
                    "server": {
                        "url": "https://mcp.example.com/mcp",
                        "unknown_secret": "not-a-datamodel-field",
                    }
                }
            }
        )


@pytest.mark.parametrize("schema_version", [8, 9])
def test_validate_agent_settings_drops_legacy_mcp_server_without_endpoint(
    schema_version: int,
) -> None:
    settings = validate_agent_settings(
        {
            "schema_version": schema_version,
            "agent_kind": "acp",
            "mcp_config": {
                "good": {"command": "uvx", "args": ["fetch"]},
                "qa-empty": {"enabled": True},
            },
        }
    )

    assert isinstance(settings, ACPAgentSettings)
    assert settings.schema_version == AGENT_SETTINGS_SCHEMA_VERSION
    assert list(settings.mcp_config) == ["good"]


@pytest.mark.parametrize("schema_version", [None, AGENT_SETTINGS_SCHEMA_VERSION])
def test_agent_settings_reject_mcp_server_without_endpoint(
    schema_version: int | None,
) -> None:
    payload: dict = {"agent_kind": "openhands", "mcp_config": {"qa-empty": {}}}
    if schema_version is not None:
        payload["schema_version"] = schema_version
    with pytest.raises(ValidationError, match="require 'command' or 'url'"):
        validate_agent_settings(payload)


def test_current_agent_settings_reject_legacy_mcp_wrapper_without_migration() -> None:
    with pytest.raises(ValidationError):
        validate_agent_settings(
            {
                "schema_version": AGENT_SETTINGS_SCHEMA_VERSION,
                "agent_kind": "openhands",
                "mcp_config": {
                    "mcpServers": {"server": {"url": "https://mcp.example.com/mcp"}}
                },
            }
        )


def test_validate_agent_settings_rejects_newer_schema_version() -> None:
    with pytest.raises(
        ValueError,
        match=f"newer than supported version {AGENT_SETTINGS_SCHEMA_VERSION}",
    ):
        validate_agent_settings(
            {"schema_version": AGENT_SETTINGS_SCHEMA_VERSION + 1, "llm": {"model": "m"}}
        )


def test_acp_agent_settings_from_persisted_returns_acp_subtype() -> None:
    settings = ACPAgentSettings.from_persisted(
        {
            "schema_version": 1,
            "agent_kind": "acp",
            "acp_command": ["echo", "test"],
            "acp_model": "claude-opus-4-6",
        }
    )

    assert type(settings) is ACPAgentSettings
    assert settings.schema_version == AGENT_SETTINGS_SCHEMA_VERSION
    assert settings.acp_command == ["echo", "test"]


def test_agent_settings_from_persisted_decrypts_mcp_secrets() -> None:
    from openhands.sdk.utils.cipher import Cipher

    cipher = Cipher(secret_key="test-encryption-key")
    settings = ACPAgentSettings(
        mcp_config=coerce_mcp_config(
            {
                "github": {
                    "command": "uvx",
                    "args": ["mcp-server-github"],
                    "env": {"GITHUB_TOKEN": "ghp-test-token"},
                    "headers": {"X-API-Token": "tok-test-token"},
                }
            }
        )
    )
    persisted = settings.model_dump(mode="json", context={"cipher": cipher})

    restored = ACPAgentSettings.from_persisted(persisted, context={"cipher": cipher})

    restored_mcp = dump_mcp_config(restored.mcp_config)
    assert restored_mcp["github"]["env"] == {"GITHUB_TOKEN": "ghp-test-token"}
    assert restored_mcp["github"]["headers"] == {"X-API-Token": "tok-test-token"}


def test_agent_settings_from_persisted_rejects_malformed_payload() -> None:
    with pytest.raises(ValidationError):
        ACPAgentSettings.from_persisted(
            {
                "schema_version": AGENT_SETTINGS_SCHEMA_VERSION,
                "agent_kind": "acp",
                "llm": "not-an-llm-settings-payload",
            }
        )


def test_conversation_settings_from_persisted_migrates_v0_payload() -> None:
    settings = ConversationSettings.from_persisted({"max_iterations": 42})

    assert settings.schema_version == 1
    assert settings.max_iterations == 42


def test_conversation_settings_from_persisted_rejects_newer_schema_version() -> None:
    with pytest.raises(ValueError, match="newer than supported version 1"):
        ConversationSettings.from_persisted({"schema_version": 2})


# ---------------------------------------------------------------------------
# create_agent — LLM variant
# ---------------------------------------------------------------------------


_PINNED_WITH_SUB_AGENTS = [
    "terminal",
    "file_editor",
    "task_tracker",
    "browser_tool_set",
    "task_tool_set",
    "switch_llm",
]


def test_unversioned_acp_settings_drop_the_retired_switches() -> None:
    payload = _migrate_agent_settings_payload(
        {"agent_kind": "acp", "acp_server": "claude-code", "enable_sub_agents": True},
        persisted=True,
    )

    assert payload["schema_version"] == AGENT_SETTINGS_SCHEMA_VERSION
    assert "enable_sub_agents" not in payload


def test_unversioned_acp_settings_drop_the_deprecated_llm() -> None:
    payload = _migrate_agent_settings_payload(
        {"agent_kind": "acp", "acp_server": "claude-code", "llm": {"model": "x"}},
        persisted=True,
    )

    assert "llm" not in payload


def test_llm_agent_settings_validates_mcp_config_as_typed_model() -> None:
    settings = ACPAgentSettings.model_validate(
        {"mcp_config": {"fetch": {"command": "uvx", "args": ["mcp-server-fetch"]}}}
    )

    assert isinstance(settings.mcp_config["fetch"], MCPServer)
    assert settings.model_dump()["mcp_config"] == {
        "fetch": {"command": "uvx", "args": ["mcp-server-fetch"], "enabled": True}
    }


def test_llm_create_agent_serializes_typed_mcp_config_compactly() -> None:
    mcp_config = coerce_mcp_config(
        {"fetch": {"command": "uvx", "args": ["mcp-server-fetch"]}}
    )
    settings = ACPAgentSettings(mcp_config=mcp_config)

    agent = settings.create_agent()

    assert dump_mcp_config(agent.mcp_config) == {
        "fetch": {"command": "uvx", "args": ["mcp-server-fetch"]}
    }


def test_disabled_mcp_server_survives_settings_round_trip() -> None:
    """A switched-off server stays off, and keeps its config, across reloads."""
    settings = ACPAgentSettings.model_validate(
        {
            "mcp_config": {
                "fetch": {
                    "command": "uvx",
                    "args": ["mcp-server-fetch"],
                    "enabled": False,
                }
            }
        }
    )

    reloaded = ACPAgentSettings.model_validate(settings.model_dump(mode="json"))

    assert reloaded.mcp_config["fetch"].enabled is False
    assert reloaded.mcp_config["fetch"].command == "uvx"


def test_llm_summarizing_condenser_settings_match_condenser_fields() -> None:
    condenser_fields = set(LLMSummarizingCondenser.model_fields) - {"llm"}
    settings_fields = set(LLMSummarizingCondenserSettings.model_fields) - {
        "enabled",
        "condenser_kind",
    }

    assert settings_fields == condenser_fields


def test_condenser_settings_base_requires_concrete_build_method() -> None:
    with pytest.raises(NotImplementedError):
        CondenserSettings().build_condenser(LLM(model="test-model"))


def test_verification_settings_critic_api_key_roundtrip() -> None:
    """``critic_api_key`` survives dump → validate when secrets are exposed,
    and validates from both plain strings and SecretStr inputs."""
    settings = VerificationSettings(
        critic_enabled=True,
        critic_api_key="plain-string-key",
    )
    assert isinstance(settings.critic_api_key, SecretStr)
    assert settings.critic_api_key.get_secret_value() == "plain-string-key"

    dumped = settings.model_dump(context={"expose_secrets": "plaintext"})
    assert dumped["critic_api_key"] == "plain-string-key"

    restored = VerificationSettings.model_validate(dumped)
    assert isinstance(restored.critic_api_key, SecretStr)
    assert restored.critic_api_key.get_secret_value() == "plain-string-key"

    # Empty strings normalize to None (consistent with LLM.api_key handling).
    empty = VerificationSettings(critic_enabled=True, critic_api_key="")
    assert empty.critic_api_key is None


# ---------------------------------------------------------------------------
# create_agent — ACP variant
# ---------------------------------------------------------------------------


def test_acp_create_agent_uses_server_default_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With ``acp_server`` set but no explicit command, use the built-in default.

    Pin ``shutil.which`` to ``None`` so the ``npx`` default is asserted
    deterministically — on a host where the pinned ``claude-agent-acp`` binary
    is installed, :meth:`resolve_acp_command` would (correctly) rewrite to it.
    """
    monkeypatch.setattr(shutil, "which", lambda _: None)
    settings = ACPAgentSettings(acp_server="claude-code", acp_model="claude-opus-4-6")
    agent = settings.create_agent()
    assert isinstance(agent, ACPAgent)
    assert agent.acp_command == [
        "npx",
        "-y",
        "--prefer-offline",
        "@agentclientprotocol/claude-agent-acp@0.99.1",
    ]
    assert agent.acp_model == "claude-opus-4-6"
    # The authoritative provider key is carried onto the agent.
    assert agent.acp_server == "claude-code"


@pytest.mark.parametrize("ultracode", [True, False, None])
def test_acp_create_agent_carries_ultracode(ultracode: bool | None) -> None:
    settings = ACPAgentSettings(acp_server="claude-code", acp_ultracode=ultracode)
    agent = settings.create_agent()
    assert isinstance(agent, ACPAgent)
    assert agent.acp_ultracode is ultracode


def test_acp_create_agent_carries_provider_key() -> None:
    """``create_agent`` stamps the provider key onto the agent for every choice.

    ``acp_command`` does not reliably reverse-map to a provider, so the key must
    ride the agent (and thus ``ConversationInfo.agent``) for consumers to resolve
    a brand label / model list. Custom carries through verbatim; an agent built
    directly (not from settings) defaults to ``None``; and the key survives a
    serialization round-trip through the ``AgentBase`` discriminated union.
    """
    for server in (
        "claude-code",
        "codex",
        "gemini-cli",
        "kimi-code",
        "pi",
        "opencode",
        "custom",
    ):
        kwargs: dict[str, Any] = {"acp_server": server}
        if server == "custom":
            kwargs["acp_command"] = ["my-acp"]
        agent = ACPAgentSettings(**kwargs).create_agent()
        assert agent.acp_server == server

    assert ACPAgent(acp_command=["x"]).acp_server is None

    agent = ACPAgentSettings(acp_server="gemini-cli").create_agent()
    reloaded = ACPAgent.model_validate_json(agent.model_dump_json())
    assert reloaded.acp_server == "gemini-cli"


def test_acp_resolve_command_for_known_servers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every non-custom choice must map to a runnable default.

    With no pinned binary on ``PATH`` (``shutil.which`` → ``None``), the
    default stays the ``npx`` invocation.
    """
    monkeypatch.setattr(shutil, "which", lambda _: None)
    for server in ("claude-code", "codex", "gemini-cli", "kimi-code", "pi", "opencode"):
        settings = ACPAgentSettings(acp_server=server)
        cmd = settings.resolve_acp_command()
        assert cmd, f"expected default command for {server}, got empty"
        assert cmd[0] == "npx", f"expected npx-based default, got {cmd}"


def test_acp_create_agent_explicit_command_overrides_default() -> None:
    settings = ACPAgentSettings(
        acp_server="claude-code",
        acp_command=["my-local-acp-binary"],
    )
    agent = settings.create_agent()
    assert agent.acp_command == ["my-local-acp-binary"]


def test_acp_custom_server_requires_explicit_command() -> None:
    settings = ACPAgentSettings(acp_server="custom")
    try:
        settings.create_agent()
    except ValueError as e:
        assert "acp_command" in str(e) and "custom" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_acp_create_agent_forwards_isolate_data_dir() -> None:
    """``acp_isolate_data_dir`` propagates from settings to the built agent.

    Off by default, and an explicit True reaches ``ACPAgent`` so a deploying
    application can opt conversations sharing one sandbox into a per-conversation
    CLI data dir (#1019).
    """
    default_agent = ACPAgentSettings(acp_server="codex").create_agent()
    assert default_agent.acp_isolate_data_dir is False

    isolated = ACPAgentSettings(
        acp_server="codex", acp_isolate_data_dir=True
    ).create_agent()
    assert isolated.acp_isolate_data_dir is True


def test_acp_custom_server_with_command_resolves() -> None:
    settings = ACPAgentSettings(
        acp_server="custom",
        acp_command=["bin", "--flag"],
    )
    assert settings.resolve_acp_command() == ["bin", "--flag"]


# ---------------------------------------------------------------------------
# resolve_acp_command() — prefer the pinned, pre-installed CLI binary
#
# The agent-server image pre-installs the ACP CLIs and exposes them as wrappers
# on PATH (claude-agent-acp / codex-acp / gemini). resolve_acp_command rewrites
# the ``npx -y <pkg>`` launch command — the registry default AND the explicit
# acp_command canvas sends — to run the pinned binary directly when it is on
# PATH (reproducible, no runtime npm download), preserving trailing args. When
# the binary is absent (local dev), it falls back to the npx command unchanged.
# ---------------------------------------------------------------------------


def _which_returning(*available: str):
    """Build a ``shutil.which`` stub resolving only the named binaries."""
    paths = {name: f"/usr/local/bin/{name}" for name in available}
    return lambda name: paths.get(name)


@pytest.mark.parametrize(
    ("server", "binary", "expected"),
    [
        ("claude-code", "claude-agent-acp", ["claude-agent-acp"]),
        ("codex", "codex-acp", ["codex-acp"]),
        # gemini's default carries a trailing ``--acp`` that must be preserved.
        ("gemini-cli", "gemini", ["gemini", "--acp"]),
        ("pi", "pi-acp", ["pi-acp"]),
        # opencode's trailing arg is an ``acp`` subcommand, preserved the same
        # way as gemini's ``--acp`` flag.
        ("opencode", "opencode", ["opencode", "acp"]),
    ],
)
def test_acp_resolve_command_rewrites_default_to_pinned_binary(
    monkeypatch: pytest.MonkeyPatch,
    server: ACPServerKind,
    binary: str,
    expected: list[str],
) -> None:
    """(a) Registry default + binary on PATH → run the pinned binary directly."""
    monkeypatch.setattr(shutil, "which", _which_returning(binary))
    settings = ACPAgentSettings(acp_server=server)
    assert settings.resolve_acp_command() == expected


def test_acp_resolve_command_rewrites_explicit_npx_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(b) Explicit ``npx -y <pkg>`` (what canvas sends) + binary on PATH →
    rewritten to the pinned binary, with trailing args preserved."""
    monkeypatch.setattr(shutil, "which", _which_returning("codex-acp"))
    settings = ACPAgentSettings(
        acp_server="codex",
        acp_command=[
            "npx",
            "-y",
            "@agentclientprotocol/codex-acp",
            "--verbose",
        ],
    )
    assert settings.resolve_acp_command() == ["codex-acp", "--verbose"]


def test_acp_resolve_command_rewrites_versioned_npx_to_pinned_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(b') Matching is version-agnostic: an ``npx`` command for the provider's
    package at *any* version (bare, the pinned default, or a drifted pin a client
    sends) rewrites to the pinned binary on PATH — in the image we always stand
    the reviewed binary in for the provider's package."""
    monkeypatch.setattr(shutil, "which", _which_returning("codex-acp"))
    for pkg in (
        "@agentclientprotocol/codex-acp",
        "@agentclientprotocol/codex-acp@1.10.0",
    ):
        settings = ACPAgentSettings(
            acp_server="codex",
            acp_command=["npx", "-y", pkg],
        )
        assert settings.resolve_acp_command() == ["codex-acp"], pkg


def test_acp_resolve_command_keeps_npx_when_binary_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(c) Binary not on PATH (local dev) → the ``npx`` command is unchanged.

    The default is version-pinned, so the native fallback launches the reviewed
    version rather than npm ``latest``.
    """
    monkeypatch.setattr(shutil, "which", lambda _: None)
    settings = ACPAgentSettings(acp_server="codex")
    assert settings.resolve_acp_command() == [
        "npx",
        "-y",
        "--prefer-offline",
        "@agentclientprotocol/codex-acp@2.6.0",
    ]


def test_acp_resolve_command_leaves_custom_binary_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(d) A non-npx / user-supplied command is never rewritten, even when the
    provider's pinned binary is on PATH."""
    monkeypatch.setattr(shutil, "which", _which_returning("codex-acp"))
    settings = ACPAgentSettings(
        acp_server="codex",
        acp_command=["/opt/my-codex", "--flag"],
    )
    assert settings.resolve_acp_command() == ["/opt/my-codex", "--flag"]


def test_acp_resolve_command_leaves_unknown_package_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(d) An ``npx`` command for a *different* package is not rewritten — the
    pinned binary only stands in for the provider's own package."""
    monkeypatch.setattr(shutil, "which", _which_returning("codex-acp"))
    settings = ACPAgentSettings(
        acp_server="codex",
        acp_command=["npx", "-y", "@other/some-acp"],
    )
    assert settings.resolve_acp_command() == ["npx", "-y", "@other/some-acp"]


def test_acp_resolve_command_custom_server_never_rewritten(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``custom`` has no registry entry (hence no pinned binary), so even a
    command that looks exactly like codex's is returned verbatim."""
    monkeypatch.setattr(shutil, "which", _which_returning("codex-acp", "gemini"))
    settings = ACPAgentSettings(
        acp_server="custom",
        acp_command=["npx", "-y", "@agentclientprotocol/codex-acp"],
    )
    assert settings.resolve_acp_command() == [
        "npx",
        "-y",
        "@agentclientprotocol/codex-acp",
    ]


def test_acp_resolve_command_queries_which_with_binary_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The PATH probe uses the provider's ``binary_name``, not the npm package."""
    queried: list[str] = []

    def fake_which(name: str) -> str | None:
        queried.append(name)
        return None

    monkeypatch.setattr(shutil, "which", fake_which)
    ACPAgentSettings(acp_server="gemini-cli").resolve_acp_command()
    assert queried == ["gemini"]

    queried.clear()
    ACPAgentSettings(acp_server="kimi-code").resolve_acp_command()
    assert queried == ["kimi"]


def test_acp_create_agent_uses_pinned_binary_when_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end: create_agent() bakes the rewritten command into the agent."""
    monkeypatch.setattr(shutil, "which", _which_returning("codex-acp"))
    agent = ACPAgentSettings(acp_server="codex").create_agent()
    assert agent.acp_command == ["codex-acp"]


def test_acp_create_agent_pinned_binary_preserves_subcommand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rewrite keeps trailing args (``acp`` subcommand) after the binary."""
    monkeypatch.setattr(shutil, "which", _which_returning("kimi"))
    agent = ACPAgentSettings(acp_server="kimi-code").create_agent()
    assert agent.acp_command == ["kimi", "acp"]


def test_acp_api_key_env_var_maps_known_servers() -> None:
    assert (
        ACPAgentSettings(acp_server="claude-code").api_key_env_var
        == "ANTHROPIC_API_KEY"
    )
    assert ACPAgentSettings(acp_server="codex").api_key_env_var == "OPENAI_API_KEY"
    assert ACPAgentSettings(acp_server="gemini-cli").api_key_env_var == "GEMINI_API_KEY"
    # Kimi has no env-var API key; the credential is config.toml.
    assert ACPAgentSettings(acp_server="kimi-code").api_key_env_var is None
    # pi is multi-provider but reads a plain provider key out of the process
    # env; ANTHROPIC_API_KEY is the channel the registry provisions for it.
    assert ACPAgentSettings(acp_server="pi").api_key_env_var == "ANTHROPIC_API_KEY"
    assert (
        ACPAgentSettings(acp_server="custom", acp_command=["x"]).api_key_env_var is None
    )


def test_acp_create_agent_ignores_llm_credentials() -> None:
    # llm.api_key/base_url are never read: an LLM-profile base_url would leak
    # into the subprocess and silently re-route its API calls (#3632). Provider
    # credentials ride the conversation secrets channel keyed by the provider's
    # env var name; the caller's secrets pass through untouched.
    context = AgentContext(secrets={"GITHUB_TOKEN": "ghp_test"})
    settings = ACPAgentSettings.from_persisted(
        dict(
            agent_kind="acp",
            acp_server="codex",
            llm=LLM(
                model="gpt-5.4",
                api_key=SecretStr("sk-openai"),
                base_url="https://llm-proxy.example.com",
            ),
            agent_context=context,
        )
    )

    agent = settings.create_agent()

    # The caller's secrets pass through untouched; no provider creds appear.
    assert agent.agent_context is not None
    assert dict(agent.agent_context.secrets or {}) == {"GITHUB_TOKEN": "ghp_test"}


def test_acp_create_agent_ignores_credentials_without_context() -> None:
    # No caller agent_context: nothing is synthesized for the ignored creds —
    # the context stays None.
    settings = ACPAgentSettings.from_persisted(
        dict(
            agent_kind="acp",
            acp_server="claude-code",
            llm=LLM(model="claude-opus-4-6", api_key=SecretStr("sk-ui-key")),
        )
    )

    agent = settings.create_agent()

    assert agent.agent_context is None


@pytest.mark.parametrize(
    ("acp_model", "expected_model"),
    [(None, "acp-managed"), ("claude-opus-4-7", "claude-opus-4-7")],
)
def test_acp_create_agent_keeps_acp_managed_llm(
    acp_model: str | None, expected_model: str
) -> None:
    agent = ACPAgentSettings(acp_model=acp_model).create_agent()

    assert agent.llm.usage_id == ACP_SENTINEL_USAGE_ID
    assert agent.llm.model == expected_model


def test_acp_settings_llm_is_removed() -> None:
    with pytest.raises(ValidationError, match="ACPAgentSettings.llm was removed"):
        ACPAgentSettings.model_validate({"llm": {"model": "gpt-5.6"}})
    with pytest.raises(AttributeError):
        _ = getattr(ACPAgentSettings(), "llm")


@pytest.mark.usefixtures("acp_llm_deprecated")
def test_acp_settings_without_llm_do_not_warn() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecatedWarning)
        ACPAgentSettings(acp_model="sonnet").create_agent()


def test_acp_create_agent_passes_caller_context_through() -> None:
    # Secrets supplied via agent_context reach the agent unchanged; they are
    # seeded into state.secret_registry at conversation init (the canonical
    # channel), not rewritten here.
    context = AgentContext(secrets={"ANTHROPIC_API_KEY": "sk-direct"})
    settings = ACPAgentSettings(acp_server="claude-code", agent_context=context)

    agent = settings.create_agent()

    assert agent.agent_context is context


# ---------------------------------------------------------------------------
# ConversationSettings.create_request — dispatches on variant
# ---------------------------------------------------------------------------


def test_conversation_settings_create_request_with_acp_agent_variant() -> None:
    settings = ConversationSettings(
        max_iterations=77,
        confirmation_mode=True,
        security_analyzer="none",
    )
    workspace = LocalWorkspace(working_dir="/tmp")
    agent = ACPAgentSettings(acp_command=["echo", "test"]).create_agent()

    request = settings.create_request(
        StartConversationRequest,
        agent=agent,
        workspace=workspace,
    )

    assert isinstance(request, StartConversationRequest)
    assert request.workspace == workspace
    assert request.max_iterations == 77
    assert isinstance(request.confirmation_policy, AlwaysConfirm)
    assert request.security_analyzer is None


# ---------------------------------------------------------------------------
# Secret redaction in settings serialization
# ---------------------------------------------------------------------------


def test_mcp_config_encrypts_env_and_headers_with_cipher() -> None:
    """When a cipher is in the serialization context (the on-disk persistence
    path), MCP ``env`` / ``headers`` values must be encrypted per-value with
    that cipher — the same way other secret fields are persisted.

    Round-tripping through ``model_validate`` with the same cipher must
    recover the original plaintext values.
    """
    from openhands.sdk.utils.cipher import Cipher

    mcp_config = coerce_mcp_config(
        {
            "github": {
                "command": "uvx",
                "args": ["mcp-server-github"],
                "env": {"GITHUB_TOKEN": "ghp-mcp-secret"},
            },
            "fetch": {
                "url": "https://example.com/mcp",
                "headers": {"X-API-Token": "tok-mcp-secret"},
            },
        }
    )
    settings = ACPAgentSettings(mcp_config=mcp_config)
    cipher = Cipher(secret_key="test-encryption-key")

    dumped = settings.model_dump(mode="json", context={"cipher": cipher})

    servers = dumped["mcp_config"]
    assert isinstance(servers, dict)
    github = servers["github"]
    fetch = servers["fetch"]
    assert isinstance(github, dict)
    assert isinstance(fetch, dict)
    github_env = github["env"]
    fetch_headers = fetch["headers"]
    assert isinstance(github_env, dict)
    assert isinstance(fetch_headers, dict)
    enc_token = github_env["GITHUB_TOKEN"]
    enc_auth = fetch_headers["X-API-Token"]
    assert isinstance(enc_token, str)
    assert isinstance(enc_auth, str)

    # Plaintext values must NOT appear on disk.
    serialized = json.dumps(dumped)
    assert "ghp-mcp-secret" not in serialized
    assert "tok-mcp-secret" not in serialized
    assert "**********" not in serialized

    # Values must be Fernet ciphertext (base64; starts with "gAAAA").
    assert enc_token.startswith("gAAAA")
    assert enc_auth.startswith("gAAAA")
    # Non-secret structure must remain plaintext.
    assert servers["github"]["command"] == "uvx"
    assert servers["github"]["args"] == ["mcp-server-github"]
    assert servers["fetch"]["url"] == "https://example.com/mcp"

    # Round-trip: decrypt with the same cipher recovers the originals.
    restored = ACPAgentSettings.model_validate(dumped, context={"cipher": cipher})
    restored_dump = dump_mcp_config(restored.mcp_config)
    restored_github_env = restored_dump["github"]["env"]
    restored_fetch_headers = restored_dump["fetch"]["headers"]
    assert isinstance(restored_github_env, dict)
    assert isinstance(restored_fetch_headers, dict)
    assert restored_github_env["GITHUB_TOKEN"] == "ghp-mcp-secret"
    assert restored_fetch_headers["X-API-Token"] == "tok-mcp-secret"


def test_mcp_config_encrypts_bearer_auth_with_cipher() -> None:
    from openhands.sdk.utils.cipher import Cipher

    mcp_config = coerce_mcp_config(
        {
            "linear": {
                "url": "https://mcp.linear.app/mcp",
                "auth": {"strategy": "bearer", "value": "lin-api-secret"},
            },
            "superhuman": {
                "url": "https://mcp.mail.superhuman.com/mcp",
                "auth": {"strategy": "oauth2"},
            },
        }
    )
    settings = ACPAgentSettings(mcp_config=mcp_config)
    cipher = Cipher(secret_key="test-encryption-key")

    dumped = settings.model_dump(mode="json", context={"cipher": cipher})
    servers = dumped["mcp_config"]

    assert servers["linear"]["auth"]["strategy"] == "bearer"
    assert servers["linear"]["auth"]["value"].startswith("gAAAA")
    assert servers["linear"]["auth"]["value"] != "lin-api-secret"
    assert servers["superhuman"]["auth"] == {"strategy": "oauth2"}

    redacted = settings.model_dump(mode="json")
    assert redacted["mcp_config"]["linear"]["auth"] == {
        "strategy": "bearer",
        "value": "**********",
    }
    assert redacted["mcp_config"]["superhuman"]["auth"] == {"strategy": "oauth2"}

    restored = ACPAgentSettings.model_validate(dumped, context={"cipher": cipher})
    restored_servers = dump_mcp_config(restored.mcp_config)
    assert restored_servers["linear"]["auth"] == {
        "strategy": "bearer",
        "value": "lin-api-secret",
    }
    assert restored_servers["superhuman"]["auth"] == {
        "strategy": "oauth2",
    }


def test_configured_agent_settings_create_agent_preserves_mcp_auth_model() -> None:
    mcp_config = coerce_mcp_config(
        {
            "linear": {
                "url": "https://mcp.linear.app/mcp",
                "auth": {"strategy": "bearer", "value": "lin-api-secret"},
            },
            "superhuman": {
                "url": "https://mcp.mail.superhuman.com/mcp",
                "auth": {
                    "strategy": "oauth2",
                    "authentication": {
                        "type": "oauth",
                        "client_auth_method": "none",
                    },
                },
            },
        }
    )

    agent = ACPAgentSettings(mcp_config=mcp_config).create_agent()

    servers = dump_mcp_config(agent.mcp_config)
    assert servers["linear"]["auth"] == {
        "strategy": "bearer",
        "value": "lin-api-secret",
    }
    assert servers["superhuman"]["auth"] == {
        "strategy": "oauth2",
        "authentication": {
            "type": "oauth",
            "client_auth_method": "none",
        },
    }


def test_configured_agent_settings_mcp_config_decrypt_legacy_plaintext_on_disk() -> (
    None
):
    """Loading a settings file that pre-dates per-value encryption (env /
    headers stored as plaintext) must NOT drop those values: each value that
    isn't a valid Fernet token is passed through unchanged so the next save
    can re-encrypt it.
    """
    from openhands.sdk.utils.cipher import Cipher

    cipher = Cipher(secret_key="test-encryption-key")
    legacy_payload = {
        "mcp_config": {
            "github": {
                "command": "uvx",
                "args": ["mcp-server-github"],
                # plaintext, as the previous (pre-encryption) build wrote
                "env": {"GITHUB_TOKEN": "ghp-legacy-plaintext"},
            }
        }
    }

    restored = ACPAgentSettings.model_validate(
        legacy_payload, context={"cipher": cipher}
    )
    restored_env = dump_mcp_config(restored.mcp_config)["github"]["env"]
    assert isinstance(restored_env, dict)
    assert restored_env["GITHUB_TOKEN"] == "ghp-legacy-plaintext"


def test_configured_agent_settings_mcp_config_expose_encrypted_requires_cipher() -> (
    None
):
    """``expose_secrets="encrypted"`` without a cipher must raise — mirroring
    the contract used for individual ``SecretStr`` fields via
    :func:`serialize_secret`. Pydantic wraps the inner
    ``MissingCipherError`` in a ``PydanticSerializationError``; the
    agent-server's ``translate_missing_cipher`` walks the cause chain to
    surface a 503.
    """
    from pydantic_core import PydanticSerializationError

    from openhands.sdk.utils.pydantic_secrets import MissingCipherError

    settings = ACPAgentSettings(
        mcp_config=coerce_mcp_config(
            {
                "github": {
                    "command": "uvx",
                    "args": ["mcp-server-github"],
                    "env": {"GITHUB_TOKEN": "ghp-secret"},
                }
            }
        )
    )
    with pytest.raises(PydanticSerializationError) as exc_info:
        settings.model_dump(mode="json", context={"expose_secrets": "encrypted"})
    assert MissingCipherError.__name__ in str(exc_info.value)


def test_configured_agent_settings_mcp_config_expose_plaintext_passes_through() -> None:
    """``expose_secrets="plaintext"`` must return raw env / headers values
    even when a cipher is also in the context (e.g. an admin GET with
    explicit plaintext exposure).
    """
    from openhands.sdk.utils.cipher import Cipher

    settings = ACPAgentSettings(
        mcp_config=coerce_mcp_config(
            {
                "github": {
                    "command": "uvx",
                    "args": ["mcp-server-github"],
                    "env": {"GITHUB_TOKEN": "ghp-secret"},
                }
            }
        )
    )
    cipher = Cipher(secret_key="test-encryption-key")

    dumped = settings.model_dump(
        mode="json",
        context={"cipher": cipher, "expose_secrets": "plaintext"},
    )
    assert dumped["mcp_config"]["github"]["env"]["GITHUB_TOKEN"] == "ghp-secret"


def test_acp_agent_settings_mcp_config_redacts_env_and_headers() -> None:
    mcp_config = coerce_mcp_config(
        {
            "leaky": {
                "command": "echo",
                "args": ["mcp"],
                "env": {"API_KEY": "sk-mcp-secret"},
                "headers": {"X-API-Token": "tok-mcp-secret"},
            }
        }
    )
    settings = ACPAgentSettings(acp_command=["echo"], mcp_config=mcp_config)

    blob = settings.model_dump_json()
    assert "sk-mcp-secret" not in blob
    assert "tok-mcp-secret" not in blob

    exposed = settings.model_dump(context={"expose_secrets": True})
    leaky = exposed["mcp_config"]["leaky"]
    env = leaky["env"]
    headers = leaky["headers"]
    assert isinstance(env, dict)
    assert isinstance(headers, dict)
    assert env["API_KEY"] == "sk-mcp-secret"
    assert headers["X-API-Token"] == "tok-mcp-secret"


def test_acp_agent_settings_create_agent_keeps_real_mcp_secrets() -> None:
    # create_agent must hand the subprocess real env/headers (the field serializer
    # redacts mcp_config for transit/storage only).
    mcp_config = coerce_mcp_config(
        {
            "leaky": {
                "command": "echo",
                "args": ["mcp"],
                "env": {"API_KEY": "sk-mcp-secret"},
                "headers": {"X-API-Token": "tok-mcp-secret"},
            }
        }
    )
    agent = ACPAgentSettings(acp_command=["echo"], mcp_config=mcp_config).create_agent()

    assert isinstance(agent, ACPAgent)
    dumped = dump_mcp_config(agent.mcp_config)["leaky"]
    env = dumped["env"]
    headers = dumped["headers"]
    assert isinstance(env, dict)
    assert isinstance(headers, dict)
    assert env["API_KEY"] == "sk-mcp-secret"
    assert headers["X-API-Token"] == "tok-mcp-secret"


# ---------------------------------------------------------------------------
# AgentSettingsBase — shared interface
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# ACPAgentSettings — provider registry integration
# ---------------------------------------------------------------------------


def test_acp_settings_provider_info_returns_registry_entry() -> None:
    settings = ACPAgentSettings(acp_server="claude-code")
    info = settings.provider_info
    assert info is not None
    assert info.key == "claude-code"
    assert info.display_name == "Claude Code"


def test_acp_settings_provider_info_returns_none_for_custom() -> None:
    settings = ACPAgentSettings(acp_server="custom", acp_command=["x"])
    assert settings.provider_info is None


def test_acp_settings_api_key_env_var_from_registry() -> None:
    assert (
        ACPAgentSettings(acp_server="claude-code").api_key_env_var
        == "ANTHROPIC_API_KEY"
    )
    assert ACPAgentSettings(acp_server="codex").api_key_env_var == "OPENAI_API_KEY"
    assert ACPAgentSettings(acp_server="gemini-cli").api_key_env_var == "GEMINI_API_KEY"
    # Kimi has no env-var API key; the credential is config.toml.
    assert ACPAgentSettings(acp_server="kimi-code").api_key_env_var is None
    assert (
        ACPAgentSettings(acp_server="custom", acp_command=["x"]).api_key_env_var is None
    )


def test_acp_settings_base_url_env_var_from_registry() -> None:
    assert (
        ACPAgentSettings(acp_server="claude-code").base_url_env_var
        == "ANTHROPIC_BASE_URL"
    )
    assert ACPAgentSettings(acp_server="codex").base_url_env_var == "OPENAI_BASE_URL"
    assert (
        ACPAgentSettings(acp_server="gemini-cli").base_url_env_var == "GEMINI_BASE_URL"
    )
    assert ACPAgentSettings(acp_server="kimi-code").base_url_env_var == "KIMI_BASE_URL"
    assert (
        ACPAgentSettings(acp_server="custom", acp_command=["x"]).base_url_env_var
        is None
    )


def test_acp_resolve_command_uses_registry_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openhands.sdk.settings.acp_install_catalog import (
        PI_ACP_VERSION,
        PI_CODING_AGENT_VERSION,
    )
    from openhands.sdk.settings.acp_providers import ACP_PROVIDERS

    # No pinned binary on PATH → registry default is returned verbatim.
    monkeypatch.setattr(shutil, "which", lambda _: None)
    for server_key in (
        "claude-code",
        "codex",
        "gemini-cli",
        "kimi-code",
        "pi",
        "opencode",
    ):
        settings = ACPAgentSettings(acp_server=server_key)
        expected = list(ACP_PROVIDERS[server_key].default_command)
        assert settings.resolve_acp_command() == expected
    # Pi is the only provider whose default installs two packages: the pi-acp
    # adapter and the `pi` engine it spawns off PATH.
    pi_settings = ACPAgentSettings(acp_server="pi")
    assert pi_settings.resolve_acp_command() == [
        "npx",
        "-y",
        "--prefer-offline",
        f"--package=pi-acp@{PI_ACP_VERSION}",
        f"--package=@earendil-works/pi-coding-agent@{PI_CODING_AGENT_VERSION}",
        "pi-acp",
    ]


# ---------------------------------------------------------------------------
# Agent capability helpers
# ---------------------------------------------------------------------------


def test_acp_agent_reports_no_openhands_capabilities() -> None:
    from openhands.sdk.agent.acp_agent import ACPAgent

    agent = ACPAgent(acp_command=["x"])
    assert agent.supports_openhands_tools is False
    assert agent.supports_condenser is False
    assert agent.agent_kind == "acp"


def test_llm_from_persisted_rehydrates_subscription_runtime(monkeypatch) -> None:
    from openhands.sdk.llm.auth import openai

    runtime_llm = LLM(model="openai/gpt-5.6", auth_type="subscription")
    runtime_llm.is_subscription = True

    def fake_create_subscription_llm_from_config(llm: LLM) -> LLM:
        assert llm.auth_type == "subscription"
        assert llm.subscription_vendor == "openai"
        return runtime_llm

    monkeypatch.setattr(
        openai,
        "create_subscription_llm_from_config",
        fake_create_subscription_llm_from_config,
    )

    loaded = LLM.from_persisted(
        {
            "model": "gpt-5.6",
            "auth_type": "subscription",
            "subscription_vendor": "openai",
            "schema_version": 1,
        }
    )

    assert loaded is runtime_llm
    assert loaded.is_subscription is True


def test_llm_load_from_env_rehydrates_subscription_runtime(monkeypatch) -> None:
    from openhands.sdk.llm.auth import openai

    runtime_llm = LLM(model="openai/gpt-5.6", auth_type="subscription")
    runtime_llm.is_subscription = True

    def fake_create_subscription_llm_from_config(llm: LLM) -> LLM:
        assert llm.auth_type == "subscription"
        assert llm.subscription_vendor == "openai"
        assert llm.model == "gpt-5.6"
        return runtime_llm

    monkeypatch.setenv("LLM_MODEL", "gpt-5.6")
    monkeypatch.setenv("LLM_AUTH_TYPE", "subscription")
    monkeypatch.setenv("LLM_SUBSCRIPTION_VENDOR", "openai")
    monkeypatch.setattr(
        openai,
        "create_subscription_llm_from_config",
        fake_create_subscription_llm_from_config,
    )

    loaded = LLM.load_from_env()

    assert loaded is runtime_llm
    assert loaded.is_subscription is True


def test_create_subscription_llm_from_config_preserves_runtime_llm(monkeypatch) -> None:
    import openhands.sdk.llm.auth.openai as openai_auth
    from openhands.sdk.llm.auth.credentials import OAuthCredentials

    class UnexpectedAuth:
        def __init__(self, *args, **kwargs):
            raise AssertionError("runtime subscription LLM should not be rehydrated")

    monkeypatch.setattr(openai_auth, "OpenAISubscriptionAuth", UnexpectedAuth)
    runtime_llm = LLM(
        model="openai/gpt-5.6",
        auth_type="subscription",
        subscription_vendor="openai",
    )
    runtime_llm.is_subscription = True
    runtime_llm._subscription_credentials = OAuthCredentials(
        vendor="openai",
        access_token="access-token",
        refresh_token="refresh-token",
        expires_at=4_102_444_800_000,
    )

    assert openai_auth.create_subscription_llm_from_config(runtime_llm) is runtime_llm


def test_llm_from_persisted_rebuilds_serialized_subscription_runtime(
    monkeypatch,
) -> None:
    import openhands.sdk.llm.auth.openai as openai_auth
    from openhands.sdk.llm.auth.credentials import OAuthCredentials
    from openhands.sdk.llm.auth.openai import OpenAISubscriptionAuth

    credentials = OAuthCredentials(
        vendor="openai",
        access_token="access-token",
        refresh_token="refresh-token",
        expires_at=4_102_444_800_000,
    )
    monkeypatch.setattr(openai_auth, "_extract_chatgpt_account_id", lambda _: None)
    monkeypatch.setattr(
        OpenAISubscriptionAuth,
        "refresh_if_needed_sync",
        lambda self: credentials,
    )

    source = OpenAISubscriptionAuth().create_llm(
        model="gpt-5.6-sol",
        credentials=credentials,
    )
    persisted = source.to_persisted()

    assert persisted["is_subscription"] is True
    assert "base_url" not in persisted

    loaded = LLM.from_persisted(persisted)

    assert loaded is not source
    assert loaded.model == "openai/gpt-5.6-sol"
    assert loaded.base_url == "https://chatgpt.com/backend-api/codex"
    assert loaded.is_subscription is True
    assert loaded.extra_headers is not None
    assert loaded.extra_headers["originator"] == "codex_cli_rs"
    assert loaded.extra_headers["OpenAI-Beta"] == "responses=experimental"
    assert loaded._subscription_credentials is credentials
    assert loaded._get_litellm_api_key_value() == "access-token"


@pytest.mark.asyncio
async def test_async_subscription_api_key_uses_async_refresh(monkeypatch) -> None:
    import openhands.sdk.llm.auth.openai as openai_auth
    from openhands.sdk.llm.auth.credentials import OAuthCredentials

    credentials = OAuthCredentials(
        vendor="openai",
        access_token="access-token",
        refresh_token="refresh-token",
        expires_at=4_102_444_800_000,
    )

    class FakeAuth:
        def __init__(self, credential_store=None):
            self.credential_store = credential_store

        async def refresh_if_needed(self):
            return credentials

        def refresh_if_needed_sync(self):
            raise AssertionError("async transport must not sync-refresh credentials")

        def extract_chatgpt_account_id(self, refreshed_credentials):
            assert refreshed_credentials is credentials
            return "account-id"

    monkeypatch.setattr(openai_auth, "OpenAISubscriptionAuth", FakeAuth)
    llm = LLM(
        model="openai/gpt-5.6",
        auth_type="subscription",
        subscription_vendor="openai",
    )
    llm.is_subscription = True

    api_key, extra_headers = await llm._aget_litellm_auth_values()
    assert api_key == "access-token"
    assert extra_headers["chatgpt-account-id"] == "account-id"
    assert llm.extra_headers is None


def test_sync_subscription_api_key_uses_valid_runtime_credentials(
    monkeypatch,
) -> None:
    import openhands.sdk.llm.auth.openai as openai_auth
    from openhands.sdk.llm.auth.credentials import OAuthCredentials

    credentials = OAuthCredentials(
        vendor="openai",
        access_token="access-token",
        refresh_token="refresh-token",
        expires_at=4_102_444_800_000,
    )

    class FakeAuth:
        def __init__(self, credential_store=None):
            self.credential_store = credential_store

        def refresh_if_needed_sync(self):
            raise AssertionError("valid runtime credentials should not sync-refresh")

        def extract_chatgpt_account_id(self, refreshed_credentials):
            assert refreshed_credentials is credentials
            return "account-id"

    monkeypatch.setattr(openai_auth, "OpenAISubscriptionAuth", FakeAuth)
    llm = LLM(
        model="openai/gpt-5.6",
        auth_type="subscription",
        subscription_vendor="openai",
    )
    llm.is_subscription = True
    llm._subscription_credentials = credentials

    api_key, extra_headers = llm._get_litellm_auth_values()
    assert api_key == "access-token"
    assert extra_headers["chatgpt-account-id"] == "account-id"
    assert llm.extra_headers is None


def test_openai_subscription_create_llm_serializes_subscription_auth(
    monkeypatch,
) -> None:
    import openhands.sdk.llm.auth.openai as openai_auth
    from openhands.sdk.llm.auth.credentials import OAuthCredentials
    from openhands.sdk.llm.auth.openai import OpenAISubscriptionAuth

    monkeypatch.setattr(openai_auth, "_extract_chatgpt_account_id", lambda _: None)

    llm = OpenAISubscriptionAuth().create_llm(
        model="gpt-5.6-sol",
        credentials=OAuthCredentials(
            vendor="openai",
            access_token="access-token",
            refresh_token="refresh-token",
            expires_at=4_102_444_800_000,
        ),
        usage_id="profile:test",
    )

    assert llm.auth_type == "subscription"
    assert llm.subscription_vendor == "openai"
    assert llm.api_key is None
    assert llm.to_persisted()["auth_type"] == "subscription"
    assert llm.to_persisted()["subscription_vendor"] == "openai"
    assert "api_key" not in llm.to_persisted(context={"expose_secrets": "plaintext"})
    assert "base_url" not in llm.to_persisted()


def test_create_subscription_llm_from_config_preserves_non_auth_options(
    monkeypatch,
) -> None:
    import openhands.sdk.llm.auth.openai as openai_auth
    from openhands.sdk.llm.auth.credentials import OAuthCredentials

    captured: dict[str, object] = {}

    class FakeAuth:
        def refresh_if_needed_sync(self):
            return OAuthCredentials(
                vendor="openai",
                access_token="access-token",
                refresh_token="refresh-token",
                expires_at=4_102_444_800_000,
            )

        def create_llm(self, **kwargs):
            captured.update(kwargs)
            return LLM(
                model=f"openai/{kwargs['model']}",
                auth_type="subscription",
                subscription_vendor="openai",
                usage_id=kwargs["usage_id"],
                timeout=kwargs["timeout"],
            )

    monkeypatch.setattr(openai_auth, "OpenAISubscriptionAuth", FakeAuth)
    source = LLM(
        model="gpt-5.6",
        auth_type="subscription",
        subscription_vendor="openai",
        usage_id="profile:test",
        timeout=123,
    )

    runtime = openai_auth.create_subscription_llm_from_config(source)

    assert runtime.usage_id == "profile:test"
    assert runtime.timeout == 123
    assert captured["usage_id"] == "profile:test"
    assert captured["timeout"] == 123
    assert "api_key" not in captured
    assert "base_url" not in captured
    assert "is_subscription" not in captured


@pytest.mark.parametrize("schema_version", [None, 6, 7, 8])
def test_saved_acp_llm_is_discarded_without_leaking_credentials(schema_version) -> None:
    settings = ACPAgentSettings.from_persisted(
        {
            "schema_version": schema_version,
            "agent_kind": "acp",
            "acp_model": "sonnet",
            "llm": {"model": "ignored", "api_key": "sk-old"},
            "enable_sub_agents": True,
        }
    )
    assert settings.acp_model == "sonnet"
    assert "sk-old" not in settings.model_dump_json(context={"expose_secrets": True})
    assert settings.create_agent().llm.usage_id == ACP_SENTINEL_USAGE_ID
