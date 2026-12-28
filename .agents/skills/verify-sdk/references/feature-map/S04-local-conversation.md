# Local conversation lifecycle

A Python program calls `Conversation(agent=..., workspace=...)` with a local workspace (a path string or `LocalWorkspace`) and gets a `LocalConversation` that runs the agent in the same process. Around the step loop (family S01) it owns the conversation's lifecycle: a stable `conversation.id`, optional on-disk persistence under `persistence_dir/<id.hex>/` (`base_state.json` plus one `events/event-NNNNN-<event_id>.json` per event) that a second `Conversation(..., persistence_dir=..., conversation_id=same_id)` reloads and continues, `pause()` from another thread, `arun()` on an asyncio loop with `interrupt()` cancelling mid-LLM-call, `update_secrets(...)` whose values reach the agent's environment and are masked in its output, `fork()` into an independent copy or a branch from a chosen event, and `close()`. Helpers next to it read results out of a finished conversation: `get_agent_final_response(events)`, `conversation.conversation_stats` (per-`usage_id` LLM metrics), `generate_title()`, and `run_goal(...)`, which re-prompts the agent until a second judge LLM agrees an objective is complete.

Source: `openhands-sdk/openhands/sdk/conversation/conversation.py`, `openhands-sdk/openhands/sdk/conversation/impl/local_conversation.py`, `openhands-sdk/openhands/sdk/conversation/base.py`, `openhands-sdk/openhands/sdk/conversation/state.py`, `openhands-sdk/openhands/sdk/conversation/persistence_const.py`, `openhands-sdk/openhands/sdk/conversation/cancellation.py`, `openhands-sdk/openhands/sdk/conversation/secret_registry.py`, `openhands-sdk/openhands/sdk/conversation/goal/`, `openhands-sdk/openhands/sdk/conversation/response_utils.py`, `openhands-sdk/openhands/sdk/conversation/conversation_stats.py`, `openhands-sdk/openhands/sdk/conversation/title_utils.py`, `openhands-sdk/openhands/sdk/conversation/types.py`, `openhands-sdk/openhands/sdk/secret/`, `openhands-sdk/openhands/sdk/utils/async_utils.py`

Needs: `llm`

Examples: `examples/01_standalone_sdk/01_hello_world.py`

## Sub-features

