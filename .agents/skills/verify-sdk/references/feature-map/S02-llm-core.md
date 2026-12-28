# LLM core: completion, streaming, reasoning, metrics, retries

A Python program creates `LLM(model=..., api_key=..., base_url=..., usage_id=...)` and calls it directly. `llm.completion(messages=[Message(...)])` goes through LiteLLM's Chat Completions path and `llm.responses(...)` through the OpenAI Responses path; `llm.generate(...)` picks one from `api_mode` (`auto` resolves from model features). Either returns an `LLMResponse` whose `.message` is an SDK `Message` (text, tool calls, `reasoning_content`, Anthropic `thinking_blocks`, Responses reasoning items). With `stream=True` chunks reach an `on_token` callback (`Conversation(token_callbacks=[...])` for a conversation). Every call adds cost, token usage (prompt, completion, cache read and write, reasoning) and latency to `llm.metrics`; a conversation aggregates all its LLMs by `usage_id` in `conversation.conversation_stats`. Transient failures (rate limit, connection, timeout, empty response) are retried with exponential backoff, and provider errors are mapped to typed `LLMError` subclasses. Per-model capability tables decide reasoning effort, thinking mode, sampling parameters, prompt caching, vision and the string serializer.

Source: `openhands-sdk/openhands/sdk/llm/llm.py`, `openhands-sdk/openhands/sdk/llm/llm_response.py`, `openhands-sdk/openhands/sdk/llm/message.py`, `openhands-sdk/openhands/sdk/llm/streaming.py`, `openhands-sdk/openhands/sdk/llm/_response_stream.py`, `openhands-sdk/openhands/sdk/llm/options/`, `openhands-sdk/openhands/sdk/llm/exceptions/`, `openhands-sdk/openhands/sdk/llm/utils/`, `openhands-sdk/openhands/sdk/conversation/conversation_stats.py`, `openhands-sdk/openhands/sdk/event/llm_convertible/`

Needs: `llm`, `network`

Examples: none.

## Sub-features

