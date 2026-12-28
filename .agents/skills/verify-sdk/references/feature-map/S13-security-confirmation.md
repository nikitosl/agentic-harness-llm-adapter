# Conversation secrets and masking

A Python program hands secrets to a conversation through `Conversation(secrets=...)`, `conversation.update_secrets(...)` or `AgentContext(secrets=...)`: plain strings, `StaticSecret`, `LookupSecret` URLs, or custom `SecretSource`s. The conversation's `SecretRegistry` resolves them, lists them by name in the system-prompt suffix the agent sees, exports them as env vars to the ACP agent process, and replaces every value it has resolved with `<secret-hidden>` in agent messages, streamed text and error details before callbacks or persistence see them.

Source: `openhands-sdk/openhands/sdk/secret/`, `openhands-sdk/openhands/sdk/conversation/secret_registry.py`, `openhands-sdk/openhands/sdk/conversation/base.py`, `openhands-sdk/openhands/sdk/conversation/impl/local_conversation.py`, `openhands-sdk/openhands/sdk/utils/redact.py`

Needs: `llm`

Examples: none

## Sub-features

- `S13.secret-sources`: `StaticSecret` and `LookupSecret` (URL plus headers, relative URLs resolved against the current server, `register_local_secret_resolver` short-circuits HTTP and falls back when it declines or raises) redact values and sensitive headers on dump unless exposed or encrypted with a cipher. Unit: `tests/sdk/conversation/test_secret_source.py`. Example: none. Real-LLM: none.
- `S13.secret-registry`: `SecretRegistry.update_secrets` adds or overwrites; `find_secrets_in_text` matches names case-insensitively; `get_secrets_as_env_vars(command)` resolves only referenced names (a failing source is skipped); resolved values are tracked for masking. Unit: `tests/sdk/conversation/test_secrets_manager.py`. Example: none. Real-LLM: none.
- `S13.secret-injection`: secrets from `Conversation(secrets=...)`, `update_secrets(...)` and `AgentContext.secrets` (request wins on collision) land in the conversation's registry, which the ACP agent exports as env vars to its process and lists by name in the system-prompt suffix. Unit: `tests/sdk/conversation/test_conversation_secrets_constructor.py`. Example: none. Real-LLM: none.
- `S13.mask-output`: `mask_secrets_in_output` replaces every tracked value with `<secret-hidden>`, survives a serialization round trip, tolerates and backs off failing sources; the streaming mask catches a value split across chunks. Unit: `tests/sdk/conversation/test_secrets_manager.py` (`test_mask_secrets_*`, `test_compile_stream_mask_*`). Example: none. Real-LLM: none.
- `S13.mask-models`: `mask_secrets_in_model` walks nested models, lists, sets, dicts and namedtuples, leaves non-strings, `SecretStr` and enum members alone, and keeps base64 image data (data URLs) intact while masking regular URLs. Unit: `tests/sdk/conversation/test_secret_registry_model_masking.py`. Example: none. Real-LLM: none.

## How to get to it (agent POV)

- Secrets: `Conversation(agent, secrets={"NAME": "value" | SecretSource})`, `conversation.update_secrets({...})`, `AgentContext(secrets=...)`; `openhands.sdk.secret`: `StaticSecret(value=...)`, `LookupSecret(url=..., headers=...)`, `SecretSource` (subclass `get_value`), `register_local_secret_resolver` / `unregister_local_secret_resolver`. Covers `S13.secret-*`, `S13.mask-*`.

## Driving it

