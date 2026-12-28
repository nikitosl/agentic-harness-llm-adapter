# Agent settings, persisted schema migrations and agent profiles

An SDK user can describe an agent as data instead of code. In this fork the only agent-settings variant is `ACPAgentSettings(acp_server=..., acp_command=..., acp_model=..., mcp_config={...}, agent_context=...)`: it serializes to JSON, validates back, and `create_agent()` builds an `ACPAgent`, resolving the server command from a provider registry. `validate_agent_settings(payload)` runs the migration chain on any persisted payload from `schema_version` 0 up to the current 11 (`ConversationSettings` has its own chain, currently 1) and rejects payloads newer than the code; a persisted payload of the retired built-in agent (`agent_kind` `openhands` or `llm`) is migrated to ACP settings at v11, keeping only its MCP servers and agent context, while a current payload naming that kind is refused. `apply_agent_settings_diff(base, diff)` applies a JSON merge patch; `export_agent_settings_schema()` emits the sectioned schema a settings UI renders. Golden payloads for every past schema version live in `tests/sdk/persisted_settings_baselines/vN/`, and a CI script proves the current code still loads them and the last PyPI release's payloads. On top of settings, an agent profile (`ACPAgentProfile`, schema version 4) is a named, reference-bearing launch spec saved by `AgentProfileStore` under `~/.openhands/agent-profiles/<name>.json`; `openhands.sdk.launch.resolve(...)` turns it into validated settings by filtering MCP servers and skills. `openhands.sdk.credential` provides `HttpVersionedCredentialBinding`, a versioned load/replace client for file credentials that ACP agents sync with a credential source.

Source: `openhands-sdk/openhands/sdk/settings/`, `openhands-sdk/openhands/sdk/conversation/request.py`, `openhands-sdk/openhands/sdk/conversation/message_request.py`, `openhands-sdk/openhands/sdk/profiles/`, `openhands-sdk/openhands/sdk/credential.py`, `.github/scripts/check_persisted_settings_compat.py`, `tests/sdk/persisted_settings_baselines/`

Needs: `network`

Examples: none

## Sub-features