- `S02.completion`: `llm.completion(messages)` calls LiteLLM and returns an `LLMResponse` with the converted `Message`, tool calls and a metrics snapshot; custom params (temperature, top_p, max_output_tokens, seed, extra headers, `litellm_extra_body`) are forwarded. Unit: `tests/sdk/llm/test_llm_completion.py`, `tests/sdk/llm/test_llm_litellm_extra_body.py`. Example: none. Real-LLM: none.
- `S02.api-mode`: `generate()` / `agenerate()` dispatch to Chat Completions or Responses by `api_mode` (`auto`, `chat`, `responses`); `uses_responses_api()` reports the choice. Unit: `tests/sdk/llm/test_llm.py::test_generate_dispatches_to_configured_api`, `::test_agenerate_dispatches_to_configured_api`. Example: none. Real-LLM: none.
- `S02.streaming`: with `stream=True` and an `on_token` callback, content, reasoning and tool-call chunks arrive as `ModelResponseStream` deltas and the final message (tool calls and cache-read tokens included) is reassembled; sync and async generators are accepted. Unit: `tests/sdk/llm/test_llm_completion.py::test_llm_completion_streaming_with_callback`, `::test_llm_streaming_preserves_cache_read_tokens`, `tests/sdk/event/test_streaming.py`, `tests/sdk/agent/test_stream_context.py`. Example: none. Real-LLM: none.
- `S02.stream-no-callback`: `stream=True` without a callback degrades to a normal, non-streaming result instead of failing. Unit: `tests/sdk/llm/test_llm_completion.py::test_llm_streaming_without_callback_degrades`. Example: none. Real-LLM: none.
- `S02.timeouts`: `timeout` (default 300 s, `None` disables) is passed to LiteLLM and enforced per attempt; `stream_idle_timeout` (default 300 s) aborts and retries a stalled async stream, and an exhausted stream timeout puts the conversation in ERROR. Timeouts stop being retried once the call has used twice `timeout` of wall-clock time, so attempts that each run into the full timeout end after two, whatever `num_retries` allows, while timeouts far shorter than `timeout` (a stream idle timeout, a connect timeout) keep every attempt. The final `LLMTimeoutError` of a call that ran out of attempts says that the model did not return a complete response within the LLM timeout, with the limit, the number of attempts and the total seconds, and points to a faster model, a shorter prompt or a higher timeout in the LLM settings. Unit: `tests/sdk/llm/test_llm_timeout.py` (`test_hard_timeouts_stop_retrying_after_the_timeout_budget`, `test_quick_timeouts_keep_every_retry`, `test_non_timeout_errors_are_reraised_unchanged` for the budget and the summary). Example: none. Real-LLM: none.
- `S02.responses-reasoning`: on the Responses path `reasoning_effort`, `reasoning_summary` and `enable_encrypted_reasoning` (default on) are sent only to reasoning models; output items, reasoning summaries and encrypted reasoning are parsed into the `Message` and replayed on the next turn; streamed Responses events are reconstructed with or without a callback. Unit: `tests/sdk/llm/test_responses_parsing_and_kwargs.py`, `tests/sdk/llm/test_responses_serialization.py`, `tests/sdk/llm/test_llm.py::test_enable_encrypted_reasoning_respects_flag_and_defaults_true`. Example: none. Real-LLM: none.
- `S02.anthropic-thinking`: Anthropic thinking and redacted-thinking blocks (with or without signature) are kept on assistant messages and shown on `MessageEvent`/`ActionEvent`; the blocks of a tool-call reply are sent back unchanged, signature included, on the next request; `extended_thinking_budget` is clamped below `max_tokens`. Unit: `tests/sdk/llm/test_thinking_blocks.py`, `tests/sdk/llm/test_chat_options.py::test_extended_thinking_budget_clamped_below_max_tokens`, `tests/sdk/llm/test_joint_budget_clamp.py`. Example: none. Real-LLM: none.
- `S02.reasoning-content`: chat-path `reasoning_content` (DeepSeek-style) is captured on the `Message` and carried on the `ActionEvent`. Unit: `tests/sdk/llm/test_reasoning_content.py`. Example: none. Real-LLM: none.
- `S02.reasoning-options`: per model family the chat options send `reasoning_effort` or adaptive thinking and strip `temperature`/`top_p` where the model rejects them (GPT-5, Claude Opus 4.5 and Sonnet 4.6+, Kimi), keep them for non-reasoning models, rename Azure `max_completion_tokens`, and add `prompt_cache_key` and OpenRouter headers where supported. Unit: `tests/sdk/llm/test_chat_options.py`. Example: none. Real-LLM: none.
- `S02.model-features`: the feature table answers per model whether it supports reasoning effort, extended or adaptive thinking, sampling params, prompt cache (and key, retention), stop words, Responses API, vision and inline images, and whether to force string content; proxy prefixes are stripped before lookup. Each capability is decided by the first source that states it: the caller's `capability_overrides`, then what the endpoint's model info declares, then the SDK's own table, then discovery (LiteLLM's registry and name heuristics, which never outrank the SDK's table); `ModelFeatures.sources` names the source per capability (`caller`, `endpoint`, `sdk`, `litellm`, `discovery`). Unit: `tests/sdk/llm/test_model_features.py`, `tests/sdk/llm/test_model_info_proxy_lookup.py`, `tests/sdk/llm/test_model_canonical_name_resolution.py`. Example: none. Real-LLM: none.
- `S02.metrics`: `llm.metrics` accumulates `accumulated_cost`, per-call `costs`, `token_usages` (prompt, completion, cache read, cache write, reasoning, context window), `response_latencies` and a cache hit rate; metrics merge, diff, deep-copy, reset and restore. Unit: `tests/sdk/llm/test_llm_metrics.py`, `tests/sdk/llm/test_llm_completion.py::test_llm_cost_tracking`, `::test_llm_token_usage_tracking`, `::test_llm_latency_tracking`, `tests/sdk/llm/test_llm.py::test_llm_reset_metrics`. Example: none. Real-LLM: none.
- `S02.conversation-stats`: `conversation.conversation_stats` keeps one `Metrics` per `usage_id` (agent, any LLM added to `conversation.llm_registry`) and `get_combined_metrics()` sums them; restored metrics keep tracking after a resume. Unit: `tests/sdk/conversation/test_conversation_stats.py`, `tests/sdk/llm/test_llm.py::test_conversation_stats_restore_then_track`. Example: none. Real-LLM: none.
- `S02.combined-metrics-model`: `get_combined_metrics()` names the model it sums when every usage that names one names the same model (`model_name` and `accumulated_token_usage.model`), and stays `"default"` when they differ or one entry is already a `"default"` rollup. Unit: `tests/sdk/conversation/test_conversation_stats.py::test_get_combined_metrics_attributes_single_model`, `::test_get_combined_metrics_mixed_models_keep_default_fallback`, `::test_get_combined_metrics_keeps_default_when_child_rollup_is_mixed`. Example: none. Real-LLM: none.
- `S02.pricing-override`: `input_cost_per_token` / `output_cost_per_token` override LiteLLM pricing for cost calculation. Unit: `tests/sdk/llm/test_llm_pricing_passthrough.py`, `tests/sdk/llm/test_llm_span_cost.py`. Example: none. Real-LLM: none.
- `S02.retries`: rate-limit, connection and other transient errors are retried up to `num_retries` (default 5) with backoff from `retry_min_wait`/`retry_max_wait`/`retry_multiplier`; non-retryable errors raise at once; a retry listener sees each attempt. A LiteLLM `APIError` for a 2xx response whose body could not be parsed as JSON counts as transient and is retried; the same unparseable body with a 4xx status is not. Repeated timeouts are bounded separately (`S02.timeouts`), and each failed attempt is logged (`S20.llm-retry-log`). Unit: `tests/sdk/llm/test_api_connection_error_retry.py`, `tests/sdk/llm/test_llm.py::test_llm_retry_on_rate_limit`, `tests/sdk/llm/test_llm_retry_telemetry.py`, `tests/sdk/llm/test_auth_refresh_retry.py`, `tests/sdk/llm/test_retry_diagnostics.py::test_malformed_provider_response_uses_existing_retry_budget`, `::test_unrelated_api_errors_are_not_transient`, `::test_malformed_provider_response_recovers_on_async_retry`. Example: none. Real-LLM: none.
- `S02.no-response-retry`: an empty provider response is retried with a temperature bump and finally raises `LLMNoResponseError`, on both chat and Responses paths, sync and async. On the chat path that covers a reply with no choices and a reply whose only choice has no text, no tool calls and no reasoning, streamed or not; a choice with reasoning or thinking only is returned as it is, and so is a content-free choice whose `finish_reason` is `length` (the output-token cap; a retry would give the same answer). Unit: `tests/sdk/llm/test_llm_no_response_retry.py`. Example: none. Real-LLM: none.
- `S02.error-mapping`: LiteLLM and HTTP errors map to `LLMContextWindowExceedError`, `LLMMalformedConversationHistoryError`, `LLMAuthenticationError`, `LLMRateLimitError`, `LLMTimeoutError`, `LLMServiceUnavailableError`, `LLMBadRequestError`, `LLMContentPolicyViolationError` and budget denials. Unit: `tests/sdk/llm/test_exception_mapping.py`, `tests/sdk/llm/test_exception_classifier.py`, `tests/sdk/llm/test_exception.py`, `tests/sdk/llm/test_budget_denial_http.py`. Example: none. Real-LLM: none.
- `S02.prompt-caching`: with `caching_prompt=True` (default) cache markers or keys are added for supporting models, and a "prompt too small to cache" rejection is retried without caching. Unit: `tests/sdk/llm/test_prompt_caching_cross_conversation.py`, `tests/sdk/llm/test_llm_completion.py::test_completion_retries_without_caching_on_prompt_cache_too_small`. Example: none. Real-LLM: none.
- `S02.token-count`: `llm.get_token_count(messages)` counts tokens with LiteLLM or a chat-template tokenizer (`custom_tokenizer`), with fallbacks when the tokenizer is unavailable. Unit: `tests/sdk/llm/test_llm.py::test_llm_token_counting`. Example: none. Real-LLM: none.
- `S02.context-window-guard`: a model whose context window is below the SDK minimum raises `LLMContextWindowTooSmallError` unless `ALLOW_SHORT_CONTEXT_WINDOWS` is set. Without an explicit `max_output_tokens` the output budget a request asks for (`effective_max_output_tokens`) is the model's advertised output limit capped at 16384, and 16384 when none is advertised; an explicit `max_output_tokens` is used as given. Unit: `tests/sdk/llm/test_llm.py::test_llm_raises_error_on_small_context_window`, `::test_llm_respects_allow_short_context_windows_env_var`, `::test_advertised_output_limit_is_not_a_request_default`, `::test_explicit_max_output_tokens_not_overridden`, `::test_default_manual_thinking_budget_is_bounded`. Example: none. Real-LLM: none.
- `S02.message-formatting`: persisted events reload with `Event.model_validate_json`, `LLMConvertibleEvent.events_to_messages` merges them into `Message`s, and `llm.format_messages_for_llm` / `format_messages_for_responses` produce the provider payload (string serializer, vision, cache markers). Unit: `tests/sdk/llm/test_message.py`, `tests/sdk/llm/test_message_serialization.py`. Example: none. Real-LLM: none.
- `S02.image-inline`: with `inline_image_urls` (auto for providers that reject URLs, such as Moonshot Kimi) http image URLs are fetched and sent as base64 `data:` URLs, bounded by `OH_INLINE_IMAGE_MAX_MB`, `OH_INLINE_IMAGE_FETCH_TIMEOUT_S`, `OH_INLINE_IMAGE_CACHE_BYTES`. Unit: `tests/sdk/llm/test_image_inline.py`. Example: none. Real-LLM: none.
- `S02.image-request-guard`: `completion`, `acompletion`, `responses` and `aresponses` raise `LLMBadRequestError` before any HTTP request when the latest user message carries an image and `vision_is_active()` is false (a model without vision, or `disable_vision=True`); `get_token_count` and `format_messages_for_llm` still work on those messages; an image only in an older message does not block the call and is left out of the request; `capability_overrides={"supports_vision": True}` sends the image. Unit: `tests/sdk/llm/test_capability_wire.py::test_disabled_vision_rejects_request_but_not_token_count`, `::test_image_reaches_http_boundary`. Example: none. Real-LLM: none.
- `S02.image-adapter-loss`: on the native `deepseek/` route, when LiteLLM's adapter drops an image from the request body the call is refused as `LLMBadRequestError` before anything is sent and is not retried; an adapter that delivers every image sends the request as usual. Unit: `tests/sdk/llm/test_capability_wire.py::test_native_deepseek_adapter_must_deliver_or_reject_images`, `tests/sdk/llm/test_image_delivery.py::test_image_loss_surfaces_as_bad_request_through_litellm_wrapping`, `tests/sdk/llm/test_image_delivery.py::test_provider_failure_with_images_delivered_is_left_alone`. Example: none. Real-LLM: none.
- `S02.log-completions`: `log_completions_to_file=True` writes each request and response as JSON under `log_completions_folder`. `log_completions` is a deprecated alias for the same flag (deprecated in v1.63.0, removal scheduled for v1.68.0): either name sets both, passing the two with different values raises `ValueError`, and a dump carries both keys. Unit: `tests/sdk/llm/test_llm_log_completions_integration.py`, `tests/sdk/llm/test_completion_logging_aliases.py`. Example: none. Real-LLM: none.
- `S02.serialization`: an `LLM` dumps with `api_key` and other secrets masked, round-trips through JSON, `model_copy` keeps configuration while refreshing provider info, and `LLM.load_from_env(prefix="LLM_")` builds an `LLM` from `LLM_*` variables, casting types. Unit: `tests/sdk/llm/test_llm_serialization.py`, `tests/sdk/llm/test_llm.py::test_llm_model_copy_preserves_configuration`, `tests/sdk/test_settings.py::test_llm_load_from_env_rehydrates_subscription_runtime` (the only `load_from_env` test; subscription case). Example: none. Real-LLM: none.

