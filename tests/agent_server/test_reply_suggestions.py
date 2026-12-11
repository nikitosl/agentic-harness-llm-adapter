"""Quick replies offered when an ACP agent's turn ends with a question."""

import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from openhands.agent_server.conversation_service import (
    ReplySuggestionsSubscriber,
    _compose_conversation_info,
)
from openhands.agent_server.event_service import EventService
from openhands.agent_server.models import StoredConversation
from openhands.sdk.agent import ACPAgent
from openhands.sdk.conversation.reply_suggestions import ReplySuggestion
from openhands.sdk.conversation.state import (
    ConversationExecutionStatus,
    ConversationState,
)
from openhands.sdk.event import ActionEvent, ConversationStateUpdateEvent, MessageEvent
from openhands.sdk.llm import Message, MessageToolCall, TextContent
from openhands.sdk.security.confirmation_policy import NeverConfirm
from openhands.sdk.tool.builtins.finish import FinishAction
from openhands.sdk.workspace import LocalWorkspace


REPLIES = [
    ReplySuggestion(text="Согласовано"),
    ReplySuggestion(text="Есть правки: ", send=False),
    ReplySuggestion(text="Пока не нужно"),
]


def _service(replies: list[ReplySuggestion] | None = None) -> AsyncMock:
    service = AsyncMock(spec=EventService)
    service.stored = StoredConversation(
        id=uuid4(),
        workspace=LocalWorkspace(working_dir="workspace/project"),
        reply_suggestions=replies or [],
    )

    async def save_meta(stored: StoredConversation | None = None) -> None:
        if stored is not None:
            service.stored = stored

    service.save_meta.side_effect = save_meta
    service._conversation = MagicMock()
    service._conversation.agent = ACPAgent(
        acp_command=["npx", "-y", "@agentclientprotocol/claude-agent-acp"]
    )
    return service


def _message(source: str, text: str) -> MessageEvent:
    role = "user" if source == "user" else "assistant"
    return MessageEvent(
        source=source,  # type: ignore[arg-type]
        llm_message=Message(role=role, content=[TextContent(text=text)]),
    )


def _finish(text: str) -> ActionEvent:
    """How an ACP turn ends: the text after its last tool call."""
    return ActionEvent(
        source="agent",
        thought=[],
        action=FinishAction(message=text),
        tool_name="finish",
        tool_call_id="finish",
        tool_call=MessageToolCall(
            id="finish", name="finish", arguments="{}", origin="completion"
        ),
        llm_response_id="finish",
    )


def _finished() -> ConversationStateUpdateEvent:
    return ConversationStateUpdateEvent(
        key="execution_status", value=ConversationExecutionStatus.FINISHED
    )


def _published(service: AsyncMock) -> list[list[dict]]:
    return [
        call.args[0].value
        for call in service._emit_event_from_thread.call_args_list
        if call.args[0].key == "reply_suggestions"
    ]


async def _until(predicate, steps: int = 100) -> None:
    for _ in range(steps):
        if predicate():
            return
        await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_a_turn_ending_with_a_question_offers_replies():
    service = _service()
    prompts: list[str] = []

    def cli(command, prompt, timeout):
        prompts.append(prompt)
        return (
            '[{"text": "Согласовано", "send": true},'
            ' {"text": "Есть правки: ", "send": false},'
            ' {"text": "Пока не нужно", "send": true, "stop": true}]'
        )

    subscriber = ReplySuggestionsSubscriber(service=service, acp_reply_cli=cli)
    await subscriber(_message("user", "Сделай макет"))
    await subscriber(
        _message("agent", "Если макет устраивает, напишите «согласовано».")
    )
    await subscriber(_finished())
    await _until(lambda: service.stored.reply_suggestions)

    assert service.stored.reply_suggestions == REPLIES
    assert "напишите «согласовано»" in prompts[0]
    assert "Сделай макет" in prompts[0]
    assert _published(service) == [[r.model_dump() for r in REPLIES]]


@pytest.mark.asyncio
async def test_a_question_after_tool_calls_offers_replies():
    service = _service()
    prompts: list[str] = []

    def cli(command, prompt, timeout):
        prompts.append(prompt)
        return (
            '[{"text": "Поставил, проверяй", "send": true},'
            ' {"text": "Позже", "send": true, "stop": true}]'
        )

    subscriber = ReplySuggestionsSubscriber(service=service, acp_reply_cli=cli)
    await subscriber(_message("agent", "Проверяю настройки."))
    await subscriber(_finish("Поставьте расширение и напишите мне."))
    await subscriber(_finished())
    await _until(lambda: service.stored.reply_suggestions)

    assert "Поставьте расширение" in prompts[0]
    assert service.stored.reply_suggestions == [
        ReplySuggestion(text="Поставил, проверяй"),
        ReplySuggestion(text="Позже"),
    ]


@pytest.mark.asyncio
async def test_the_persons_message_takes_the_replies_away():
    service = _service(REPLIES)
    subscriber = ReplySuggestionsSubscriber(service=service, acp_reply_cli=MagicMock())

    await subscriber(_message("user", "Согласовано"))

    assert service.stored.reply_suggestions == []
    assert _published(service) == [[]]


@pytest.mark.asyncio
async def test_replies_that_arrive_after_the_person_answered_are_dropped():
    service = _service()
    release = threading.Event()

    def slow_cli(command, prompt, timeout):
        release.wait(2)
        return '[{"text": "Делай", "send": true}]'

    subscriber = ReplySuggestionsSubscriber(service=service, acp_reply_cli=slow_cli)
    await subscriber(_message("agent", "Делать по этой схеме?"))
    await subscriber(_finished())
    await subscriber(_message("user", "Делай, но без тестов"))
    release.set()
    await asyncio.sleep(0.1)

    assert service.stored.reply_suggestions == []


@pytest.mark.asyncio
async def test_no_cli_call_when_the_turn_had_no_agent_message():
    service = _service()
    cli = MagicMock(return_value="[]")
    subscriber = ReplySuggestionsSubscriber(service=service, acp_reply_cli=cli)

    await subscriber(_message("user", "Привет"))
    await subscriber(_finished())
    await asyncio.sleep(0.05)

    cli.assert_not_called()


def test_conversation_info_carries_the_replies():
    state = ConversationState(
        id=uuid4(),
        agent=ACPAgent(acp_command=["echo"]),
        workspace=LocalWorkspace(working_dir="/tmp/test"),
        execution_status=ConversationExecutionStatus.FINISHED,
        confirmation_policy=NeverConfirm(),
    )
    stored = StoredConversation(
        id=state.id,
        workspace=LocalWorkspace(working_dir="/tmp/test"),
        reply_suggestions=REPLIES,
    )

    info = _compose_conversation_info(stored, state)

    assert info.reply_suggestions == REPLIES
