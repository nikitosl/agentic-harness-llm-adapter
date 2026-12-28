# LLM registry, fallback, profiles and subscription login

A Python program that uses more than one model meets this family. `LLMRegistry` holds `LLM`s by `usage_id`, gives each one independent metrics, and notifies subscribers; every `LocalConversation` has its own `conversation.llm_registry`, into which it registers every LLM the agent reaches, and `conversation_stats` tracks them all, per conversation: an `LLM` object used by two conversations counts each one's usage in that conversation's stats and the total in `llm.metrics`. `LLM(fallback_strategy=FallbackStrategy(fallback_llms=[...]))` retries a call that failed with a transient error on saved profiles, in order, and records their cost under the caller's usage. `LLMProfileStore` saves and loads named `LLM` configurations as JSON (default `~/.openhands/profiles`, secrets masked unless asked for). `LLM.subscription_login(vendor="openai", model=...)` returns an `LLM` backed by a ChatGPT Plus/Pro subscription through OAuth instead of an API key.

Source: `openhands-sdk/openhands/sdk/llm/llm_registry.py`, `openhands-sdk/openhands/sdk/llm/fallback_strategy.py`, `openhands-sdk/openhands/sdk/llm/llm_profile_store.py`, `openhands-sdk/openhands/sdk/llm/provider_connection_store.py`, `openhands-sdk/openhands/sdk/llm/auth/`, `openhands-sdk/openhands/sdk/llm/llm.py`, `openhands-sdk/openhands/sdk/conversation/impl/local_conversation.py`, `openhands-sdk/openhands/sdk/conversation/conversation_stats.py`

Needs: `llm`, `network`

Examples: none.

## Sub-features