## How to get to it (agent POV)

- `LLM(model=..., api_key=SecretStr(...), base_url=..., usage_id="agent")` from `openhands.sdk`; most behavior is constructor fields: `api_mode`, `stream`, `timeout`, `stream_idle_timeout`, `num_retries`, `retry_min_wait`, `retry_max_wait`, `retry_multiplier`, `reasoning_effort` (default `high`), `reasoning_summary`, `enable_encrypted_reasoning`, `extended_thinking_budget`, `caching_prompt`, `prompt_cache_retention`, `disable_vision`, `inline_image_urls`, `force_string_serializer`, `input_cost_per_token`, `output_cost_per_token`, `max_input_tokens`, `max_output_tokens`, `log_completions_to_file`, `log_completions_folder`, `custom_tokenizer`, `extra_headers`, `litellm_extra_body`, `capability_overrides`.
- `llm.completion(...)`, `llm.responses(...)`, `llm.generate(...)` and their async forms; `on_token=` per call. Covers `S02.completion`, `S02.api-mode`, `S02.streaming`, `S02.responses-reasoning`.
- `Conversation(agent=..., token_callbacks=[on_token])` streams a conversation's deltas. Covers `S02.streaming` inside a conversation.
- `llm.metrics` (`accumulated_cost`, `accumulated_token_usage`, `token_usages`, `costs`, `response_latencies`), `llm.reset_metrics()`, `llm.restore_metrics(...)`; `conversation.conversation_stats.get_combined_metrics()`, `.usage_to_metrics`. Covers `S02.metrics`, `S02.conversation-stats`, `S02.combined-metrics-model`.
- `llm.vision_is_active()`, `llm.is_caching_prompt_active()`, `llm.uses_responses_api()`, `llm.effective_max_input_tokens`, `llm.get_token_count(messages)`, `llm.format_messages_for_llm(...)`, `llm.format_messages_for_responses(...)`.
- `LLMConvertibleEvent.events_to_messages(events)` and `Message`, `TextContent`, `ImageContent`, `ThinkingBlock`, `RedactedThinkingBlock`, `ReasoningItemModel` from `openhands.sdk.llm`.
- Exceptions from `openhands.sdk.llm.exceptions` (`LLMContextWindowExceedError`, `LLMNoResponseError`, ...). Covers `S02.error-mapping`.
- Env vars: `ALLOW_SHORT_CONTEXT_WINDOWS`, `OH_INLINE_IMAGE_MAX_MB`, `OH_INLINE_IMAGE_FETCH_TIMEOUT_S`, `OH_INLINE_IMAGE_CACHE_BYTES`, `LOG_DIR` (default completions folder), and the `LLM_*` set read by `LLM.load_from_env`.

