# Agent context, prompt sections and memory

An SDK user shapes what the model sees through `ACPAgent(agent_context=AgentContext(...))`. The context adds skills (triggered knowledge appended to a user message, or always-on repo skills in the system prompt), a `system_message_suffix` and `user_message_suffix`, the names and descriptions of available secrets, the current date and time, and, with `load_memory=True`, the agent-maintained `MEMORY.md` indexes from `~/.openhands/memory/` and `<workspace>/.openhands/memory/`. These dynamic parts are rendered by a registry of prompt sections (vendor files for Claude and Gemini gated by model) and handed to the ACP server as prompt text at session start (`AgentContext.to_acp_prompt_context`); the user suffix is applied by `LocalConversation` to each user message.

Source: `openhands-sdk/openhands/sdk/context/agent_context.py`, `openhands-sdk/openhands/sdk/context/memory.py`, `openhands-sdk/openhands/sdk/context/prompts/`, `openhands-sdk/openhands/sdk/agent/acp_agent.py`, `openhands-sdk/openhands/sdk/conversation/impl/local_conversation.py`

Examples: none.

## Sub-features

- `S06.context-suffixes`: `AgentContext(system_message_suffix=..., user_message_suffix=...)` appends text to the system prompt and to user messages; empty values add nothing. Unit: `tests/sdk/context/test_agent_context.py`. Example: none. Real-LLM: none.
- `S06.context-skills`: repo skills (no triggers) go into the system prompt and triggered skills into the user message whose text matches a trigger (case-insensitive), with already-activated skills skipped; `disabled_skills` drops named skills and duplicate names are rejected. Skill loading and discovery are family S07. Unit: `tests/sdk/context/test_agent_context.py`. Example: none. Real-LLM: none.
- `S06.context-secrets`: secret names and descriptions (never values) from `AgentContext(secrets=...)` and the conversation's secret registry are listed in the system prompt; raw string secrets are redacted on serialization and round-trip through a cipher. Unit: `tests/sdk/context/test_agent_context.py::test_get_system_message_suffix_with_secrets_only`, `tests/sdk/context/test_agent_context_serialization.py` Example: none. Real-LLM: none.
- `S06.context-datetime`: `current_datetime` (a `datetime` or a string; defaults to now) is rendered in the dynamic part of the system prompt. Unit: `tests/sdk/context/test_agent_context.py::test_get_system_message_suffix_with_datetime_only`, `::test_agent_context_default_datetime`. Example: none. Real-LLM: none.
- `S06.system-prompt-registry`: `AgentContext` renders its prompt text from registered dynamic sections (repo skills, memory, available skills, suffix, secrets, date and time, in that order). Unit: `tests/sdk/context/prompts/test_registry.py`, `tests/sdk/context/prompts/test_default_registry.py`, `tests/sdk/context/prompts/test_section.py`. Example: none. Real-LLM: none.
- `S06.system-prompt-model-specific`: Claude and Gemini vendor files (`claude.md`, `gemini.md`) are included only for their models (matched on the model or its canonical name; all are kept when the model is unknown). Unit: `tests/sdk/context/test_agent_context_model_specific.py`. Example: none. Real-LLM: none.
- `S06.memory-load`: with `AgentContext(load_memory=True)` the first `send_message()`/`run()` reads the user and project `MEMORY.md` indexes (user tier first) into the system prompt, truncating whole lines from the top past 6000 characters; empty, unreadable or missing files are treated as absent and never block startup; daily logs are not loaded. Unit: `tests/sdk/context/test_memory.py`, `tests/sdk/conversation/test_local_conversation_memory.py`. Example: none. Real-LLM: none.
- `S06.memory-write-path`: the loader's user-tier header names the memory directory it read (honoring `OH_PERSISTENCE_DIR`); the resolved memory text is not serialized with the `AgentContext`. Unit: `tests/sdk/context/test_memory.py::test_load_memory_user_header_reflects_persistence_dir`, `tests/sdk/context/test_agent_context_serialization.py::test_memory_context_excluded_from_serialization`. Example: none. Real-LLM: none.

## How to get to it (agent POV)

- `ACPAgent(acp_command=..., agent_context=AgentContext(...))` with `skills`, `system_message_suffix`, `user_message_suffix`, `secrets`, `current_datetime`, `disabled_skills`, `load_user_skills`, `load_public_skills`, `load_project_skills`, `load_memory`: `S06.context-*`, `S06.memory-*`. `AgentContext.get_system_message_suffix(...)` and `to_acp_prompt_context(...)` return the rendered text.
- `from openhands.sdk.context.prompts.presets import create_registry`; `create_registry().build(PromptContext(...)).dynamic` returns the context block: `S06.system-prompt-*`. Files: `~/.openhands/memory/MEMORY.md` and `<workspace>/.openhands/memory/MEMORY.md` (`S06.memory-load`). `OH_PERSISTENCE_DIR` replaces `~/.openhands`.