- `S03.registry-crud`: `LLMRegistry.add(llm)` keys by `usage_id` and refuses a duplicate, `get(usage_id)` returns the same instance or raises `KeyError`, `remove` and `list_usage_ids` work, and each registry has a unique id. Unit: `tests/sdk/llm/test_llm_registry.py`. Example: none. Real-LLM: none.
- `S03.registry-independent-metrics`: an `LLM` copied from another and added to a registry gets its own `Metrics` and telemetry, so costs do not double-count; independent LLMs keep their metrics. Unit: `tests/sdk/llm/test_llm_registry.py::test_llm_registry_ensures_independent_metrics_for_copied_llms`, `::test_llm_registry_ensures_independent_telemetry_for_copied_llms`, `::test_llm_registry_does_not_reset_metrics_for_independent_llms`. Example: none. Real-LLM: none.
- `S03.session-per-conversation`: one `LLM` object used as the agent's LLM of two conversations keeps their usage apart: each conversation's `conversation_stats.usage_to_metrics[usage_id]` counts only that conversation's calls, while `llm.metrics` counts every call made through the object. Unit: `tests/sdk/conversation/local/test_llm_session_isolation.py::test_conversations_sharing_an_llm_keep_their_usage_apart`, `::test_single_conversation_reports_through_the_llm_object`, `tests/sdk/llm/test_llm_session.py`. Example: none. Real-LLM: none.
- `S03.registry-stats-wiring`: the conversation subscribes `conversation_stats` to its registry, so any LLM added later (e.g. `conversation.llm_registry.add(LLM(usage_id="x"))`) shows up in `usage_to_metrics`; a failing subscriber does not break `add`. Unit: `tests/sdk/conversation/test_conversation_stats.py::test_llm_registry_notifications`, `tests/sdk/llm/test_llm_registry.py::test_llm_registry_notify_exception_handling`. Example: none. Real-LLM: none.
- `S03.agent-llm-discovery`: the conversation finds every `LLM` field reachable from the agent (including fields of a custom agent class), registers each `usage_id` once and dedupes duplicates. Unit: `tests/sdk/agent/test_agent_llms_are_discoverable.py`. Example: none. Real-LLM: none.
- `S03.fallback-transient`: after the primary exhausts its retries on a transient error (rate limit, timeout, connection, service unavailable, transient HTTP status) the fallback profiles are tried in order; the first success is returned; if all fail the primary's error is raised; each new call starts on the primary again. Chat and Responses, sync and async. Unit: `tests/sdk/llm/test_llm_fallback.py`. Example: none. Real-LLM: none.
- `S03.fallback-skip`: non-transient errors (bad request, auth, context window) and budget denials do not fall back; quota exhaustion fails over without retrying the primary. Unit: `tests/sdk/llm/test_llm_fallback.py::test_non_transient_error_skips_fallback`, `::test_budget_denial_stops_retries_and_fallbacks`, `::test_quota_exhaustion_fails_over_without_retries`. Example: none. Real-LLM: none.
- `S03.fallback-metrics`: cost and token usage of a fallback call are recorded in the caller's usage session (the primary's `llm.metrics`, and the primary's `usage_id` in `conversation_stats` when the call belongs to a conversation), and each cost entry's `model` names the model that served the call, so a fallback's entry carries the fallback model; caller kwargs and the conversation call context are forwarded to the fallback. Unit: `tests/sdk/llm/test_llm_fallback.py::test_metrics_merged_from_fallback`, `::test_fallback_forwards_caller_kwargs`, `::test_completion_fallback_receives_call_context`, `tests/sdk/llm/test_llm_fallback_sessions.py::test_fallback_preserves_caller_accounting`. Example: none. Real-LLM: none.
- `S03.fallback-profile-resolution`: `fallback_llms` names are loaded from `LLMProfileStore(profile_store_dir)` lazily on first fallback. Unit: `tests/sdk/llm/test_llm_fallback.py::test_fallback_profiles_resolved_via_store`. Example: none. Real-LLM: none.
- `S03.profile-save-load`: `LLMProfileStore(base_dir).save(name, llm)` writes `<name>.json` atomically with a schema version, `load(name)` returns the `LLM`, `list()`, `list_summaries()`, `delete()`, `rename()` work; invalid names, missing and corrupted profiles raise with the available names listed. Unit: `tests/sdk/llm/test_llm_profile_store.py`. Example: none. Real-LLM: none.
- `S03.profile-secrets`: `save` masks the API key unless `include_secrets=True`; with a `cipher` secrets are encrypted at rest and decrypted on `load`; `list_summaries` reports whether a key is set without exposing it. Unit: `tests/sdk/llm/test_llm_profile_store.py::test_save_without_secrets`, `::test_save_with_secrets`. Example: none. Real-LLM: none.
- `S03.profile-concurrency-limits`: concurrent saves and reads are serialized by a file lock, and `max_profiles` blocks new names over the limit but allows overwrites. Unit: `tests/sdk/llm/test_llm_profile_store.py::test_concurrent_saves`, `::test_concurrent_reads_and_writes`, `::test_save_with_max_profiles_blocks_over_limit`. Example: none. Real-LLM: none.
- `S03.profile-migration`: legacy OpenHands-proxy profiles are migrated on load, third-party LiteLLM-proxy profiles are kept, and a profile with a newer schema version is rejected. Unit: `tests/sdk/llm/test_llm_profile_store.py::test_load_migrates_legacy_openhands_proxy_profile`, `::test_load_rejects_newer_profile_schema_version`. Example: none. Real-LLM: none.
- `S03.provider-connections`: a profile can reference a saved provider connection (`provider_connection_id`) whose credentials are resolved at load time from a sibling `provider-connections` store. Unit: `tests/sdk/llm/test_provider_connection_store.py`, `tests/sdk/llm/test_llm_profile_store.py::test_default_provider_store_is_sibling_of_base_dir`. Example: none. Real-LLM: none.
- `S03.subscription-login`: `LLM.subscription_login(vendor="openai", model=..., auth_method="browser"|"device_code", force_login=False, open_browser=True)` runs an OAuth PKCE browser flow or a device-code flow, caches credentials under `~/.openhands/auth/`, refreshes expired tokens, asks for consent once, and returns an `LLM` pointed at the Codex Responses endpoint; models outside the supported set are rejected. Unit: `tests/sdk/llm/auth/test_openai.py`, `tests/sdk/llm/auth/test_credentials.py`. Example: none. Real-LLM: none.
- `S03.subscription-requests`: a subscription `LLM` omits parameters the Codex endpoint rejects or mishandles (`prompt_cache_retention`, `include`, `reasoning`, `temperature`, `max_output_tokens`), adds no temperature on retry, keeps `is_subscription` across serialization, and rehydrates from `LLM.load_from_env`. Unit: `tests/sdk/llm/test_subscription_mode.py`, `tests/sdk/test_settings.py::test_llm_load_from_env_rehydrates_subscription_runtime`. Example: none. Real-LLM: none.