## Driving it

Preconditions:
- `uv sync --dev` has run; `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.
- Live bullets: `DEEPSEEK_API_KEY` exported.

The scripted bullets point a real `LLM` (`openai/...`, `anthropic/...`) at `programs/S02/fake_provider.py`, a local endpoint that answers Chat Completions, Responses and Anthropic Messages requests from a script. This way the SDK's own request building, parsing, streaming, retries, error mapping, metrics and logs run, and the program reports what reached the wire.

- **Requests through the provider path (`S02.completion`, `S02.metrics`, `S02.pricing-override`, `S02.log-completions`, `S02.reasoning-content`, `S02.api-mode`).** A priced `openai/gpt-4o-mini` with custom sampling params, headers, extra body and completion logging, pointed at the local endpoint, must forward those params, cost exactly what the per-token override says and write one log file per call. No recipe: `programs/S02/provider_run.py` builds the removed built-in `Agent` and its tools; the unit tests above cover it.
- **Responses API and reasoning replay (`S02.api-mode`, `S02.responses-reasoning`).** `openai/gpt-5-mini` with `api_mode="responses"`, `reasoning_effort="low"` and `reasoning_summary="auto"` must send the reasoning options and replay the reasoning item, encrypted content included, on the next request. No recipe: `programs/S02/provider_run.py` builds the removed built-in `Agent` and its tools; the unit tests above cover it.
- **Streaming in direct calls (`S02.streaming`, `S02.stream-no-callback`).** `LLM(stream=True)` in direct sync and async calls.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg streaming \
    --check no_callback.text eq "plain reply" --check no_callback.stream_sent missing \
    --check async_callback.text eq "async streamed reply" --check async_callback.chunks gt 3 \
    --check async_callback.cache_read_tokens eq 40 \
    --check sync_callback.text eq "sync streamed reply" --check sync_callback.tool_calls.0 eq lookup \
    --check sync_callback.tool_arguments.0 eq '{"q": 1}'
  ```
  Deltas reach the callback and the final message is reassembled (tool arguments and cache-read tokens included); `stream=True` without a callback sends a plain request and returns the full reply.
