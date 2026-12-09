# Conversation turns

The local conversation passes prompts to the selected ACP agent and records the resulting events. The ACP provider runs its own tool loop. A side question uses a separate session.

Source: `openhands-sdk/openhands/sdk/agent/acp_agent.py`, `openhands-sdk/openhands/sdk/conversation/impl/local_conversation.py`, `openhands-sdk/openhands/sdk/conversation/stuck_detector.py`

Examples: none.

## Sub-features

- `S01.run-to-finish`: a completed ACP turn records the agent's reply and sets the conversation status to finished. Unit: `tests/sdk/agent/test_acp_agent.py::TestACPAgentStep::test_step_sets_finished`. Example: none. Real-LLM: none.
- `S01.ask-agent`: asking a side question forks the ACP session without adding a prompt to the primary session. Unit: `tests/sdk/agent/test_acp_agent.py::TestACPAgentAskAgent::test_ask_agent_forks_and_prompts`. Example: none. Real-LLM: none.
- `S01.max-iterations`: after `max_iteration_per_run` steps (default 500) the run stops with status ERROR and a `ConversationErrorEvent(code="MaxIterationsReached")`, unless the last step finished, which keeps FINISHED. Unit: `tests/sdk/conversation/local/test_agent_status_transition.py::test_execution_status_error_on_max_iterations`, `::test_execution_status_finished_on_final_iteration`. Example: `examples/01_standalone_sdk/28_ask_agent_example.py` (`max_iteration_per_run=5`). Real-LLM: none.
- `S01.max-budget`: with `max_budget_per_run` set, the run stops with ERROR and `MaxBudgetReached` once the combined cost of all the conversation's LLMs reaches it; a finished run stays FINISHED. Unit: `tests/sdk/conversation/local/test_agent_status_transition.py::test_execution_status_error_on_max_budget`, `::test_finished_preserved_even_when_over_budget`. Example: none. Real-LLM: none.
- `S01.stuck-detect`: with `stuck_detection=True` (default) the detector flags repeated action/observation pairs (4), repeated action/error pairs (3), agent monologue (3) and alternating patterns (6) in the events since the last user message, and sets status STUCK. Unit: `tests/cross/test_stuck_detector.py`. Example: `examples/01_standalone_sdk/20_stuck_detector.py`. Real-LLM: none.
- `S01.stuck-thresholds`: `stuck_detection_thresholds` (a `StuckDetectionThresholds` or a dict) overrides the four thresholds. Unit: `tests/cross/test_stuck_detector_config.py`. Example: none. Real-LLM: none.
- `S01.stuck-nudge`: a repeating action-error streak first gets one environment nudge message; the conversation goes STUCK only if the streak continues, and recovers if the model self-corrects. Unit: `tests/sdk/conversation/local/test_stuck_detector_nudge.py`. Example: none. Real-LLM: none.
- `S01.stuck-recover`: `run()` on a STUCK conversation and `send_message` after STUCK both resume the loop. Unit: `tests/sdk/conversation/local/test_agent_status_transition.py::test_run_recovers_from_stuck`, `::test_send_message_resets_stuck_to_idle`. Example: none. Real-LLM: none.

## How to get to it (agent POV)

Create a local conversation with an ACP agent, send a message, then call `run()`. See S21 for prompt blocks, streaming, provider errors, cancellation and resume.

## Driving it

- **Complete a turn and ask a side question (`S01.run-to-finish`, `S01.ask-agent`).** Use the local fixture provider.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S21/acp_conversation --arg turn --check status eq finished --check forks eq 1
  ```
- **Run limits (`S01.max-iterations`, `S01.max-budget`).** Configure conversation-level limits and observe the status and error events on reaching a limit.
- **Stuck detection (`S01.stuck-detect`, `S01.stuck-thresholds`, `S01.stuck-nudge`, `S01.stuck-recover`).** Feed repeated matching events into the local detector. Inspect the configured thresholds and recovery state before submitting another message.

## Gotchas

An ACP turn can involve multiple provider-side operations. The local SDK observes that turn through the protocol.