## How to get to it (agent POV)

- `LLMRegistry()` from `openhands.sdk`: `add`, `get`, `remove`, `list_usage_ids`, `subscribe`; `conversation.llm_registry` is the conversation's own instance. `conversation.conversation_stats.usage_to_metrics[usage_id]` is the conversation's ledger for a role and `llm.metrics` the LLM object's own. Covers `S03.registry-*`, `S03.agent-llm-discovery`, `S03.session-per-conversation`.
- `LLM(..., fallback_strategy=FallbackStrategy(fallback_llms=["p1", "p2"], profile_store_dir=...))` with `FallbackStrategy` from `openhands.sdk.llm`. Covers `S03.fallback-*`.
- `LLMProfileStore(base_dir=None)` from `openhands.sdk`: `save(name, llm, include_secrets=False, cipher=None)`, `load(name, cipher=None)`, `list()`, `list_summaries()`, `delete()`, `rename()`; default directory `$OH_PERSISTENCE_DIR/profiles` or `~/.openhands/profiles`. Covers `S03.profile-*`, `S03.provider-connections`.
- `LLM.subscription_login(...)`; files in `~/.openhands/auth/` (credentials, consent marker). Covers `S03.subscription-*`.
- Env vars: `OH_PERSISTENCE_DIR` (moves profiles and auth; must be set before importing `openhands.sdk`).

## Driving it

Preconditions:
- `uv sync --dev` has run; `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.

Every model in the scripted bullets is a real `LLM` answering from its own local endpoint (`programs/S02/fake_provider.py`), so the programs can tell which model served each call and what it cost. Profiles go to the run's private `$OH_PERSISTENCE_DIR/profiles`, never the caller's `~/.openhands`.

- **The registry (`S03.registry-crud`, `S03.registry-independent-metrics`, `S03.registry-stats-wiring`).** Add, get, duplicate, remove; a copied LLM must get its own metrics, a pre-spent LLM keeps its metrics, and a subscriber that raises does not break `add`. No recipe: `programs/S03/routing.py` imports the removed built-in `Agent` and terminal tool at the top; the unit tests above cover it.
- **Stats follow the conversation's registry (`S03.registry-stats-wiring`).** A priced LLM added to `conversation.llm_registry` after the first message must show up in `conversation_stats` and in the combined cost; one added before the first message does not ([#5639](https://github.com/OpenHands/software-agent-sdk/issues/5639), see Gotchas). No recipe: `programs/S02/conversation_stats.py` builds the removed built-in `Agent`; the unit tests above cover it.
- **One LLM object in two conversations (`S03.session-per-conversation`).** The same priced `LLM` as the agent's LLM of two conversations must count each conversation's calls in its own `conversation_stats` and every call in `llm.metrics`. No recipe: `programs/S03/switching.py` builds the removed built-in `Agent`; the unit tests above cover it.
- **Every LLM the agent reaches is registered (`S03.agent-llm-discovery`).** Registration happens on the first message; every `LLM` field of the agent gets one slot, and two fields that share a `usage_id` get one. No recipe: `programs/S03/routing.py` builds the removed built-in `Agent`, router and condenser; the unit tests above cover it.
- **Fallback (`S03.fallback-transient`, `S03.fallback-skip`, `S03.fallback-metrics`, `S03.fallback-profile-resolution`).** A rate-limited primary with two fallback profiles must answer from the first fallback that succeeds and start the next call on the primary again; a bad request and a budget denial must not fall back, quota exhaustion fails over at once, and the fallback's cost lands in the caller's usage with the fallback's model on the cost entry. No recipe: `programs/S03/routing.py` imports the removed built-in `Agent` and terminal tool at the top; the unit tests above cover it.
- **The profile store (`S03.profile-save-load`, `S03.profile-secrets`, `S03.profile-concurrency-limits`, `S03.profile-migration`).**
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S03/profiles --arg crud \
    --check files len-eq 2 --check tmp_leftovers eq 0 --check schema_version eq 1 \
    --check loaded_model eq openai/gpt-4o-mini --check loaded_temperature eq 0.1 --check summaries len-eq 2 \
    --check after_rename contains bold.json --check after_delete len-eq 1 \
    --check invalid_name contains "Invalid profile name" --check missing contains "Available profiles: fast" \
    --check corrupted contains "Failed to load profile"
  control-sdk program S03/profiles --arg secrets \
    --check masked_has_secret eq false --check masked_loaded_key missing \
    --check plain_has_secret eq true --check plain_loaded_key eq sk-profile-secret \
    --check encrypted_has_secret eq false --check encrypted_loaded_key eq sk-profile-secret \
    --check summaries.plain eq true --check summaries.masked eq false --check summaries_expose_secret eq false
  control-sdk program S03/profiles --arg concurrency \
    --check errors len-eq 0 --check reads_ok eq true --check profiles len-eq 5 --check tmp_leftovers eq 0 \
    --check over_limit_is_profile_limit eq true --check overwrite_error missing --check limited_profiles len-eq 2
  control-sdk program S03/profiles --arg migration \
    --check legacy_model eq openhands/claude-opus-5 --check legacy_base_url missing \
    --check thirdparty_model eq litellm_proxy/claude-opus-5 --check thirdparty_base_url eq https://litellm.example.com/ \
    --check future_error contains "newer than supported"
  ```
