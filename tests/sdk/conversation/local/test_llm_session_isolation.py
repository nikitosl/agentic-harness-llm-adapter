"""A conversation's LLM usage and callbacks belong to it, per usage_id.

The usage metrics and telemetry callbacks used to sit on the ``LLM`` object, so
they went wherever that object went: into a second conversation that reused
the LLM.
"""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from litellm.types.utils import Choices, Message as LiteLLMMessage, ModelResponse, Usage
from pydantic import SecretStr

from openhands.sdk.conversation.impl.local_conversation import LocalConversation
from openhands.sdk.conversation.state import ConversationExecutionStatus
from openhands.sdk.event import MessageEvent
from openhands.sdk.llm import LLM, Message, TextContent
from tests.fixtures.agents import FixtureAgent


PROMPT_TOKENS = 100


def _llm(model: str = "gpt-4o") -> LLM:
    return LLM(model=model, api_key=SecretStr("k"), usage_id="agent")


class _SessionIsolationReplyAgent(FixtureAgent):
    """One LLM call per turn, made in the conversation's call context."""

    def step(self, conversation, on_event, on_token=None) -> None:
        response = self.llm.completion(
            [Message(role="user", content=[TextContent(text="hi")])],
            call_context=conversation.get_llm_call_context(),
        )
        on_event(MessageEvent(source="agent", llm_message=response.message))
        conversation.state.transition(ConversationExecutionStatus.FINISHED, "reply")


def _conversation(tmp_path: Path, llm: LLM, name: str = "conv") -> LocalConversation:
    return LocalConversation(
        agent=_SessionIsolationReplyAgent(llm=llm), workspace=tmp_path / name
    )


def _run(conversation: LocalConversation, text: str = "hi") -> None:
    conversation.send_message(text)
    conversation.run()


def _prompt_tokens(conversation: LocalConversation, usage_id: str = "agent") -> int:
    usage = conversation.conversation_stats.usage_to_metrics[
        usage_id
    ].accumulated_token_usage
    assert usage is not None
    return usage.prompt_tokens


@pytest.fixture(autouse=True)
def fake_completion() -> Iterator[None]:
    def respond(*args, **kwargs) -> ModelResponse:
        return ModelResponse(
            id="resp",
            choices=[
                Choices(
                    index=0,
                    finish_reason="stop",
                    message=LiteLLMMessage(role="assistant", content="done"),
                )
            ],
            model="gpt-4o",
            usage=Usage(
                prompt_tokens=PROMPT_TOKENS, completion_tokens=1, total_tokens=101
            ),
        )

    with patch("openhands.sdk.llm.llm.litellm_completion", side_effect=respond):
        yield


def test_conversations_sharing_an_llm_keep_their_usage_apart(tmp_path):
    llm = _llm()
    first = _conversation(tmp_path, llm, "first")
    second = _conversation(tmp_path, llm, "second")

    _run(first)
    _run(second)
    _run(second)

    assert _prompt_tokens(first) == PROMPT_TOKENS
    assert _prompt_tokens(second) == 2 * PROMPT_TOKENS
    # The LLM object still reports everything that went through it.
    assert llm.metrics.accumulated_token_usage is not None
    assert llm.metrics.accumulated_token_usage.prompt_tokens == 3 * PROMPT_TOKENS


def test_conversations_sharing_an_llm_keep_their_callbacks_apart(tmp_path):
    llm = _llm()
    first = _conversation(tmp_path, llm, "first")
    second = _conversation(tmp_path, llm, "second")
    fired: list[str] = []
    first.llm_registry.set_stats_update_callback(lambda: fired.append("first"))
    second.llm_registry.set_stats_update_callback(lambda: fired.append("second"))

    _run(first)
    _run(second)

    assert fired == ["first", "second"]


def test_single_conversation_reports_through_the_llm_object(tmp_path):
    """The common case is unchanged: ``llm.metrics`` is the conversation's ledger."""
    llm = _llm()
    conversation = _conversation(tmp_path, llm)

    _run(conversation)

    assert conversation.conversation_stats.usage_to_metrics["agent"] is llm.metrics
    assert _prompt_tokens(conversation) == PROMPT_TOKENS


def test_resumed_conversation_continues_from_its_persisted_usage(tmp_path):
    persistence = tmp_path / "persist"
    workspace = tmp_path / "ws"
    first = LocalConversation(
        agent=_SessionIsolationReplyAgent(llm=_llm()),
        workspace=workspace,
        persistence_dir=persistence,
    )
    _run(first)
    conversation_id = first.id
    first.close()

    llm = _llm()
    resumed = LocalConversation(
        agent=_SessionIsolationReplyAgent(llm=llm),
        workspace=workspace,
        persistence_dir=persistence,
        conversation_id=conversation_id,
    )
    _run(resumed, "again")

    assert _prompt_tokens(resumed) == 2 * PROMPT_TOKENS
    assert llm.metrics is resumed.conversation_stats.usage_to_metrics["agent"]