Preconditions:
- `uv sync --dev` has run; `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.
- No outside service is needed for the scripted bullets: `programs/S13/secrets_run.py` serves a stand-in secrets service on `127.0.0.1`.
- `programs/S13/secrets_run.py` and `programs/S13/secret_rotation.py` still drive the retired built-in agent (the scripted `TestLLM` and the terminal tool) and must be rewritten around `ACPAgent` (for example with `programs/S21/fake_acp.py`) before these bullets can pass.

- **Secrets from source to terminal to masked output (`S13.secret-sources`, `S13.secret-registry`, `S13.secret-injection`, `S13.mask-output`, `S13.mask-models`).** The conversation gets `secrets={"API_TOKEN": ..., "LOOKED_UP": LookupSecret(...), "COUNTER": <own SecretSource>}`, `AgentContext(secrets={"API_TOKEN": "ctx-loses", "CTX_ONLY": ...})` and `update_secrets({"LATE_TOKEN": ..., "BROKEN": <500 lookup>})`. A scripted agent echoes them from the terminal and ends with a message that quotes two values.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S13/secrets_run --arg sync \
    --check sources.static_value eq static-val --check sources.static_dump eq "**********" \
    --check sources.static_exposed eq static-val --check sources.lookup_value eq val-alpha \
    --check sources.lookup_auth_sent eq "Bearer svc-key" --check sources.lookup_dump_headers.Authorization eq "**********" \
    --check sources.lookup_dump_headers.X-Trace eq t1 --check sources.lookup_cipher_hides eq true \
    --check sources.lookup_cipher_restores eq "Bearer svc-key" --check sources.relative_url eq true \
    --check sources.relative_value eq val-relative --check sources.local_resolver_value eq local-val \
    --check sources.local_resolver_http_requests eq 0 --check sources.declined_falls_back eq val-other \
    --check sources.polymorphic eq LookupSecret \
    --check registry.find_case_insensitive len-eq 2 --check registry.env_for_command.LATE_TOKEN eq late-val \
    --check registry.env_for_command.BROKEN missing --check registry.env_without_reference len-eq 0 \
    --check registry.counter_calls_before_masking eq 0 --check registry.broken_hits_after_remask eq 0 \
    --check registry.overwrite eq late-val-2 --check registry.stream_split_value eq "start <secret-hidden> end" \
    --check registry.roundtrip_masks eq "x <secret-hidden> <secret-hidden> y" \
    --check run.status eq finished --check run.token_file eq tok-abc-s13 \
    --check run.others_file eq "val-beta ctx-only-val late-val" \
    --check run.terminal_0 contains "token=<secret-hidden>" --check run.terminal_0 not-contains tok-abc-s13 \
    --check run.terminal_1 contains "<secret-hidden> <secret-hidden> <secret-hidden>" \
    --check run.agent_message eq "I found <secret-hidden> and <secret-hidden>." \
    --check run.prompt_lists len-eq 4 --check run.prompt_leaks eq false \
    --check run.persisted_leaks eq false --check run.persisted_masked eq true \
    --check models.title eq "t <secret-hidden>" --check models.inner_note eq "n <secret-hidden>" \
    --check models.inner_tags.0 eq "<secret-hidden>" --check models.items.0 eq "i <secret-hidden>" \
    --check models.mapping.k eq "v <secret-hidden>" --check models.pair.0 eq "p <secret-hidden>" \
    --check models.pair_is_namedtuple eq true --check models.count eq 7 --check models.key_untouched eq AAAAs13key \
    --check models.color_untouched eq true --check models.data_url_intact eq true \
    --check models.https_url eq "https://img.example/?k=<secret-hidden>" --check models.text eq "<secret-hidden>"
  ```
  `token.txt` holds the request's value, not the `AgentContext` one, so the request wins. The values reach the terminal, but every observation shows `<secret-hidden>`. The failing `BROKEN` lookup is skipped, and masking again inside the back-off window sends no new request.
- **A secret rotated mid-conversation (`S13.secret-registry`, `S13.mask-output`).** `programs/S13/secret_rotation.py`: `Conversation(secrets={"DEPLOY_TOKEN": "dep-v1-s13", "OAUTH_TOKEN": <own SecretSource answering oauth-v<n>-s13>})`; a scripted agent cats a file holding both first values, then `update_secrets({"DEPLOY_TOKEN": "dep-v2-s13"})` and a second run cats a file holding the new value (never named by a command), exports both names (`echo $DEPLOY_TOKEN $OAUTH_TOKEN | wc -c`), and cats the first file again.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S13/secret_rotation --check status eq finished --check observations eq 4 \
    --check before_rotation_leaks len-eq 0 --check export_wc eq 24 --check source_lookups eq 2 \
    --check new_value_leaks len-eq 0 --check previous_values_leaks len-eq 0 --check persisted_leaks len-eq 0
  ```
  Expected: every value the registry ever resolved for a name stays masked: the updated value is masked before any command names it, and after the export (which resolves `dep-v2-s13` and `oauth-v2-s13`) the earlier values are still masked, in the observations and in the persisted events. Known failure (reproduced 2026-11-20, [#7002](https://github.com/OpenHands/software-agent-sdk/issues/7002)): the first run is masked, but `new_value_leaks` is `["dep-v2-s13"]` (`update_secrets` leaves the old value cached in `_exported_values`, so `resolve_uncached_values` never resolves the new one), `previous_values_leaks` is `["dep-v1-s13", "oauth-v1-s13"]` (the export overwrites the single cached value per name), and `persisted_leaks` is `["dep-v1-s13", "dep-v2-s13", "oauth-v1-s13"]`. Fix proposed in [#7003](https://github.com/OpenHands/software-agent-sdk/pull/7003).

## Gotchas

- Masking only covers values the registry has resolved (tracked); a `LookupSecret` that was never fetched has nothing to mask yet.
- Once a command references a secret, the variable stays exported in that terminal session: a later `env` shows it, although its output is masked.