- **Provider connections (`S03.provider-connections`).** A profile that names a saved connection; the connection's key is rotated, then deleted.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S03/profiles --arg connections \
    --check stored_api_key missing --check stored_connection_id eq conn1 \
    --check loaded_key eq sk-shared-connection --check loaded_base_url eq https://anthropic.example.com \
    --check rotated_key eq sk-rotated --check dangling_error contains ProviderConnectionNotFound \
    --check sibling_dir_default eq true
  ```
- **Subscription access without a fresh login (`S03.subscription-login`, `S03.subscription-requests`).** Cached, unexpired credentials in `$OH_PERSISTENCE_DIR/auth`; the returned LLM's requests go to a local Responses endpoint.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S03/subscription \
    --check login_error missing --check is_subscription eq true --check model eq openai/gpt-5.5 \
    --check base_url eq https://chatgpt.com/backend-api/codex --check stream eq true \
    --check unsupported_model_error contains "not supported for subscription access" \
    --check forced_login_error contains "consent has not been previously acknowledged" \
    --check requests.text eq "codex reply" --check requests.count eq 2 \
    --check requests.omitted_everywhere len-eq 5 --check requests.store eq false \
    --check requests.authorization_uses_cached_token eq true --check requests.originator eq codex_cli_rs \
    --check serialized.is_subscription eq true --check serialized.token_in_dump eq false \
    --check from_env.is_subscription eq true --check from_env.model eq openai/gpt-5.5
  ```
  `temperature`, `max_output_tokens`, `include`, `reasoning` and `prompt_cache_retention` stay off every request, the retry after a 429 included.
- **Interactive subscription login (`S03.subscription-login`), blocked.** Needs a ChatGPT Plus/Pro account and an interactive browser or device-code login; token refresh needs the real OpenAI auth endpoint.

## Gotchas

- Fallback only triggers after the primary's own retries are exhausted (`num_retries=5`, backoff up to 64 s), so forcing a fallback by pointing the primary at a dead endpoint is slow; lower `num_retries` and `retry_*_wait` on the primary.
- `OH_PERSISTENCE_DIR` is read into module-level constants at import time; setting it after `import openhands.sdk` has no effect on the default profile directory.
- An LLM added to `conversation.llm_registry` before the first `send_message` is not tracked in `conversation_stats` (the stats subscribe to the registry on the first message, with no replay); add extra LLMs after the first message.
- `LLMProfileStore.list()` returns file names with the `.json` suffix, while `load`/`delete` take the bare name.
- `prompt_cache_key` is only sent for models LiteLLM marks as supporting it (sent for `gpt-4.1`, not for `gpt-4o-mini`), so whether the key appears at all depends on the model.