- `S19.settings-roundtrip`: `ACPAgentSettings` dump to JSON and `model_validate` restores them, preserving the server, command, model, disabled MCP servers and secrets held by a validated instance; `default_agent_settings()` is Claude Code over ACP. Unit: `tests/sdk/test_settings.py::test_disabled_mcp_server_survives_settings_round_trip`, `::test_acp_agent_settings_from_persisted_returns_acp_subtype`, `tests/sdk/settings/test_acp_only_boundary.py::test_default_agent_settings_use_acp`. Example: none. Real-LLM: none.
- `S19.retired-switches`: the retired booleans `enable_sub_agents` and `enable_switch_llm_tool` are dropped from persisted payloads on load and never serialized again. Unit: `tests/sdk/test_settings.py::test_unversioned_acp_settings_drop_the_retired_switches`. Example: none. Real-LLM: none.
- `S19.mcp-config-secrets`: `mcp_config` is a typed server map; env, headers and bearer auth are redacted in dumps, encrypted with a cipher when one is supplied, legacy plaintext decrypts, and `create_agent()` gets the real values. Unit: `tests/sdk/test_settings.py::test_acp_agent_settings_mcp_config_redacts_env_and_headers`, `::test_mcp_config_encrypts_env_and_headers_with_cipher`, `::test_acp_agent_settings_create_agent_keeps_real_mcp_secrets`. Example: none. Real-LLM: none.
- `S19.subscription-llm-settings`: subscription-auth LLM fields round-trip and are rehydrated into a working runtime LLM on load (`LLM.from_persisted`, `LLM.load_from_env`). Unit: `tests/sdk/test_settings.py::test_llm_from_persisted_rehydrates_subscription_runtime`, `::test_llm_load_from_env_rehydrates_subscription_runtime`. Example: none. Real-LLM: none.
- `S19.acp-settings`: `ACPAgentSettings(acp_server=...)` resolves the default command for known servers (rewriting `npx` to a pinned binary when present; `antigravity` resolves to `agy acp`, and an explicit `acp_command` survives a JSON round trip), requires an explicit command for a custom server, refuses an `llm` (`ACPAgentSettings.llm was removed; use acp_model instead.`; a persisted v8 ACP payload drops it on migration), and maps the provider's API-key env var. Unit: `tests/sdk/test_settings.py::test_acp_create_agent_uses_server_default_command`, `::test_acp_custom_server_requires_explicit_command`, `::test_acp_settings_llm_is_removed`. Example: none. Real-LLM: none.
- `S19.acp-providers-catalog`: the ACP provider registry (`ACP_PROVIDERS`: six `npx` providers plus the native `antigravity`, whose default command is the user-installed `agy acp`; detection by agent name, or by command, where a native launcher matches only by its exact basename; file-secret specs) and the install catalog of pinned npm packages (the `npx` providers only) with a rendered Docker install plan. Unit: `tests/sdk/settings/test_acp_providers.py`, `tests/sdk/settings/test_acp_install_catalog.py`. Example: none. Real-LLM: none.
- `S19.validate-dispatch`: `validate_agent_settings` always returns `ACPAgentSettings`: a payload without `agent_kind` is ACP, a current payload with `agent_kind` `openhands` is refused, and the built-in `Agent` and `OpenHandsAgentSettings` are not public. Unit: `tests/sdk/test_settings.py::test_validate_agent_settings_dispatches_current_acp_payload`, `tests/sdk/settings/test_acp_only_boundary.py`. Example: none. Real-LLM: none.
- `S19.schema-migrations`: persisted agent settings from v0 to v10 migrate step by step to v11 (legacy proxy LLM, `modify_params`, MCP auth shapes and `type` to `transport`, ACP LLM removal, retired switches dropped, MCP servers with neither `command` nor `url` dropped at v10, the retired built-in agent turned into ACP settings at v11 with its MCP servers and agent context kept and everything else, the critic key included, dropped); a newer, negative or non-integer `schema_version` is rejected; `from_persisted` and `model_validate` agree on current payloads. Unit: `tests/sdk/test_settings.py::test_validate_agent_settings_migrates_legacy_mcp_auth_shapes`, `::test_validate_agent_settings_migrates_mcp_type_to_transport`, `::test_validate_agent_settings_drops_legacy_mcp_server_without_endpoint`, `::test_persisted_retired_agent_migration_drops_the_critic_key`, `::test_validate_agent_settings_rejects_newer_schema_version`, `tests/sdk/settings/test_acp_only_boundary.py::test_persisted_builtin_settings_migrate_to_acp`. Example: none. Real-LLM: none.
- `S19.conversation-settings`: `ConversationSettings` (schema v1) round-trips, migrates a v0 payload, rejects newer versions, validates observability metadata, and `create_request(...)` builds a start-conversation request for an ACP agent, lifting `agent_context.secrets` into the request's secrets and keeping launcher-only runtime defaults out of it. Unit: `tests/sdk/test_settings.py::test_conversation_settings_model_dump_roundtrip`, `::test_conversation_settings_from_persisted_migrates_v0_payload`, `::test_conversation_settings_create_request_with_acp_agent`, `::test_acp_create_request_lifts_context_secrets_into_request_secrets`, `::test_runtime_settings_stay_out_of_create_request`. Example: none. Real-LLM: none.
- `S19.apply-diff`: `apply_agent_settings_diff(base, diff)` deep-merges (the MCP catalog included, a `null` server entry deleting only that server), treats `None` as unset (merge patch), returns the validated base for an empty diff, keeps secrets from the base, and loads an unversioned persisted base or one with a retired `verification` key. Unit: `tests/sdk/test_apply_agent_settings_diff.py`. Example: none. Real-LLM: none.
- `S19.schema-export`: `export_agent_settings_schema()` and `export_settings_schema(Model)` emit sections with field metadata (label, prominence), tagged with the `acp` variant only. Unit: `tests/sdk/test_settings.py::test_export_agent_settings_schema_emits_variant_tagged_sections`, `::test_acp_agent_settings_export_schema_has_acp_section`, `tests/sdk/settings/test_acp_only_boundary.py::test_exported_settings_schema_contains_only_acp_variant`. Example: none. Real-LLM: none.
- `S19.persisted-baselines`: every `tests/sdk/persisted_settings_baselines/vN/*.json` (agent settings, agent profiles, conversation settings, agent-server persisted settings) loads with the current code and keeps its sentinel values; a shape change without a version bump, or a removed profile field, is rejected; every schema version must have a fixture. Unit: `tests/cross/test_check_persisted_settings_compat.py`. Example: none. Real-LLM: none.
- `S19.pypi-baseline-gate`: the CI script generates payloads with the previous PyPI release of `openhands-sdk` and `openhands-agent-server` (via `uv`, with a release-date cutoff) and validates them against the current code. Unit: `tests/cross/test_check_persisted_settings_compat.py::test_generate_baseline_payloads_uses_uv_with_release_cutoff`, `::test_get_pypi_baseline_version_prefers_current_or_previous` (mocked). Example: none. Real-LLM: none.
- `S19.profile-model`: `ACPAgentProfile` requires a known ACP server (default `claude-code`, also without `agent_kind`) and rejects the retired built-in agent's fields (`llm_profile_ref`, `persona`, `tools`) and `agent_kind` `openhands`; it carries a UUID `id`, `name`, `revision`, `mcp_server_refs` (null means all, `[]` means none), `secret_refs`, and never persists secrets. Unit: `tests/sdk/profiles/test_agent_profile.py`, `tests/sdk/profiles/test_secret_refs.py`, `tests/sdk/settings/test_acp_only_boundary.py::test_agent_profile_rejects_builtin_openhands_agent`. Example: none. Real-LLM: none.
- `S19.profile-migrations`: profiles at schema v1 to v3 migrate to v4 (embedded skills and the retired switch inputs dropped); newer, negative or non-integer versions are rejected; a stored profile of the retired built-in agent is refused as a legacy profile and left untouched on disk. Unit: `tests/sdk/profiles/test_agent_profile_store.py::test_load_rejects_newer_schema_version`, `::test_legacy_profile_is_preserved_on_disk`. Example: none. Real-LLM: none.
- `S19.profile-store`: `AgentProfileStore(base_dir=None)` saves atomically with the schema version and id, lists, loads (showing available names on a miss), renames (keeping the id), deletes, lists summaries skipping corrupted files, enforces `max_profiles`, and is safe under concurrent access through a file lock. Unit: `tests/sdk/profiles/test_agent_profile_store.py`. Example: none. Real-LLM: none.
- `S19.profile-resolve`: resolve selects the saved ACP profile (or a profile object that is not stored), filters the user's MCP servers by its references, reports every dangling reference together, rejects an LLM override and a custom server without a command, and applies its secret scope. Finalize and preview use the same settings. Unit: `tests/sdk/launch/test_resolve.py`, `tests/sdk/launch/test_preview.py`. Example: none. Real-LLM: none.
- `S19.profile-seed`: `build_seed_profile(settings)` derives the default ACP profile from current ACP settings (server, model, effort, command and arguments, timeouts; all MCP servers); `save_profile_preserving_identity` keeps the id and bumps `revision`. Unit: `tests/sdk/profiles/test_store_protocol_hoists.py`. Example: none. Real-LLM: none.
- `S19.profile-sandbox`: an `ACPAgentProfile` takes an optional `sandbox=ProfileSandboxSettings(spec_id=...)` (exported from `openhands.sdk.profiles`): a sandbox spec id the host that provisions sandboxes reads; it round-trips through `validate_agent_profile` and `AgentProfileStore`, a stored profile without it loads with `sandbox` `None`, an empty `spec_id`, a missing `spec_id`, an extra key or a non-object is refused, and `resolve()` gives exactly the same `AgentSettings` with or without it. Unit: `tests/sdk/launch/test_resolve.py::test_sandbox_metadata_does_not_change_the_resolved_settings`. Example: none. Real-LLM: none.
- `S19.profile-sandbox-grouping`: an `ACPAgentProfile` takes an optional `sandbox_grouping_strategy: str | None` (since #7249), beside `sandbox` and settable without a sandbox spec: how the host places a new conversation among the user's running sandboxes, in values the host defines (`None` = the host's default). A stored profile without it loads with `None`, it round-trips through `validate_agent_profile` and `AgentProfileStore`, an empty string is refused (min length 1), and `resolve()` never copies it into `AgentSettings`. Unit: `tests/sdk/launch/test_resolve.py::test_sandbox_grouping_strategy_does_not_change_the_resolved_settings`. Example: none. Real-LLM: none.
- `S19.credential-binding`: `HttpVersionedCredentialBinding(url, headers).load()` GETs `{value, version}`, `replace(expected_version, value)` PUTs and returns the new version; 404 and 400/422 raise `CredentialNeedsReauthentication`, 409 `CredentialConflict`, 401/403 `CredentialAuthorizationRejected`, 501 `CredentialBindingUnsupported`, invalid URLs `CredentialInvalidResponse`; `reauthorize()` swaps headers for the same URL. Unit: `tests/sdk/test_credential.py`. Example: none. Real-LLM: none.

## How to get to it (agent POV)

- `from openhands.sdk.settings import ACPAgentSettings, ConversationSettings, validate_agent_settings, apply_agent_settings_diff, default_agent_settings, create_agent_from_settings, export_agent_settings_schema, export_settings_schema`: `S19.settings-roundtrip`, `S19.acp-settings`, `S19.validate-dispatch`, `S19.apply-diff`, `S19.schema-export`, `S19.conversation-settings`.
- `settings.create_agent()`, `settings.model_dump(mode="json")`, `ACPAgentSettings.model_validate(payload)`, `ACPAgentSettings.from_persisted(payload)`, `validate_agent_settings(payload, persisted=True)`, `ConversationSettings.from_persisted(payload)`: `S19.settings-roundtrip`, `S19.schema-migrations`.
- Constants: `AGENT_SETTINGS_SCHEMA_VERSION = 11`, `CONVERSATION_SETTINGS_SCHEMA_VERSION = 1` (`settings/model.py`), `AGENT_PROFILE_SCHEMA_VERSION = 4` (`profiles/agent_profile.py`).
- Files: `tests/sdk/persisted_settings_baselines/v1..v11/*.json`, `.github/scripts/check_persisted_settings_compat.py`, workflow `.github/workflows/persisted-settings-compat.yml`: `S19.persisted-baselines`, `S19.pypi-baseline-gate`.
- `from openhands.sdk.profiles import AgentProfileStore, ACPAgentProfile, validate_agent_profile, build_seed_profile, save_profile_preserving_identity, ProfileSandboxSettings`; on disk `~/.openhands/agent-profiles/<name>.json` (moved by `OH_PERSISTENCE_DIR`): `S19.profile-*`.
- `from openhands.sdk.credential import HttpVersionedCredentialBinding, ResolvedCredential, Credential*`: `S19.credential-binding`; consumed by the ACP agent's file-credential sync.

## Driving it

Preconditions:
- `uv sync --dev` has run; `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.
- The npm-pin and PyPI-gate bullets need outbound network to registry.npmjs.org and pypi.org (they exit 3, `blocked`, when the registry is unreachable); live bullets need `DEEPSEEK_API_KEY`.
- Profile stores live under the run's private `OH_PERSISTENCE_DIR`, never the caller's `~/.openhands`.
- **Loading, migrating, diffing and describing settings (`S19.settings-roundtrip`, `S19.retired-switches`, `S19.mcp-config-secrets`, `S19.validate-dispatch`, `S19.schema-migrations`, `S19.conversation-settings`, `S19.apply-diff`, `S19.schema-export`, `S19.subscription-llm-settings`, `S19.acp-settings`).** The paths a settings store and a settings UI take.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S19/agent_settings \
    --check roundtrip.schema_version eq 11 --check roundtrip.off_server_enabled eq false --check roundtrip.off_server_command eq uvx \
    --check roundtrip.from_persisted_equal eq true \
    --check retired_switches.serialized_keys len-eq 0 \
    --check mcp_secrets.redacted_in_dump eq true --check mcp_secrets.encrypted_differs eq true \
    --check mcp_secrets.decrypted eq ghp-secret --check mcp_secrets.decrypted_header eq tok-secret \
    --check mcp_secrets.legacy_plaintext eq ghp-secret --check mcp_secrets.agent_real_env eq ghp-secret \
    --check dispatch.acp eq ACPAgentSettings --check dispatch.missing_kind eq ACPAgentSettings \
    --check dispatch.current_openhands_kind eq ValidationError --check dispatch.persisted_openhands_kind eq ACPAgentSettings \
    --check migrations.current_version eq 11 --check migrations.v0_dump_version eq 11 \
    --check migrations.v0_mcp_server_map contains fetch \
    --check migrations.rejected.12 eq true --check migrations.rejected.-1 eq true --check migrations.rejected.seven eq true \
    --check migrations.persisted_equals_validate eq true \
    --check conversation_settings.schema_version eq 1 --check conversation_settings.roundtrip eq true \
    --check conversation_settings.v0_max_iterations eq 12 --check conversation_settings.newer_rejected exists \
    --check conversation_settings.request_max_iterations eq 77 --check conversation_settings.override_max_iterations eq 5 \
    --check apply_diff.merged_model eq claude-opus-4-6 --check apply_diff.merged_key_kept eq true \
    --check schema.variants contains acp --check schema.variants not-contains openhands --check schema.labels eq true \
    --check schema.prominence_values contains critical --check schema.conversation_sections ge 1 \
    --check subscription.auth_type eq subscription --check subscription.vendor eq openai \
    --check subscription.dumped_auth_type eq subscription --check subscription.api_key_in_dump eq false \
    --check acp.is_acp eq true --check acp.command contains "@agentclientprotocol/claude-agent-acp@" \
    --check acp.model eq claude-opus-4-6 --check acp.server eq claude-code --check acp.api_key_env eq ANTHROPIC_API_KEY \
    --check acp.custom_without_command eq ValueError --check acp.custom_command contains my_acp.py \
    --check acp.llm_error contains "ACPAgentSettings.llm was removed" --check acp.persisted_llm_dropped eq true
  ```
  The `npx` default command applies because `claude-agent-acp` is not on `PATH` here (`acp.pinned_binary_on_path`); with the pinned binary installed it is rewritten to that binary. MCP `env`/headers are redacted in a plain dump, encrypted with a cipher, and the built agent gets the real values. `programs/S19/agent_settings.py` still builds the retired `OpenHandsAgentSettings` and must be rewritten to emit these keys before this bullet can pass.
- **Subscription LLM rehydration (`S19.subscription-llm-settings`), blocked: needs a ChatGPT subscription login (`LLM.subscription_login()`, interactive OAuth).** The round trip of the subscription fields is proven above; turning them into a working runtime LLM needs the stored OAuth credentials.
- **ACP provider registry and install catalog (`S19.acp-providers-catalog`, `S19.acp-settings`).** The registry, detection by agent name and by command, file secrets, and the install plan, through the program and through the catalog's own CLI (the agent-server Dockerfile's `acp-providers` stage). The program also builds `ACPAgentSettings(acp_server="antigravity")` with no command and with `/opt/antigravity/bin/agy acp`, round-trips each through JSON and calls `create_agent()`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S19/acp_catalog \
    --check providers len-eq 7 --check providers contains antigravity --check native_commands.antigravity eq '["agy", "acp"]' \
    --check catalog_is_npm_providers eq true --check antigravity.in_install_catalog eq false \
    --check commands_pin_catalog.claude-code eq true --check commands_pin_catalog.codex eq true \
    --check commands_pin_catalog.pi eq true --check commands_pin_catalog.opencode eq true \
    --check by_agent_name.claude-agent-acp eq claude-code --check by_agent_name.Codex-ACP eq codex \
    --check by_agent_name.Antigravity eq antigravity --check by_agent_name.some-random-agy-utility missing \
    --check by_agent_name.legacy missing --check by_agent_name.my-own-agent missing \
    --check by_command.npx_codex eq codex --check by_command.bin_claude eq claude-code \
    --check by_command.agy eq antigravity --check by_command.bin_agy eq antigravity \
    --check by_command.agy_wrapper missing --check by_command.legacy missing \
    --check by_command.wrapper missing --check by_command.custom missing \
    --check antigravity.default.command eq '["agy", "acp"]' --check antigravity.default.server eq antigravity \
    --check antigravity.explicit.command eq '["/opt/antigravity/bin/agy", "acp"]' --check antigravity.explicit.detected eq antigravity \
    --check antigravity.api_key_env eq GEMINI_API_KEY --check antigravity.session_mode eq default \
    --check file_secrets.codex contains CODEX_AUTH_JSON --check file_secrets.pi contains PI_AUTH_JSON \
    --check default_file_secrets len-eq 4 --check unknown_provider missing \
    --check default_plan.bins len-eq 3 --check pi_packages_deduplicated eq true --check unknown_plan_error contains "expected one of"
  control-sdk exec --expect-output 'PACKAGES="@agentclientprotocol/claude-agent-acp@' --expect-output ' @agentclientprotocol/codex-acp@' \
    --expect-output 'WRAPPER_BINS="claude-agent-acp codex-acp"' -- python -m openhands.sdk.settings.acp_install_catalog claude-code,codex
  ```
  `agy` (and `/usr/local/bin/agy`) is recognised as Antigravity, while a name that merely contains `agy` (`my-agy-wrapper`, `some-random-agy-utility`) or an unknown launcher (`legacy`) is not. Running Antigravity itself is blocked here: no `agy` binary is installed and it needs a Google sign-in.
- **Pinned ACP packages are published (`S19.acp-providers-catalog`).** Network: every pin in the install catalog exists on registry.npmjs.org (exit 3 when the registry cannot be reached).
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S19/acp_catalog --arg npm --check pins ge 7 --check missing_pins len-eq 0
  ```
