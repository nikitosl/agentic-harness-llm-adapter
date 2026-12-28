"""Regression tests for prompt-caching markers in formatted LLM requests."""

from typing import cast

import pytest
from litellm.llms.anthropic.chat.transformation import AnthropicConfig
from litellm.types.llms.openai import AllMessageValues
from pydantic import SecretStr

from openhands.sdk import LLM
from openhands.sdk.llm import Message, MessageToolCall, TextContent


@pytest.mark.parametrize(
    ("role", "text"),
    [("tool", "Tool response"), ("tool", None), ("user", "Question")],
)
@pytest.mark.parametrize("blank", ["", " \t\n"])
def test_blank_cache_breakpoint_survives_anthropic_request(role, text, blank):
    llm = LLM(
        model="anthropic/claude-sonnet-4-20250514",
        api_key=SecretStr("fake-key"),
        caching_prompt=True,
    )
    content = [] if text is None else [TextContent(text=text)]
    content.append(TextContent(text=blank))
    if role == "tool":
        messages = [
            Message(role="user", content=[TextContent(text="Run the tool")]),
            Message(
                role="assistant",
                content=[],
                tool_calls=[
                    MessageToolCall(
                        id="call_cache",
                        name="test_tool",
                        arguments="{}",
                        origin="completion",
                    )
                ],
            ),
            Message(
                role="tool",
                content=content,
                tool_call_id="call_cache",
                name="test_tool",
            ),
        ]
    else:
        messages = [Message(role="user", content=content)]
    stored = [message.model_dump_json() for message in messages]

    formatted = llm.format_messages_for_llm(messages)
    request = AnthropicConfig().transform_request(
        model="claude-sonnet-4-20250514",
        messages=cast(list[AllMessageValues], formatted),
        optional_params={"max_tokens": 16},
        litellm_params={},
        headers={},
    )

    block = request["messages"][-1]["content"][-1]
    assert block["cache_control"] == {"type": "ephemeral"}
    if role == "tool":
        assert block["type"] == "tool_result"
        assert block["tool_use_id"] == "call_cache"
        assert formatted[-1]["cache_control"] == {"type": "ephemeral"}
        assert formatted[-1]["content"] == (
            [{"type": "text", "text": text}] if text is not None else ""
        )
    else:
        assert block["type"] == "text"
        assert block["text"] == text
    assert [message.model_dump_json() for message in messages] == stored


def test_gemini_prompt_caching_emits_no_markers():
    """REGRESSION: Gemini must not emit explicit cache_control markers.

    Explicit markers freeze Gemini's cache at the static prefix and disable
    Google's implicit caching on the growing body (~6-14x cost). No markers keeps
    Gemini on the implicit-caching path, where the cached prefix grows.
    """
    llm = LLM(
        model="litellm_proxy/gemini-3.1-pro-preview",
        usage_id="test",
        caching_prompt=True,
    )

    # Explicit-breakpoint caching must be inactive for Gemini.
    assert llm.is_caching_prompt_active() is False

    # System (index 0) and last user message (index 3) are non-adjacent — the
    # case that froze the LiteLLM/Vertex cache at the static prefix.
    messages = [
        Message(
            role="system",
            content=[
                TextContent(text="Static system prompt"),
                TextContent(text="Dynamic context"),
            ],
        ),
        Message(role="user", content=[TextContent(text="First question")]),
        Message(role="assistant", content=[TextContent(text="First answer")]),
        Message(role="user", content=[TextContent(text="Second question")]),
    ]

    formatted_messages = llm.format_messages_for_llm(messages)

    # No cache_control marker anywhere in the formatted payload.
    for message in formatted_messages:
        assert "cache_control" not in message
        content = message.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict):
                    assert "cache_control" not in block