- `S04.factory`: `Conversation(...)` returns a `LocalConversation` for a path string, a `Path` or a `LocalWorkspace`, and `persistence_dir` accepts a string or a `Path`. Unit: `tests/sdk/conversation/local/test_conversation_path_types.py`. Example: `examples/01_standalone_sdk/01_hello_world.py`. Real-LLM: none.
- `S04.conversation-id`: each conversation gets a unique UUID, a passed `conversation_id` is kept and persisted, and the id pins the LLM prompt-cache key. Unit: `tests/sdk/conversation/local/test_conversation_id.py`. Example: none. Real-LLM: none.
- `S04.persist-events`: with `persistence_dir`, every event is written as `events/event-NNNNN-<id>.json` and base state as `base_state.json` under `<persistence_dir>/<id.hex>/`, incrementally; on load, an empty, invalid or missing event file makes the reload fail with an error naming the file or event. Unit: `tests/sdk/conversation/local/test_state_serialization.py`, `tests/sdk/conversation/local/test_conversation_core.py`, `tests/cross/test_persistence_dir_call_sites.py`. Example: none. Real-LLM: none.
- `S04.resume`: a new `Conversation` with the same `persistence_dir` and `conversation_id` reloads the events and state and continues the dialogue with full memory. Unit: `tests/sdk/conversation/local/test_state_serialization.py::test_conversation_state_persistence_save_load`. Example: none. Real-LLM: none.
- `S04.ask-agent-usage-saved`: with a `persistence_dir`, the usage of a `conversation.ask_agent(...)` call (`conversation_stats.usage_to_metrics["ask-agent-llm"]`) is written to `base_state.json` when the call returns, so a conversation reloaded from that directory counts it. Unit: **none (untested)**. Example: none. Real-LLM: none.
- `S04.resume-agent-compat`: on resume, changing the agent class fails (`Agent.verify` raises `ValueError`); any other change (LLM, skills, MCP config) succeeds and the runtime agent is used as is. Unit: `tests/sdk/conversation/local/test_state_serialization.py::test_agent_verify_allows_different_llm`, `::test_agent_verify_different_class_raises_error`. Example: none. Real-LLM: none.
- `S04.custom-file-store`: an injected `FileStore` takes precedence over `persistence_dir` for where state is written, while `persistence_dir` is still reported. Unit: `tests/sdk/conversation/local/test_custom_file_store.py`. Example: none. Real-LLM: none.
- `S04.callbacks`: `callbacks=[...]` receive every event after the default callback has persisted it; a persistence failure blocks downstream callbacks. Unit: `tests/sdk/conversation/local/test_conversation_default_callback.py`. Example: none. Real-LLM: none.
- `S04.run-error`: an exception inside `run()` surfaces as `ConversationRunError` that names the conversation id, the persistence dir and the issue URL, and emits one `ConversationErrorEvent` (no duplicate when the agent already emitted one). Unit: `tests/sdk/conversation/local/test_run_exception_includes_conversation_id.py`. Example: none. Real-LLM: none.
- `S04.close`: `close()` runs the SessionEnd hooks and closes the agent (an ACP agent's subprocess), is idempotent, unregisters its atexit hook, and persisted files stay with `delete_on_close=False`; `__del__` also closes. Unit: `tests/sdk/conversation/test_atexit_cleanup.py`, `tests/sdk/conversation/local/test_conversation_core.py::test_close_propagates_agent_failure_and_allows_retry`. Example: none. Real-LLM: none.
- `S04.pause`: `pause()` from another thread moves RUNNING or IDLE to PAUSED, emits exactly one `PauseEvent`, takes effect between steps (not mid-LLM-call), and a later `run()` resumes. Unit: `tests/sdk/conversation/local/test_conversation_pause_functionality.py`, `tests/sdk/conversation/local/test_agent_status_transition.py::test_execution_status_transitions_to_running_from_paused`. Example: none. Real-LLM: none.
- `S04.pause-during-startup`: a `pause()` from another thread that arrives after `run()` was called but while `run()` is still making the agent ready (plugins, MCP servers; the first `run()` of a conversation restored from `persistence_dir`) keeps the status PAUSED, makes no LLM call, and the next `run()` resumes; a conversation already PAUSED when `run()` is called is resumed by it. Unit: `tests/sdk/conversation/local/test_conversation_pause_functionality.py::TestPauseFunctionality::test_stop_during_run_startup_is_not_resumed`, `::TestPauseFunctionality::test_stop_during_arun_startup_is_not_resumed`, `::TestPauseFunctionality::test_pause_racing_resume_of_paused_conversation_is_kept`. Example: none. Real-LLM: none.
- `S04.async-callback`: `AsyncCallbackWrapper(coro, loop)` lets a synchronous `run()` in an executor thread deliver events to a coroutine on the main loop. Unit: `tests/sdk/utils/test_async_utils.py`. Example: none. Real-LLM: none.
- `S04.arun-interrupt`: `await conversation.arun()` uses the async LLM path; `interrupt()` (safe from a signal handler or another thread) cancels it at once, even mid-LLM-call, sets PAUSED, emits an `InterruptEvent`, does not raise `CancelledError`, and the conversation can be resumed; with no `arun()` in flight it falls back to `pause()`. Unit: `tests/sdk/conversation/test_interrupt.py`. Example: none. Real-LLM: none.
- `S04.arun-pause-persisted`: with a `persistence_dir`, a `pause()` made from another thread while `arun()` waits on the model returns at once and is in `base_state.json` (`execution_status: paused`) at once, before the model call returns; `arun()` then stops PAUSED after that call and a later `run()` finishes. Unit: `tests/sdk/conversation/test_interrupt.py`. Example: none. Real-LLM: none.
- `S04.cancel-token`: each `run()`/`arun()` gets a fresh `CancellationToken` that `interrupt()` sets before cancelling, so pending parallel tool calls are skipped. Unit: `tests/sdk/conversation/test_interrupt.py::test_interrupt_sets_cancel_token`, `::test_execute_batch_skips_all_on_pre_cancelled_token`. Example: none. Real-LLM: none.
- `S04.secrets-update`: `update_secrets({...})` accepts plain strings and `SecretSource` objects (resolved on first use, which is the first command output the conversation masks, then cached), overwrites existing keys, and hands the values to the agent's environment (the ACP agent passes them to its subprocess). Unit: `tests/sdk/conversation/test_secrets_manager.py`, `tests/sdk/conversation/test_secret_source.py`. Example: none. Real-LLM: none.
- `S04.secrets-constructor`: `Conversation(secrets={...})` seeds the same registry at construction, for static and callable values. Unit: `tests/sdk/conversation/test_conversation_secrets_constructor.py`. Example: none. Real-LLM: none.
- `S04.secrets-masking`: secret values in the agent's output are replaced by `<secret-hidden>` (`SecretRegistry.mask_secrets_in_output`, applied by the ACP agent to tool output and streamed text). Unit: `tests/sdk/conversation/test_secrets_manager.py`, `tests/sdk/conversation/test_secret_registry_model_masking.py`. Example: none. Real-LLM: none.
- `S04.fork`: `fork()` deep-copies the conversation under a new id (or `conversation_id=`), starts IDLE, leaves the source untouched, resets metrics unless `reset_metrics=False`, accepts `agent=` and `tags=` (`title=` is deprecated and ignored), shares the workspace, and persists so the fork survives a reload. Unit: `tests/sdk/conversation/local/test_fork.py`. Example: none. Real-LLM: none.
- `S04.fork-keeps-secrets`: `fork()` of a `LocalConversation(..., cipher=...)` with a `persistence_dir` creates the fork with the source's cipher and copies the source's conversation secrets (`secrets=`, `update_secrets`), so the fork's `base_state.json` holds the LLM api key and every secret encrypted (not redacted); `LocalConversation(agent=None, conversation_id=fork_id, cipher=...)` reopens the fork with the real key and secrets, and it runs. Without a cipher the fork's key stays redacted on disk. Since [#5765](https://github.com/OpenHands/software-agent-sdk/pull/5765) ([#5465](https://github.com/OpenHands/software-agent-sdk/issues/5465)). Unit: `tests/sdk/conversation/local/test_fork.py::test_fork_keeps_source_cipher_for_persisted_secrets`, `::test_fork_without_cipher_still_redacts_secrets`, `tests/agent_server/test_conversation_service.py::TestConversationTreeForkAndNavigate::test_cipher_backed_fork_resumes_with_credentials`. Example: none. Real-LLM: none.
- `S04.cipher-any-key`: `Cipher(key)` accepts any key string, including one whose SHA-256 in standard base64 holds `+` or `/` (64 `a`s): a `LocalConversation(..., cipher=Cipher(key))` stores its LLM api key and conversation secrets encrypted in `base_state.json`, and a conversation reopened with the same key gets the real values and runs. Unit: `tests/sdk/utils/test_cipher.py::test_cipher_accepts_secret_keys_with_standard_base64_derived_chars`, `::test_cipher_decrypts_tokens_created_with_legacy_standard_base64_derivation`, `::test_cipher_rotation_accepts_previous_key_with_standard_base64_chars`. Example: none. Real-LLM: none. The agent-server twin is `F18.secret-key-any-value`.
- `S04.fork-branch`: events carry parent ids forming a tree; `fork(from_event_id=...)` copies only that branch, and `navigate_to(event_id)` moves HEAD so the next event starts a sibling branch (`None` empties the active branch). Unit: `tests/sdk/conversation/local/test_conversation_tree.py`. Example: none. Real-LLM: none.
- `S04.goal-loop`: `run_goal(conversation, objective, judge_llm, max_iterations=N)` sends the objective, runs, asks the judge LLM for a verdict, re-prompts with the missing items, and returns a `GoalOutcome` with status `"complete"` or `"capped"`, the iteration count and the verdict. Unit: `tests/sdk/conversation/goal/`. Example: none. Real-LLM: none.
- `S04.final-response`: `get_agent_final_response(conversation.state.events)` returns the text of whichever came last of the agent's `finish` call and its plain-text `MessageEvent`, else `""`. Unit: `tests/sdk/conversation/test_agent_final_response.py`. Example: none. Real-LLM: none.
- `S04.stats`: `conversation.conversation_stats` keeps `Metrics` per LLM `usage_id`, combines them with `get_combined_metrics()`, restores them on resume, and stats update events carry a snapshot rather than the full history. Unit: `tests/sdk/conversation/test_conversation_stats.py`, `tests/sdk/conversation/test_stats_update_event_snapshot.py`. Example: none. Real-LLM: none.
- `S04.title-and-tags`: `generate_title(llm=None, max_length=50)` asks an LLM (the agent's by default) for a title from the first user message, falls back to truncation on error, and strips reasoning text; `tags={...}` keys must be lowercase alphanumeric. Unit: `tests/sdk/conversation/test_generate_title.py`, `tests/sdk/conversation/test_tags.py`. Example: none. Real-LLM: none.
- `S04.conversation-sender`: `conversation_sender(conversation_id)` (`openhands.sdk.conversation.types`) is `CONVERSATION_SENDER_PREFIX` (`"conversation:"`) plus the id's hex; `send_message(text, sender=...)` records it on the saved user `MessageEvent`, a plain `send_message` records no sender, and both survive a reload from `persistence_dir`. Unit: **none (untested)** in the SDK; `tests/agent_server/test_event_router.py` covers the server's use of it. Example: none. Real-LLM: none.

## How to get to it (agent POV)

- `Conversation(agent, workspace=..., persistence_dir=None, conversation_id=None, callbacks=None, secrets=None, delete_on_close=True, tags=None, ...)` in `openhands.sdk`: `S04.factory`, `S04.conversation-id`, `S04.persist-events`, `S04.resume`, `S04.resume-agent-compat`, `S04.callbacks`, `S04.secrets-constructor`, `S04.title-and-tags`. The step-loop arguments (`max_iteration_per_run`, `max_budget_per_run`) belong to S01.
- On disk: `<persistence_dir>/<conversation_id.hex>/base_state.json` and `.../events/event-NNNNN-<event_id>.json` (`persistence_const.py`): `S04.persist-events`, `S04.resume`, `S04.ask-agent-usage-saved` (`stats.usage_to_metrics` in `base_state.json`). `ConversationState.create(..., file_store=...)` / `LocalConversation(..., file_store=...)`: `S04.custom-file-store`.
- `conversation.run()`, `conversation.pause()`, `await conversation.arun()`, `conversation.interrupt()`, `conversation.cancel_token`: `S04.pause`, `S04.pause-during-startup`, `S04.arun-interrupt`, `S04.arun-pause-persisted`, `S04.cancel-token`. `openhands.sdk.utils.async_utils.AsyncCallbackWrapper`: `S04.async-callback`.
- `conversation.update_secrets({...})`, `openhands.sdk.secret.SecretSource` (subclass with `get_value()`), `StaticSecret`, `LookupSecret`: `S04.secrets-*`.
- `conversation.fork(conversation_id=, agent=, title=, tags=, reset_metrics=True, from_event_id=)`, `conversation.navigate_to(event_id)`: `S04.fork`, `S04.fork-branch`; `LocalConversation(..., cipher=Cipher(key))` (`openhands.sdk.utils.cipher`; the `Conversation` factory does not take a cipher): `S04.fork-keeps-secrets`, `S04.cipher-any-key`.
- `openhands.sdk.conversation.goal.run_goal`, `GoalController`, `judge_goal`: `S04.goal-loop`.
- `openhands.sdk.conversation.types.conversation_sender`, `CONVERSATION_SENDER_PREFIX`, `conversation.send_message(..., sender=...)`: `S04.conversation-sender`.
- `openhands.sdk.conversation.response_utils.get_agent_final_response`: `S04.final-response`. `conversation.conversation_stats` / `conversation.state.stats`: `S04.stats`. `conversation.generate_title()`: `S04.title-and-tags`. `conversation.close()`: `S04.close`.
- Example 01 builds its agent with `ACPAgentSettings(acp_server="codex").create_agent()` and needs that ACP server's login.

## Driving it

Preconditions:
- `uv sync --dev` has run; `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.
- Live bullets: `DEEPSEEK_API_KEY` exported.

Scripted bullets use the SDK's `TestLLM` (`--script`, or `make_llm(script=...)` in the `programs/S04/` programs), so the real conversation, real tools and real files on disk run with no key. Where cost or the request the model receives matters, the program points a priced `LLM` at `programs/S02/fake_provider.py`. Every `control-sdk conversation` command reopens the conversation from `persistence_dir` (the run's `conversations/`), so each command after `new` is itself a resume.

- **Factory and ids (`S04.factory`, `S04.conversation-id`).** A path and a `LocalWorkspace` both give a `LocalConversation`, ids are fresh UUID4s, a chosen id is kept and written to `base_state.json` and the id is the prompt-cache key the LLM sends.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg factory \
    --check path_type eq LocalConversation --check local_workspace_type eq LocalConversation \
    --check ids_differ eq true --check id_is_uuid4 eq true --check chosen_id_kept eq true \
    --check persisted_id exists
  control-sdk program S03/switching --arg profile --check prompt_cache_key_is_conversation_id eq true
  ```
- **The on-disk layout, written event by event (`S04.persist-events`, `S04.resume`, `S04.callbacks`).** Through `control-sdk`, then from a program whose callback looks for each event's file as the event arrives.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  CID=$(control-sdk conversation new --script S01/run_to_finish.json --field id)
  control-sdk conversation send "$CID" --text "Write result.txt" --run --check execution_status eq finished
  control-sdk conversation state "$CID" --check event_count eq 5 --check event_files eq 5 \
    --check last_agent_message eq "result.txt now says done."
  control-sdk exec --expect-output event-00000- --expect-output event-00004- -- find ../conversations -name "event-*.json"
  control-sdk exec --expect-output base_state.json -- find ../conversations -name base_state.json
  control-sdk program S04/lifecycle --arg persist \
    --check folder_is_id_hex eq true --check base_state eq true --check event_files eq 6 --check events_in_state eq 6 \
    --check names_match eq true --check numbered_in_order eq true --check files_follow_event_ids eq true \
    --check callback_saw_file_every_time eq true --check files_grew_one_by_one eq true --check status eq finished
  ```
- **Damaged event files (`S04.persist-events`).** A finished conversation is reopened after one change at a time to its `events/` folder: an empty file (what an interrupted write leaves), invalid JSON, a deleted file. The conversation reopens every time without an error: a deleted file is skipped and the other events reload; an empty or invalid file is read as a `ConversationErrorEvent` stand-in (code `UnreadableEventFile`) in the same place, so the event count is unchanged (`S05.event-log-recovery`).
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg corrupt \
    --check events_before eq 6 --check intact.events eq 6 \
    --check empty_middle.error missing --check empty_middle.events eq 6 --check empty_last.error missing --check empty_last.events eq 6 \
    --check invalid_json_middle.error missing --check invalid_json_middle.events eq 6 \
    --check missing_middle.error missing --check missing_middle.events eq 5 \
    --check missing_last.error missing --check missing_last.events eq 5
  ```
- **Resume with memory (`S04.resume`).** A conversation is closed and deleted, a new `Conversation` with the same `persistence_dir` and id reloads it, and the next request to the model carries the first turn.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg resume \
    --check events_reloaded eq 3 --check status_after_load eq finished \
    --check second_request_has_first_turn eq true --check second_request_has_first_reply eq true \
    --check system_prompts_sent eq 1 --check replies.1 eq "The code word was PLUM." \
    --check status eq finished --check events_after eq 5
  ```
- **`ask_agent` usage on disk and after a reload (`S04.ask-agent-usage-saved`).** A persisted conversation on a priced model (0.14 per call) finishes one turn, then answers one `ask_agent`. The program reads the stats in memory and in `base_state.json` right after the ask, then opens a new `Conversation` on a copy of the persistence directory taken at that moment.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg ask-usage \
    --check status eq finished --check answer eq "A side answer." --check requests eq 2 \
    --check disk_after_turn.agent.cost eq 0.14 \
    --check memory_after_ask.agent.cost eq 0.14 --check memory_after_ask.ask-agent-llm.cost eq 0.14 \
    --check disk_after_ask.agent.cost eq 0.14 --check disk_after_ask.ask-agent-llm.cost eq 0.14 \
    --check reloaded.ask-agent-llm.cost eq 0.14 --check reloaded_combined_cost eq 0.28
  ```
  Expected: the ask's 0.14 is under `ask-agent-llm` in memory, in `base_state.json` and in the reloaded conversation, whose combined cost is 0.28.
- **Which agent changes a resume accepts (`S04.resume-agent-compat`).** Changing the agent class fails; changing the LLM works.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg compat \
    --check change_agent_class contains "persisted agent is of type" \
    --check change_llm eq finished
  ```
- **An injected `FileStore` (`S04.custom-file-store`).** `LocalConversation(file_store=InMemoryFileStore(), persistence_dir=...)` writes only to the store, still reports the directory, and a second conversation reloads from the store.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg file-store \
    --check store_has_base_state eq true --check store_event_files eq 6 --check nothing_on_disk eq true \
    --check reported_persistence_dir matches "lifecycle-file-store/[0-9a-f]{32}$" --check reloaded_from_store eq 6
  ```
- **Callbacks (`S04.callbacks`).** User callbacks run in list order after the event is stored; an event whose write fails reaches no callback.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg callbacks \
    --check order_first_event.0 eq first --check order_first_event.1 eq second \
    --check consistent_order eq true --check every_event_delivered eq true \
    --check persisted_before_user_callback eq true \
    --check failed_write_error contains "disk full" --check delivered_before_failure len-eq 2 --check delivered_after_failure len-eq 0
  ```
- **An exception inside `run()` (`S04.run-error`).** The model raises a plain `RuntimeError` (persisted conversation) and an `LLMAuthenticationError` (in memory).
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg run-error \
    --check plain_exception.raised eq ConversationRunError --check plain_exception.names_id eq true \
    --check plain_exception.names_persistence_dir eq true --check plain_exception.has_issue_url eq true \
    --check plain_exception.original eq RuntimeError --check plain_exception.error_events eq 1 \
    --check plain_exception.codes.0 eq RuntimeError --check plain_exception.status eq error \
    --check llm_error.raised eq ConversationRunError --check llm_error.persistence_dir missing \
    --check llm_error.error_events eq 1 --check llm_error.codes.0 eq LLMAuthenticationError
  ```
- **Close (`S04.close`).** `close()` closes the agent, a second `close()` is a no-op, the object can be collected afterwards, `__del__` closes, and persisted files stay in every case (also with `delete_on_close=False`).
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/lifecycle --arg close \
    --check second_close_error missing \
    --check collected_after_close eq true --check persisted_files_kept eq true \
    --check keep_files_kept eq true
  ```
- **Pause (`S04.pause`).** A run of four `sleeper` steps is paused from another thread after the first observation; a pause while idle; a pause while an LLM call is in flight waits for that call and its action, then stops; `run()` resumes each time.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/control --arg pause \
    --check idle_pause_status eq paused --check idle_pause_events eq 1 \
    --check status_after_pause eq paused --check pause_events eq 2 --check steps_before_stop lt 4 \
    --check status_after_resume eq finished --check steps_after_resume eq 5 --check script_left eq 0
  control-sdk program S04/control --arg pause-mid-call \
    --check status eq paused --check pause_returned_after_s gt 0.5 --check llm_calls eq 1 \
    --check actions eq 1 --check observations eq 1 --check pause_events eq 1 --check status_after_resume eq finished
  ```
- **A pause while `run()` is starting (`S04.pause-during-startup`).** A conversation restored from `persistence_dir` whose agent has a stdio MCP server (`S09/mcp_server.py --slow-start 2`) runs in a thread; `pause()` follows 0.5 s later, while `run()` is still starting the server. The status read under the state lock right after `pause()`, the status when `run()` returns, the LLM calls made after the pause, then a second `run()`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/pause_during_startup \
    --check status_after_restore eq idle --check status_after_pause eq paused --check pause_events eq 1 \
    --check status_after_run eq paused --check llm_calls_after_pause eq 0 \
    --check status_after_resume eq finished --check llm_calls_total eq 1 --check script_left eq 0
  ```
  Expected: `run()` returns PAUSED without calling the model, and the second `run()` makes the one call and finishes. The agent-server twin is `F05.pause-during-startup` (`POST /pause` or `/interrupt` while `POST /run` starts a cold agent).
- **An async program (`S04.async-callback`).** `run()` in an executor thread, events delivered to a coroutine on the main loop through `AsyncCallbackWrapper`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/control --arg async-callback \
    --check status eq finished --check run_thread_is_main eq false \
    --check received eq 6 --check events_in_state eq 6 --check callbacks_on_main_thread eq true
  ```
- **`arun()` and `interrupt()` (`S04.arun-interrupt`).** The model takes 30 s per call; `interrupt()` from another thread stops `arun()` at once without raising, then `run()` finishes the script. With no `arun()` in flight (idle, or a synchronous `run()`), `interrupt()` is a `pause()`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/control --arg interrupt \
    --check stopped_after_s lt 5 --check raised len-eq 0 --check status eq paused --check interrupt_events eq 1 \
    --check script_left_after_interrupt eq 2 --check status_after_resume eq finished --check script_left_after_resume eq 0 \
    --check idle_interrupt.status eq paused --check idle_interrupt.pause_events eq 1 --check idle_interrupt.interrupt_events eq 0 \
    --check sync_interrupt.status eq paused --check sync_interrupt.pause_events eq 1 --check sync_interrupt.interrupt_events eq 0
  ```
- **A pause during `arun()` is on disk at once (`S04.arun-pause-persisted`).** A persisted conversation whose model takes 3 s per call runs under `arun()`; `pause()` from another thread while the first call is in flight, with `base_state.json` read before the pause, right after it and after `arun()` returns; then `run()` resumes.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/control --arg arun-pause-persisted \
    --check disk_status_before_pause eq running --check pause_returned_after_s lt 1 \
    --check disk_status_mid_call eq paused --check model_call_still_in_flight eq true \
    --check status eq paused --check disk_status_after_arun eq paused \
    --check llm_calls eq 1 --check pause_events eq 1 \
    --check status_after_resume eq finished --check disk_status_after_resume eq finished
  ```
- **The cancellation token (`S04.cancel-token`).** One step with four 1-second `sleeper` calls, `tool_concurrency_limit=1`, interrupted during the first: the token is cancelled and the other three never start; the next run gets a new token.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/control --arg cancel-token \
    --check status eq paused --check token_cancelled eq true --check calls_started len-eq 1 --check calls_started.0 eq call-0 \
    --check interrupt_events eq 1 --check second_token_is_new eq true --check second_token_cancelled eq false \
    --check status_after_resume eq finished
  ```
- **Secrets (`S04.secrets-update`, `S04.secrets-constructor`, `S04.secrets-masking`).** `update_secrets` with a string and a `SecretSource` subclass, a key overwritten, and `Conversation(secrets=...)`; the agent echoes them in the terminal.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/secret_env \
    --check unreferenced eq "no secrets referenced here" --check static eq "token=<secret-hidden>" \
    --check from_source eq "fn=<secret-hidden>" --check length_of_value eq 22 \
    --check rotated eq "rotated=<secret-hidden>" --check length_after_rotation eq 25 \
    --check constructor eq "api=<secret-hidden> src=<secret-hidden>" \
    --check values_in_observations eq false --check values_on_disk eq false --check names_on_disk eq true \
    --check lookups_at_each_observation.0 eq 1 --check plain_callable contains "Invalid SecretValue"
  ```
  The lengths (22, then 25 after the overwrite) prove the real values reached the shell while the text the agent saw stayed masked.
- **Fork (`S04.fork`).** A priced source run (0.28) is forked with tags, another agent and a title, which is accepted and ignored; the fork continues while the source stays as it was; a second fork keeps metrics and a chosen id; the fork reloads from disk.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/views --arg fork \
    --check new_id eq true --check copied_events eq 6 --check fork_status eq idle \
    --check title missing --check tags.team eq verify --check fork_model eq openai/gpt-4.1-mini \
    --check source_cost eq 0.28 --check fork_cost_before_run eq 0 --check kept_metrics_cost eq 0.28 \
    --check chosen_id_kept eq true --check fork_events_after_run eq 9 --check source_events_after_fork_run eq 6 \
    --check fork_request_had_source_history eq true --check same_workspace eq true \
    --check fork_on_disk eq true --check reloaded_fork_events eq 9 --check reloaded_fork_title missing
  ```
- **A cipher-backed fork keeps its secrets (`S04.fork-keeps-secrets`).** `LocalConversation(cipher=Cipher(...), persistence_dir=..., secrets={"VERIFY_TOKEN": ...})` on a priced `LLM` with an api key (pointed at `S02/fake_provider.py`), plus `update_secrets({"LATER_TOKEN": ...})`, then `fork()`. The program classifies each field of the fork's `base_state.json` as `encrypted` (decrypts with the cipher to the value), `plaintext` or something else; closes both, reopens the fork with `LocalConversation(agent=None, conversation_id=fork_id, cipher=...)` and runs it: the model's terminal command echoes both secrets and prints their lengths (12 and 16). A cipher-less fork is the control.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/views --arg fork-secrets \
    --check fork_on_disk.api_key eq encrypted --check fork_on_disk.VERIFY_TOKEN eq encrypted \
    --check fork_on_disk.LATER_TOKEN eq encrypted --check fork_registry_has len-eq 2 \
    --check reloaded_api_key_is_real eq true --check reloaded_registry.VERIFY_TOKEN eq true \
    --check reloaded_registry.LATER_TOKEN eq true --check reloaded_status eq finished \
    --check requests eq 2 --check authorization.0 eq true --check authorization.1 eq true \
    --check command_output.0 eq "v=<secret-hidden> l=<secret-hidden>" \
    --check command_output.1 eq 12 --check command_output.2 eq 16 --check values_in_output eq false \
    --check fork_on_disk_after_run.api_key eq encrypted --check no_cipher_fork_api_key eq redacted
  ```
- **Any cipher key string (`S04.cipher-any-key`).** The same cipher-backed fork, with the cipher built from 64 `a` characters (`VERIFY_CIPHER_KEY`), a key whose SHA-256 in standard base64 holds `+` and `/`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/views --arg fork-secrets --env VERIFY_CIPHER_KEY=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
    --check cipher_key_chars eq 64 --check standard_b64_has_plus_or_slash eq true \
    --check source_on_disk.api_key eq encrypted --check source_on_disk.VERIFY_TOKEN eq encrypted \
    --check fork_on_disk.api_key eq encrypted --check fork_on_disk.LATER_TOKEN eq encrypted \
    --check reloaded_api_key_is_real eq true --check reloaded_registry.VERIFY_TOKEN eq true \
    --check reloaded_registry.LATER_TOKEN eq true --check reloaded_status eq finished --check authorization.1 eq true
  ```
  Expected: the key is accepted; the api key and both secrets sit encrypted in `base_state.json` (they decrypt with the same cipher to the values), and the conversation reopened from disk with that key has the real api key and secrets and finishes its run.
- **Branches (`S04.fork-branch`).** Each event's `parent_id` is the one before; `fork(from_event_id=first_answer)` copies three events; `navigate_to(first_answer)` then a new message starts a sibling branch; `navigate_to(None)` empties the active branch but keeps the log.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/views --arg branch \
    --check parent_chain_linear eq true --check fork_from_event_events eq 3 \
    --check fork_from_event_last_is_branch_point eq true --check fork_has_second_question eq false \
    --check new_question_parent_is_branch_point eq true --check old_branch_still_in_log eq true \
    --check old_branch_in_active eq false --check active_ends_with eq "answer on a new branch" \
    --check unknown_event_error contains "Unknown event_id" --check active_after_none eq 0 --check log_after_none eq 7
  ```
- **The goal loop (`S04.goal-loop`).** `run_goal` with a scripted judge: incomplete then complete (the follow-up names what was missing), and a capped run whose last verdict cannot be parsed.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/views --arg goal \
    --check complete.status eq complete --check complete.iterations eq 2 --check complete.score eq 0.95 \
    --check complete.followup_names_missing eq true --check complete.user_messages eq 2 \
    --check capped.status eq capped --check capped.iterations eq 2 \
    --check capped.last_score eq 0 --check capped.last_missing contains "could not be parsed"
  ```
- **Final response, title and tags (`S04.final-response`, `S04.title-and-tags`).** `get_agent_final_response` on finished conversations; `generate_title` from the agent's LLM, an explicit LLM, a reply with `<think>` reasoning, a failing LLM and no user message; tags kept on disk, bad keys and long values refused.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/views --arg final \
    --check finish eq "the finish message" --check text_reply eq "a plain text answer" --check nothing len-eq 0 \
    --check finish_then_text eq "then talked" --check text_then_finish eq "then finished"
  control-sdk program S04/views --arg title-tags \
    --check agent_llm eq "Agent model title" --check reasoning_stripped eq "Fix login reset emails" \
    --check explicit_llm eq "Title from the explicit LLM" \
    --check fallback_on_error eq "Please fix the login bug that breaks password r..." \
    --check fallback_max_length eq "Please fix the lo..." --check only_reasoning matches "^Please fix" \
    --check no_user_message contains "No user messages found" \
    --check tags.env eq verify --check tags_on_disk.team2 eq sdk \
    --check bad_tags.0 contains "lowercase alphanumeric" --check bad_tags.1 contains "lowercase alphanumeric" \
    --check bad_tags.2 contains "maximum length of 256"
  ```
- **Conversation stats (`S04.stats`).** A priced conversation (two calls at 0.14) plus a second LLM in the conversation's registry, then a resume from disk. The snapshot form of stats update events is not reachable here: a local run never emits them.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/conversation_stats --arg after-run \
    --check first_run.usage_ids contains agent --check first_run.usage_ids contains secondary \
    --check first_run.agent_cost eq 0.28 --check first_run.secondary_cost eq 0.14 --check first_run.combined_cost eq 0.42 \
    --check resumed.restored_agent_cost eq 0.28 --check resumed.agent_cost_after eq 0.42 --check resumed.status eq finished
  ```
- **A message from another conversation (`S04.conversation-sender`).** Two persisted conversations; the second gets one plain message and one sent with `sender=conversation_sender(first.id)`, then is closed and reopened from `persistence_dir`. Scripted: nothing runs.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S04/sender \
    --check prefix eq "conversation:" --check value_is_prefix_plus_hex eq true --check hex_parses eq true \
    --check in_memory len-eq 2 --check in_memory.0.text eq QA_S04_FROM_USER --check in_memory.0.sender eq null \
    --check in_memory.1.text eq QA_S04_FROM_CONVERSATION --check in_memory.1.sender matches '^conversation:[0-9a-f]{32}$' \
    --check after_reload len-eq 2 --check after_reload.0.sender eq null \
    --check after_reload.1.sender matches '^conversation:[0-9a-f]{32}$'
  ```
  Expected: the helper's value is `conversation:` plus the sender's hex id; only the relayed message carries it, in memory and after the reload.
- **A real model across a resume (`S04.factory`, `S04.resume`, `S04.final-response`).** Live; each `control-sdk` command reopens the conversation from disk.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --llm deepseek-flash --field run)
  CID=$(control-sdk conversation new --field id)
  control-sdk conversation send "$CID" --run --text "Remember the code word PLUM. Reply with OK only." \
    --check execution_status eq finished
  control-sdk conversation send "$CID" --run --text "What was the code word? Reply with the word only." \
    --check execution_status eq finished --check last_agent_message contains PLUM
  ```
## Gotchas

- `pause()` does not interrupt an LLM call in flight; it takes effect at the next step. Use `arun()` + `interrupt()` for immediate cancellation. `interrupt()` during a synchronous `run()` is only a `pause()`.
- `OH_PERSISTENCE_DIR` relocates `~/.openhands` (user state, not `persistence_dir`); it must be set before `openhands.sdk` is imported.
- No failing tests were found in this family's commands at 4cc0582.
- `pause()` takes the state lock, so when an LLM call is in flight under a synchronous `run()` it blocks the calling thread until that call (and its tool call) finishes. `arun()` releases the lock while it awaits the model, so there `pause()` returns at once.
- A damaged event file is not skipped on reload: an empty file gives `FileNotFoundError: Missing event file`, invalid JSON a `ValidationError`, and a deleted file `KeyError: 'Unknown event_id: ...'`, so the conversation cannot be reopened.
- `update_secrets`/`secrets=` accept a `str` or a `SecretSource` subclass only; a plain `lambda` raises `ValueError: Invalid SecretValue` although the `update_secrets` docstring speaks of callables. Every `SecretSource` is resolved the first time any command output is masked, not only when a command names it.
- A full disk (`ENOSPC`) during a run: `run()`/`arun()` raise a raw `OSError`, not `ConversationRunError`; no `ConversationErrorEvent` is recorded; `base_state.json` keeps `running` while the in-memory status is `error`; and until space is freed every `with conversation.state:`, read-only ones too, raises `ENOSPC`. Once space returns the state saves `error`, and a reopened conversation runs on without duplicate events ([#7102](https://github.com/OpenHands/software-agent-sdk/issues/7102), `S04.run-error`).