- **Persisted baselines (`S19.persisted-baselines`).** Every golden payload under `tests/sdk/persisted_settings_baselines/` loads through its public loader (`validate_agent_settings`, `validate_agent_profile`, `ConversationSettings.from_persisted`, the agent server's `PersistedSettings.from_persisted`) with its sentinel values; a set missing the newest schema version, or a fixture whose sentinel no longer survives, is refused.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S19/persisted_baselines \
    --check fixtures ge 23 --check versions len-eq 11 --check loaded.agent_settings ge 12 --check loaded.agent_profile ge 5 \
    --check loaded.conversation_settings ge 1 --check load_failures len-eq 0 --check gate_error missing \
    --check missing_version_refused eq true --check sentinel_refused eq PersistedSettingsCompatError
  ```
- **The PyPI baseline gate (`S19.pypi-baseline-gate`, `S19.persisted-baselines`).** Network: the CI script validates the fixtures, then generates payloads with the previous PyPI release of `openhands-sdk` and `openhands-agent-server` (through `uv` with a release-date cutoff) and validates them against the current code. Offline the second half fails.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk exec --timeout 900 --expect-output "persisted settings fixture" \
    --expect-output "from PyPI release openhands-sdk==" -- python .github/scripts/check_persisted_settings_compat.py
  ```
- **Agent profiles (`S19.profile-model`, `S19.profile-migrations`, `S19.profile-store`, `S19.profile-resolve`, `S19.profile-seed`).** A launcher's path: ACP agent profiles are saved in the run's store, one is resolved against the user's MCP servers and skills, and the store's rename, limit and concurrency rules are exercised.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S19/agent_profiles \
    --check schema_version eq 4 --check model.id_is_uuid eq true --check model.mcp_refs_default missing \
    --check model.errors.acp_unknown_server eq ValidationError \
    --check model.errors.acp_with_llm_ref eq ValidationError --check model.errors.acp_with_persona eq ValidationError \
    --check model.dump_keys_have_secret eq false \
    --check migrations.v1_version eq 4 \
    --check migrations.rejected.5 eq true --check migrations.rejected.-1 eq true --check migrations.rejected.three eq true \
    --check store.file_in_persistence_dir eq true --check store.file_schema_version eq 4 --check store.same_id eq true \
    --check store.missing_names_available eq true \
    --check store.rename_kept_id eq true --check store.renamed_name eq qa \
    --check store.summaries len-eq 2 --check store.limit eq ProfileLimitExceeded --check store.race_revision eq 5 \
    --check store.list_after_delete not-contains qa.json \
    --check resolve.type eq ACPAgentSettings \
    --check resolve.mcp len-eq 1 --check resolve.all_mcp len-eq 2 --check resolve.none_mcp len-eq 0 \
    --check resolve.skills len-eq 1 --check resolve.skills contains deploy \
    --check resolve.errors.dangling_mcp eq UnresolvedProfileReferences --check resolve.errors.dangling_mcp_refs contains gone \
    --check resolve.ok_dry_valid eq true \
    --check resolve.dry_dump.valid eq false --check resolve.dry_dump.dangling_mcp_server_refs contains gone \
    --check resolve.dry_has_secret eq false \
    --check seed.name eq default --check seed.mcp_refs missing --check seed.acp_type eq ACPAgentProfile \
    --check seed.id_kept eq true --check seed.revision_bumped eq true
  ```
  Six threads saving the same name through `save_profile_preserving_identity` leave one profile, one id, revision 5. `list()` returns file names (`coder.json`), as documented. `programs/S19/agent_profiles.py` still saves `OpenHandsAgentProfile`s and launches a built-in agent, and must be rewritten for ACP profiles before this bullet can pass.
- **Sandbox metadata on a profile (`S19.profile-sandbox`).** A v4 payload without the field, an ACP profile with a spec id, four refused shapes, a save and load through the run's `AgentProfileStore`, and `resolve()` of the same profile with and without the field. No model call.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S19/profile_sandbox \
    --check old_payload_sandbox eq null \
    --check variants.acp.type eq ACPAgentProfile --check variants.acp.spec_id eq registry.example/agent-server:qa-s19 \
    --check variants.acp.round_trip eq true \
    --check refused.empty_spec eq string_too_short --check refused.no_spec eq missing \
    --check refused.extra_key eq extra_forbidden --check refused.string eq model_type \
    --check store.spec_id eq registry.example/agent-server:qa-s19 --check store.on_disk_spec eq 1 \
    --check resolve.same_settings eq true --check resolve.settings_mention_spec eq false
  ```
  Expected: an older payload loads with no sandbox; the spec id survives validation, a dump-and-load and the store; the bad shapes are refused with those error types; and the resolved settings are identical with and without the sandbox, which never appears in them.
- **Sandbox grouping strategy on a profile (`S19.profile-sandbox-grouping`).** A v4 payload without the field, an ACP profile with a strategy and no sandbox spec, an empty string and a number, a save and load through the run's `AgentProfileStore`, and `resolve()` of the same profile with and without the field. No model call.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S19/profile_grouping \
    --check old_payload_strategy eq null --check old_payload_sandbox eq null \
    --check variants.acp.type eq ACPAgentProfile --check variants.acp.strategy eq qa-s19-group-by-repo \
    --check variants.acp.sandbox eq null --check variants.acp.round_trip eq true \
    --check refused.empty eq string_too_short --check refused.number eq string_type \
    --check store.strategy eq qa-s19-group-by-repo --check store.sandbox eq null --check store.on_disk eq 1 \
    --check resolve.same_settings eq true --check resolve.settings_mention_strategy eq false
  ```
  Expected: an older payload loads with the strategy unset; the strategy survives validation, a dump-and-load and the store with no sandbox spec; an empty or non-string value is refused; and the resolved settings are identical with and without it, which never appears in them.
- **Credential binding (`S19.credential-binding`).** A versioned credential source served on localhost (Bearer auth, 409 on a stale version, fixed status paths), loaded and replaced through `HttpVersionedCredentialBinding`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S19/credential_binding \
    --check load.value eq auth-v1 --check load.version eq 1 --check replace_version eq 2 --check after_replace eq auth-v2 \
    --check stale eq CredentialConflict --check bad_auth eq CredentialAuthorizationRejected \
    --check reauthorized_value eq auth-v2 --check revision_bumped eq true \
    --check reauthorize_other_url eq credential_binding_url_mismatch \
    --check status_errors.404 eq CredentialNeedsReauthentication --check status_errors.400 eq CredentialNeedsReauthentication \
    --check status_errors.422 eq CredentialNeedsReauthentication --check status_errors.409 eq CredentialConflict \
    --check status_errors.401 eq CredentialAuthorizationRejected --check status_errors.403 eq CredentialAuthorizationRejected \
    --check status_errors.501 eq CredentialBindingUnsupported --check status_errors.500 eq CredentialSyncError \
    --check invalid_url eq CredentialInvalidResponse --check garbage eq CredentialInvalidResponse \
    --check unreachable eq CredentialSyncError --check server_puts eq 1
  ```

## Gotchas

- `pyproject.toml` `addopts` deselects `stress`, `acp_live` and `docker_live` tests; the deselected count `uv run pytest tests/sdk/settings -q` reports is expected, not a failure.
- A persisted shape change needs three things together (see `AGENTS.md`): bump the schema version constant, add the migration step, and add `tests/sdk/persisted_settings_baselines/vN/` fixtures for the old shape. `test_validate_fixture_cases_requires_every_schema_version` fails if a version has no fixture.
- `check_persisted_settings_compat.py` fetches `https://pypi.org/pypi/openhands-sdk/json` and runs `uv` with `--exclude-newer`; without network it fails in the PyPI half even though the fixture half passed. If no published baseline exists it prints a `::warning` and exits 0.
- A persisted settings file of the retired built-in agent loads as default ACP settings (Claude Code) with only its MCP servers and agent context kept: its LLM, tools, condenser and critic are gone after the v11 migration.
- MCP secrets are redacted in `model_dump()` unless a cipher or an expose context is given; a dumped-then-reloaded settings object without a cipher has lost the real values (`test_configured_agent_settings_mcp_config_expose_encrypted_requires_cipher`).
- `_DEFAULT_PROFILE_DIR` is computed at import time from `OH_PERSISTENCE_DIR`; set it before importing `openhands.sdk`, or pass `AgentProfileStore(base_dir=...)`.
- `ACPProviderInfo.available_models` is deprecated (removal in 1.59.0); its tests emit `DeprecatedWarning`, which is expected.
- No failing tests were found in this family's commands at 4cc0582.