- **A streamed Responses reasoning summary (`S02.streaming`, `S02.responses-reasoning`).** `openai/gpt-5-mini` with `api_mode="responses"`, `reasoning_summary="auto"` and `stream=True`; the reply streams a reasoning item (`response.reasoning_summary_text.delta` events) and then a message, and `llm.responses(..., on_token=...)` collects the deltas.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg responses-stream \
    --check final_text eq "the answer" --check final_summary.0 eq "plan the reply" --check content_text eq "the answer" \
    --check summary_as_reasoning eq "plan the reply"
  ```
  Expected: the summary reaches the callback as `delta.reasoning_content`, as chat-path reasoning does, and the answer as `delta.content`; the final message carries both. Known failure (reproduced 2026-11-20, [#6695](https://github.com/OpenHands/software-agent-sdk/issues/6695)): no summary delta reaches the callback at all (`summary_as_reasoning` is empty; every delta is the message's `content`, chunk id `msg_1`). With the installed LiteLLM (1.108.3) a `response.reasoning_summary_text.delta` event is parsed as a `GenericEvent`, never the `ReasoningSummaryTextDeltaEvent` that `LLM._process_stream_event` looks for, and that branch would emit it as `delta.content` rather than `delta.reasoning_content`. The final message still has the summary.
- **Cache-write tokens on the Responses path (`S02.metrics`).** The same program: the Responses reply reports `input_tokens_details.cache_write_tokens: 600`, and a Chat Completions reply reports `prompt_tokens_details.cache_creation_tokens: 600`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg responses-stream \
    --check chat_cache_write eq 600 --check responses_cache_read eq 200 --check responses_cache_write eq 600
  ```
  Expected: `TokenUsage.cache_write_tokens` is 600 on both paths. Known failure (reproduced 2026-11-17, [#6691](https://github.com/OpenHands/software-agent-sdk/issues/6691)): the Responses path records 0 (`normalize_usage` reads only `cached_tokens` from `input_tokens_details`); the chat path records 600.
- **Timeouts (`S02.timeouts`).** A reply slower than `timeout=1`, a stalled stream with `stream_idle_timeout=1`, and an endpoint that never answers (`timeout=1`, `num_retries=5`) must raise `LLMTimeoutError`; the never-answering endpoint gets two requests and the error names the limit, the attempts and the LLM settings. No recipe: the `timeouts` mode of `programs/S02/llm_calls.py` ends with a run of the removed built-in `Agent`; the unit tests above cover it.
- **Anthropic thinking (`S02.anthropic-thinking`, `S02.prompt-caching`).** `anthropic/claude-sonnet-4-5-20250929` with `extended_thinking_budget=200000` and `max_output_tokens=4096` must clamp the budget below `max_tokens` and send a signed thinking block back unchanged on the next request. No recipe: `programs/S02/provider_run.py` builds the removed built-in `Agent` and its tools; the unit tests above cover it.
- **Reasoning options and model features (`S02.reasoning-options`, `S02.model-features`).** The feature table for several models, and the chat parameters each model's request actually carried.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg features \
    --check features.openai/gpt-5-mini.reasoning_effort eq true --check features.openai/gpt-5-mini.responses_api eq true \
    --check features.openai/gpt-4o-mini.reasoning_effort eq false \
    --check features.anthropic/claude-sonnet-4-5-20250929.thinking_mode eq manual \
    --check features.anthropic/claude-sonnet-4-5-20250929.prompt_cache eq true \
    --check features.deepseek/deepseek-chat.vision eq false --check proxy_prefix_stripped eq true \
    --check 'features.deepseek/deepseek-v4\.1-flash.vision' eq true --check 'features.deepseek/deepseek-v4\.1-flash.force_string' eq false \
    --check 'features.litellm_proxy/deepseek-v4\.1-flash.vision' eq true \
    --check vision_precedence.sdk.vision eq true --check vision_precedence.sdk.source eq sdk \
    --check vision_precedence.registry.vision eq true --check vision_precedence.registry.source eq sdk \
    --check vision_precedence.endpoint.vision eq false --check vision_precedence.endpoint.source eq endpoint \
    --check vision_precedence.caller.vision eq true --check vision_precedence.caller.source eq caller \
    --check vision_precedence.unknown_model.source eq discovery \
    --check sent.gpt5.reasoning_effort eq high --check sent.gpt5.temperature missing --check sent.gpt5.top_p missing \
    --check sent.gpt4o.reasoning_effort missing --check sent.gpt4o.temperature eq 0.5 --check sent.gpt4o.top_p eq 0.9 \
    --check sent.azure.max_tokens eq true --check sent.azure.max_completion_tokens eq false \
    --check sent.openrouter.openrouter_headers eq true
  ```
  A reasoning model gets `reasoning_effort` (default `high`) and loses `temperature`/`top_p`; a non-reasoning model keeps them; Azure gets `max_tokens`. `deepseek-v4.1-flash`, which LiteLLM's registry does not mark as visual, is vision-capable from the SDK's own list, under a proxy prefix too, and keeps list content. For that model's vision, `sources` says `sdk`; LiteLLM registry metadata that says `supports_vision: false` does not change it, the same statement from the endpoint's model info does (`endpoint`), and a caller override beats the endpoint (`caller`); a model nobody describes resolves by `discovery`. (Prompt-cache keys show in the Responses bullet above.)
- **Hyphenated provider ids (`S02.model-features`).** Some providers (Venice) publish DeepSeek V4.1 Flash with hyphens and suffixes; the table treats them as the same model, and leaves the `e2ee-` variants, which reject images, text-only.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg features \
    --check features.openai/deepseek-v4-1-flash-1017-uncensored.vision eq true \
    --check features.openai/deepseek-v4-1-flash-1017-uncensored.vision_source eq sdk \
    --check features.deepseek-v4-1-flash.vision eq true \
    --check features.openai/e2ee-deepseek-v4-1-flash-1017.vision eq false
  ```
  Expected: `deepseek-v4-1-flash*` ids are vision-capable from the SDK's own list (`sdk`), with or without a provider prefix; `e2ee-deepseek-v4-1-flash-*` stays text-only.
- **Retries (`S02.retries`).** A 429 then a 503 then success; a 400; a 429 that never clears; a budget denial; an HTTP 200 and an HTTP 400 whose body is not JSON (`hosted_vllm/`, LiteLLM's OpenAI-compatible handler), each followed by a good reply.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg retries \
    --check transient.text eq hi --check transient.requests eq 3 --check transient.listener len-eq 2 \
    --check non_retryable.error eq LLMBadRequestError --check non_retryable.requests eq 1 \
    --check exhausted.error eq LLMRateLimitError --check exhausted.requests eq 3 \
    --check budget_denial.requests eq 1 \
    --check malformed_2xx.text eq hi --check malformed_2xx.requests eq 2 \
    --check malformed_4xx.error eq LLMBadRequestError --check malformed_4xx.requests eq 1
  ```
  `num_retries=3` means three attempts in all; the retry listener sees each retry; a bad request and a budget denial are not retried. The unparseable 200 body is retried and the next reply returned; the unparseable 400 body is raised at once.
- **No-response retry (`S02.no-response-retry`).** Empty replies on the chat path (a reply with no `choices`; a choice with empty text and no tool call or reasoning, plain and streamed) and on the Responses path (a stream that ends without its completed event), with `temperature=0`; a content-free choice with `finish_reason: "length"`, and a choice with only `reasoning_content`, each followed by a good reply.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg no-response \
    --check responses.text eq hi --check responses.requests eq 2 --check responses.temperatures.1 eq 1.0 \
    --check responses_async_exhausted.error eq LLMNoResponseError --check responses_async_exhausted.requests eq 2 \
    --check chat.text eq hi --check chat.temperatures.1 eq 1.0 \
    --check chat_exhausted.error eq LLMNoResponseError \
    --check content_free.text eq hi --check content_free.requests eq 2 --check content_free.temperatures.1 eq 1.0 \
    --check content_free_stream.text eq hi --check content_free_stream.requests eq 2 --check content_free_stream.temperatures.1 eq 1.0 \
    --check length_capped.error missing --check length_capped.text eq "" --check length_capped.requests eq 1 \
    --check reasoning_only.reasoning eq "only thinking" --check reasoning_only.requests eq 1
  ```
  Known failure (reproduced 2026-11-17, [#6657](https://github.com/OpenHands/software-agent-sdk/issues/6657)): the chat path behaves as documented, but on the Responses path a stream that ends without its completed event does not reach the SDK's `LLMNoResponseError` check. LiteLLM raises `APIConnectionError` first, the SDK retries it as a transient error without the temperature bump (`responses.temperatures` is `[0.0, 0.0]`), and an exhausted async call ends in `LLMServiceUnavailableError`. The unit tests mock the LiteLLM call, so they do not meet it.
- **Error mapping (`S02.error-mapping`).** Each provider error body, as an OpenAI-compatible endpoint sends it, and a dead endpoint.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg errors \
    --check mapped.context_window eq LLMContextWindowExceedError \
    --check mapped.malformed_history eq LLMMalformedConversationHistoryError \
    --check mapped.auth_401_incorrect_key eq LLMAuthenticationError --check mapped.auth_401_invalid_key eq LLMAuthenticationError \
    --check mapped.rate_limit eq LLMRateLimitError --check mapped.service_unavailable eq LLMServiceUnavailableError \
    --check mapped.bad_request eq LLMBadRequestError --check mapped.content_policy eq LLMContentPolicyViolationError \
    --check mapped.timeout eq LLMTimeoutError --check mapped.connection_refused eq LLMServiceUnavailableError
  ```
- **Prompt caching (`S02.prompt-caching`).** An Anthropic model whose first request is rejected as too small to cache.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg cache-too-small \
    --check caching_active eq true --check text eq uncached --check requests eq 2 \
    --check cache_markers.0 eq 2 --check cache_markers.1 eq 0 --check caching_off_markers eq 0
  ```
- **Token counting, the context-window guard and the default output budget (`S02.token-count`, `S02.context-window-guard`).**
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg context-guard \
    --check short_window_error eq LLMContextWindowTooSmallError --check configured_max_output missing \
    --check fallback_max_output eq 16384 \
    --check advertised_64000.advertised eq 64000 --check advertised_64000.configured missing \
    --check advertised_64000.effective eq 16384 --check advertised_64000.sent eq 16384 \
    --check advertised_8192.effective eq 8192 --check advertised_8192.sent eq 8192 \
    --check explicit_32000.effective eq 32000 --check explicit_32000.sent eq 32000
  control-sdk program S02/llm_calls --arg context-guard --env ALLOW_SHORT_CONTEXT_WINDOWS=true \
    --check short_window_error missing
  ```
  Token counting has no recipe: the `token-count` mode of `programs/S02/llm_calls.py` also counts the removed `FinishTool` definitions. `max_input_tokens=1000` is refused unless `ALLOW_SHORT_CONTEXT_WINDOWS` is set. Three models registered with LiteLLM and no `max_output_tokens` on the `LLM`: one with only `max_tokens=200000` and one advertising `max_output_tokens=64000` both resolve to 16384, one advertising 8192 to 8192, and that is the `max_completion_tokens` the request carries; `max_output_tokens=32000` on the 64000 model is sent as 32000.
- **Messages from saved events (`S02.message-formatting`).** A conversation's saved event files, reloaded and formatted for each payload shape, must give Chat Completions messages with the system message first and Responses `instructions`; `force_string_serializer=True` keeps the list form for a turn with an image. No recipe: `programs/S02/format_messages.py` reads a conversation that the removed built-in `Agent` wrote; the unit tests above cover it.
- **Inline images (`S02.image-inline`).** An image URL served by the local endpoint, with `inline_image_urls=True` and `False`; private hosts are refused unless `OH_INLINE_IMAGE_ALLOW_PRIVATE_HOSTS=1`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg inline-image --env OH_INLINE_IMAGE_ALLOW_PRIVATE_HOSTS=1 \
    --check inline.image_urls.0 matches '^data:image/png' --check inline.image_urls.0 contains base64 --check as_url.image_urls.0 matches '^http://'
  control-sdk program S02/llm_calls --arg inline-image \
    --check inline.error missing --check inline.image_urls.0 matches '^http://'
  ```
- **An image the model cannot see is refused before the request (`S02.image-request-guard`).** A user message with an image, sent through all four call forms to `openai/gpt-3.5-turbo` (no vision) and to `openai/gpt-4o-mini` with `disable_vision=True`; then the same image in an older user turn; then the controls.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg image-guard \
    --check unsupported.vision_active eq false --check unsupported.errors.completion eq LLMBadRequestError \
    --check unsupported.errors.acompletion eq LLMBadRequestError --check unsupported.errors.responses eq LLMBadRequestError \
    --check unsupported.errors.aresponses eq LLMBadRequestError --check unsupported.requests eq 0 \
    --check unsupported.message contains "Image-bearing request cannot be sent" \
    --check unsupported.token_count gt 0 --check unsupported.formatted_messages eq 2 \
    --check disabled.vision_active eq false --check disabled.errors.completion eq LLMBadRequestError \
    --check disabled.errors.aresponses eq LLMBadRequestError --check disabled.requests eq 0 --check disabled.token_count gt 0 \
    --check older_image.error missing --check older_image.requests eq 1 --check older_image.image_parts_sent eq 0 \
    --check override.vision_active eq true --check override.error missing --check override.requests eq 1 \
    --check override.image_parts_sent gt 0 --check vision_model.requests eq 1 --check vision_model.image_parts_sent gt 0
  ```
  The endpoint receives nothing for the eight refused calls, while token counting and formatting of the same messages still work. With `capability_overrides={"supports_vision": True}` the same model sends the image, as a vision model does.
- **An image the native DeepSeek adapter drops (`S02.image-adapter-loss`).** `deepseek/deepseek-v4.1-flash` (vision-capable, so the guard above lets it through) with `num_retries=3` and zero waits: an image in the user message, then an image in a tool result.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg image-adapter-loss \
    --check user_image.vision_active eq true --check user_image.delivered_or_refused_once eq true \
    --check user_image.error eq LLMBadRequestError --check user_image.retries eq 0 --check user_image.requests eq 0 \
    --check tool_image.delivered_or_refused_once eq true \
    --check tool_image.error eq LLMBadRequestError --check tool_image.retries eq 0 --check tool_image.requests eq 0
  ```
  Expected: with the installed LiteLLM (1.108.3) the adapter drops both images, so each call is refused once as `LLMBadRequestError` and the endpoint receives nothing; the refusal is not retried, also when LiteLLM wraps it as a provider error, while a provider failure on a request whose images were all delivered keeps its usual mapping and retries.
- **The completion-log flag and its alias (`S02.log-completions`).**
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg log-alias \
    --check default.to_file eq false --check default.dump_alias eq false \
    --check new_name.to_file eq true --check new_name.dump_alias eq true --check new_name.warnings len-eq 0 \
    --check alias.error missing --check alias.to_file eq true --check alias.dump_to_file eq true --check alias.dump_alias eq true \
    --check both_equal.to_file eq true \
    --check conflict.is_value_error eq true --check conflict.message contains "Conflicting values for log_completions"
  ```
  `LLM(log_completions=True)` turns on `log_completions_to_file`; a dump has both keys with the same value; `log_completions=True` with `log_completions_to_file=False` is refused.
- **Serialization and env loading (`S02.serialization`).**
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S02/llm_calls --arg serialization \
    --env LLM_MODEL=openai/gpt-4o-mini --env LLM_API_KEY=sk-env --env LLM_NUM_RETRIES=2 \
    --env LLM_TEMPERATURE=0.25 \
    --check api_key_dumped eq "**********" --check secret_in_json eq false --check exposed_key eq true \
    --check roundtrip_model eq openai/gpt-4o-mini --check roundtrip_temperature eq 0.2 \
    --check copy_temperature eq 0.7 --check copy_keeps_model eq true --check copy_keeps_key eq true \
    --check env.model eq openai/gpt-4o-mini --check env.num_retries eq 2 --check env.temperature eq 0.25 \
    --check env.key_set eq true
  ```
- **Conversation stats (`S02.conversation-stats`, `S02.metrics`).** A persisted priced conversation with a second LLM added to `conversation.llm_registry` must report one `Metrics` per `usage_id`, a combined cost that sums them, and restored metrics that keep counting after a resume. No recipe: `programs/S02/conversation_stats.py` builds the removed built-in `Agent` and its tools; the unit tests above cover it.
- **Combined metrics under one model name (`S02.combined-metrics-model`).** `get_combined_metrics()` must name the model when every usage names the same one and stay `default` when they differ. No recipe: `programs/S02/subagent_rollup.py` delegates through the removed task tool; the unit tests above cover it.
- **The same calls, live (`S02.completion`, `S02.streaming`, `S02.metrics`, `S02.api-mode`).**
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --llm deepseek-flash --field run)
  control-sdk program S02/live_llm \
    --check completion_text ne "" --check streamed_text ne "" --check stream_chunks gt 1 \
    --check generate_text ne "" --check calls_recorded eq 2 --check prompt_tokens gt 0 --check latencies eq 2
  ```

## Gotchas

- `reasoning_effort` defaults to `high`, which costs extra tokens on reasoning models; set `"none"` or `None` to avoid it.
- `stream=True` without any `on_token` callback silently falls back to a non-streamed result; streaming does not show until a callback is wired (per call or `Conversation(token_callbacks=...)`).
- `ALLOW_SHORT_CONTEXT_WINDOWS` must be set for small local models or `LLM` construction fails with `LLMContextWindowTooSmallError`.
- `num_retries=5` with `retry_min_wait=8` and `retry_max_wait=64` means a dead endpoint can block for minutes before raising; lower them in tests.
- `LLM.load_from_env` has no general unit test; the only test covers the subscription rehydration case.
- Cost is 0 and LiteLLM warns `Cost calculation failed` for models it has no pricing for (seen in test output); set `input_cost_per_token`/`output_cost_per_token` for proxies.
- `openrouter_site_url`/`openrouter_app_name` have defaults, so `HTTP-Referer` and `X-Title` headers go to every provider, not only OpenRouter.
- `num_retries` is the total number of attempts, not extra retries; the temperature bump on an empty response applies only when the temperature is exactly 0.
- LiteLLM picks the exception class from the error body's `type`, not only the HTTP status: a 503 or 401 whose body says `invalid_request_error` surfaces as a bad-request error. Fake servers must set a type that matches the status.
- The `log_completions` alias warns (`DeprecatedWarning`) only once the installed SDK version reaches 1.63.0, the release its deprecation names; an older build accepts it silently. The conflict error is a pydantic `ValidationError`, which is a `ValueError`.
- The image guard looks only at the latest user message. Images in older turns or in tool results never raise; for a model without vision they are dropped from the request.
- The output budget default (at most 16384) applies to every model, so a model that advertises 64000 output tokens still gets 16384 per request until `max_output_tokens` is set.
- Inline images from `localhost`/private addresses are refused unless `OH_INLINE_IMAGE_ALLOW_PRIVATE_HOSTS=1`; `force_string_serializer` keeps the list form for turns that carry an image.
- For `zai/` models `max_output_tokens` is sent as `max_completion_tokens`, which LiteLLM's zai provider does not accept: with the default `drop_params=True` the request carries no output limit, and with `drop_params=False` every call fails with `LLMBadRequestError` (`UnsupportedParamsError: zai does not support parameters: ['max_completion_tokens']`) before anything is sent; `openai/` models send `max_completion_tokens` ([#7118](https://github.com/OpenHands/software-agent-sdk/issues/7118), `S02.completion`).
