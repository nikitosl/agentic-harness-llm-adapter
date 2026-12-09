# Critic results and standalone evaluators

Stored conversation events can carry critic results. Programs can read and display those records or invoke a critic explicitly.

Source: `openhands-sdk/openhands/sdk/critic/`, `openhands-sdk/openhands/sdk/event/llm_convertible/action.py`, `openhands-sdk/openhands/sdk/event/llm_convertible/message.py`

Examples: none.

## Sub-features

- `S12.critic-result`: `CriticResult(score, message, metadata)` validates `score` in [0, 1]; `success` is `score >= 0.5`. Unit: `tests/sdk/critic/test_critic.py::test_critic_result_success_threshold`, `::test_critic_result_validation`. Example: none. Real-LLM: none.
- `S12.critic-display`: `CriticResult.visualize` renders a star rating with colors, the JSON probability message sorted, and categorized features above the display threshold. Unit: `tests/sdk/critic/test_critic_display.py`. Example: `examples/01_standalone_sdk/34_critic_example.py`. Real-LLM: none.
- `S12.rule-critics`: `PassCritic` always scores 1.0; `EmptyPatchCritic` scores 0.0 for an empty or missing `git_patch`; `AgentFinishedCritic` needs both a non-empty patch and a last `ActionEvent` that is a `FinishAction`; `CriticBase` is abstract. Unit: `tests/sdk/critic/test_critic.py`. Example: none. Real-LLM: none.
- `S12.refinement-config`: `IterativeRefinementConfig` defaults to `success_threshold=0.6`, `max_iterations=3`, and rejects a threshold outside [0, 1] or `max_iterations < 1`. Unit: **none (untested)**. Example: none. Real-LLM: none.
- `S12.custom-refine-policy`: subclasses override `should_refine` and `get_followup_prompt`; `APIBasedCritic.should_refine` also refines when an agent behavioral issue has probability at or above `issue_threshold` (0.75), even if the score meets the threshold. Unit: **none (untested)**. Example: `examples/01_standalone_sdk/34_critic_example.py` (`SingleRefinementCritic`). Real-LLM: none.
- `S12.api-followup-prompt`: `APIBasedCritic.get_followup_prompt` lists agent issues, predicted user follow-ups, infrastructure issues and other observations with probabilities. Unit: **none (untested)**. Example: `examples/01_standalone_sdk/34_critic_example.py`. Real-LLM: none.
- `S12.api-evaluate`: `APIBasedCritic.evaluate` requires a `SystemPromptEvent` with tools, condenses the history through `View`, renders it with the Qwen chat template, POSTs `{server_url}/classify` with a bearer key (retrying HTTP 500 up to 3 times), and returns `score = probs["success"]` with `event_ids` and `categorized_features` metadata. Unit: **none (untested)** (no test mocks `/classify`). Example: `examples/01_standalone_sdk/34_critic_example.py`. Real-LLM: none.
- `S12.chat-template`: `ChatTemplateRenderer` reproduces the `transformers` rendering of the Qwen3 template, tools included. Unit: `tests/sdk/critic/api/test_template_render.py`. Example: none. Real-LLM: none.
- `S12.api-key-handling`: `APIBasedCritic.api_key` accepts `str` or `SecretStr`, treats empty and whitespace keys and the redacted placeholder as missing, refuses inference without a key, hides the key in `repr` and dumps, and exposes or encrypts it only with an expose or cipher context, also when nested in a dumped `Agent`. Unit: `tests/sdk/critic/test_critic_client.py`. Example: none. Real-LLM: none.

## How to get to it (agent POV)

Read the critic result on a stored action or message. For standalone evaluation, call a critic's evaluate method with events and an optional patch.

## Driving it

- **Inspect scores and policies (`S12.critic-result`, `S12.critic-display`, `S12.rule-critics`, `S12.refinement-config`, `S12.custom-refine-policy`, `S12.api-followup-prompt`, `S12.api-key-handling`, `S12.chat-template`).** Run the offline program with a finish event and an empty history.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S12/critic_objects --check finished_with_patch eq 1 --check unfinished_with_patch eq 0
  ```
- **Evaluate remotely (`S12.api-evaluate`).** A configured classifier endpoint and credentials are required for a live call.

## Gotchas

Displaying an existing score works offline.