## Driving it

Preconditions:
- `uv sync --dev` has run; `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.

The programs under `programs/S06/` record every scripted LLM call (`recorder.py`, a `TestLLM` subclass), so checks read the exact system blocks and user messages the SDK sent. All of them except `S06/context_block` were written for the retired built-in agent, whose `Agent` and `openhands.sdk.testing.TestLLM` no longer exist, so they fail on import and must be rewritten around `ACPAgent` (for example with `programs/S21/fake_acp.py`) before these recipes can pass.

- **What the model is sent from an `AgentContext` (`S06.context-suffixes`, `S06.context-skills`, `S06.context-secrets`, `S06.context-datetime`).** A conversation whose context has an always-on skill, a keyword skill, a disabled skill, both suffixes, two secrets and a fixed date runs three scripted turns: the keyword (in another case), the keyword again, and a plain message.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S06/context_prompt \
    --check llm_calls eq 3 --check system_blocks eq 2 \
    --check static_has_sys_suffix eq false --check dynamic_has_sys_suffix eq true \
    --check repo_skill_in_dynamic eq true --check repo_skill_in_static eq false \
    --check disabled_skill_in_prompt eq false --check keyword_skill_body_in_system eq false \
    --check keyword_skill_listed eq true \
    --check secret_names_in_dynamic len-eq 2 --check secret_description_in_dynamic eq true \
    --check secret_value_sent eq false --check secret_in_plain_dump eq false \
    --check secret_in_cipher_dump eq false --check secret_after_cipher_roundtrip eq true \
    --check secret_in_persisted_state eq false \
    --check datetime_in_dynamic eq true --check datetime_in_static eq false \
    --check turn1_has_skill eq true --check turn1_has_user_suffix eq true \
    --check turn2_has_skill eq false --check turn2_has_user_suffix eq true \
    --check turn3_has_user_suffix eq true --check activated_skills len-eq 1 \
    --check activated_skills.0 eq cat-voice --check duplicate_rejected eq true \
    --check blank_user_suffix missing
  ```
  The system message has two blocks: the static prompt, then the dynamic block with the repo skill, the `<available_skills>` entry for the keyword skill, the secret names and description (never a value), the date and the suffix. The keyword skill's body arrives once, appended to the first user message that matches; the user suffix is on every turn.
- **The context block an ACP agent receives (`S06.system-prompt-registry`, `S06.system-prompt-model-specific`, `S06.memory-write-path`).** A repo with an AGENTS.md baseline and Claude and Gemini vendor files, a suffix, a secret and a fixed date are rendered for a Claude and a GPT model; then the user memory index is loaded under the run's `OH_PERSISTENCE_DIR`. No model is called, and this program does not use the retired agent.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S06/context_block \
    --check baseline_in_prompt eq true --check suffix_in_prompt eq true \
    --check secret_name_in_prompt eq true --check secret_value_in_prompt eq false \
    --check datetime_in_prompt eq true --check datetime_last eq true --check suffix_before_secrets eq true \
    --check claude_vendor_for_claude eq true --check gemini_vendor_for_claude eq false \
    --check claude_vendor_for_gpt eq false \
    --check memory_header_names_dir eq true --check memory_on_context eq true \
    --check memory_in_context_dump eq false
  ```
- **Persistent memory (`S06.memory-load`).** User and project `MEMORY.md` indexes (and a daily log) are written to disk; conversations with `AgentContext(load_memory=True)` start over them, then over an oversized user index, then over an empty project index and an unreadable user index.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S06/memory \
    --check memory_before_first_message missing --check user_in_prompt eq true \
    --check project_in_prompt eq true --check user_before_project eq true \
    --check daily_log_in_prompt eq false \
    --check memory_in_agent_context_dump eq false \
    --check memory_in_persisted_state eq false \
    --check big_first_line_kept eq false --check big_last_line_kept eq true \
    --check big_truncation_notice eq true --check big_partial_lines eq 0 --check big_kept_lines gt 50 \
    --check broken_status eq finished --check broken_has_memory_block eq false
  ```

## Gotchas

- `memory_context` is resolved at the first `send_message()`/`run()` (the workspace is not known when `AgentContext` validates), so inspecting `agent.agent_context` before that shows no memory.
- No failing tests were found in this family's commands at 4cc0582.
