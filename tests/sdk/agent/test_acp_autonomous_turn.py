"""Work the ACP server does on its own between turns reaches the conversation.

Claude Code continues by itself after a background task finishes, with no
prompt in flight. Its messages, tool calls and questions used to be dropped
because the turn callbacks are unwired between turns.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest
from acp.schema import (
    AcceptElicitationResponse,
    AgentMessageChunk,
    ElicitationFormSessionMode,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
)

import openhands.sdk.agent.acp_agent as acp_agent_module
from openhands.sdk.agent.acp_agent import ACPAgent, _OpenHandsACPBridge
from openhands.sdk.conversation import LocalConversation
from openhands.sdk.conversation.impl.local_conversation import (
    ACP_LAST_PROMPT_USER_MESSAGE_ID,
)
from openhands.sdk.conversation.state import (
    ConversationExecutionStatus,
    ConversationState,
)
from openhands.sdk.conversation.types import (
    ConversationCallbackType,
    ConversationTokenCallbackType,
)
from openhands.sdk.event import (
    ACPElicitationRequestEvent,
    ACPToolCallEvent,
    ActionEvent,
    MessageEvent,
)
from openhands.sdk.llm import TextContent
from openhands.sdk.tool.builtins import FinishAction
from openhands.sdk.utils.async_executor import AsyncExecutor
from openhands.sdk.workspace.local import LocalWorkspace


SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "question_0": {
            "type": "string",
            "title": "Variant",
            "oneOf": [{"const": "A", "title": "A"}, {"const": "B", "title": "B"}],
        },
    },
}


def _chunk(text: str) -> AgentMessageChunk:
    return AgentMessageChunk(
        session_update="agent_message_chunk",
        content=TextContentBlock(type="text", text=text),
    )


def _tool_call(tool_call_id: str) -> ToolCallStart:
    return ToolCallStart(
        session_update="tool_call",
        tool_call_id=tool_call_id,
        title="git commit",
        kind="execute",
        status="completed",
    )


def _form() -> ElicitationFormSessionMode:
    return ElicitationFormSessionMode.model_validate(
        {"sessionId": "sess-1", "toolCallId": "tc-ask", "requestedSchema": SCHEMA}
    )


@pytest.mark.asyncio
async def test_activity_between_turns_is_kept_and_reported_once():
    reported: list[int] = []
    bridge = _OpenHandsACPBridge()
    bridge.on_autonomous_activity = lambda: reported.append(1)

    await bridge.session_update("sess-1", _chunk("Tests pass. "))
    await bridge.session_update("sess-1", _chunk("Committing."))

    assert reported == [1]
    events: list = []
    bridge.on_event = events.append
    await bridge.adopt_backlog()
    assert "".join(bridge.accumulated_text) == "Tests pass. Committing."


@pytest.mark.asyncio
async def test_history_replay_is_not_kept_but_later_work_is():
    reported: list[int] = []
    bridge = _OpenHandsACPBridge()
    bridge.on_autonomous_activity = lambda: reported.append(1)

    bridge.replaying_history = True
    await bridge.session_update("sess-1", _chunk("old answer"))
    assert reported == []

    # The session has loaded; the server then works on its own.
    bridge.replaying_history = False
    await bridge.session_update("sess-1", _chunk("Tests pass."))
    assert reported == [1]


@pytest.mark.asyncio
async def test_tool_call_finishing_between_turns_reaches_the_conversation():
    """A background tool call that started in a turn and ends after it."""
    reported: list[int] = []
    bridge = _OpenHandsACPBridge()
    bridge.on_autonomous_activity = lambda: reported.append(1)
    bridge.on_event = lambda _event: None
    await bridge.session_update(
        "sess-1",
        ToolCallStart(
            session_update="tool_call",
            tool_call_id="tc-bg",
            title="npx vitest run",
            kind="execute",
            status="in_progress",
        ),
    )
    bridge.on_event = None

    await bridge.session_update(
        "sess-1",
        ToolCallProgress(
            session_update="tool_call_update", tool_call_id="tc-bg", status="completed"
        ),
    )

    assert reported == [1]
    events: list = []
    bridge.reset()
    bridge.on_event = events.append
    await bridge.adopt_backlog()
    finished = [e for e in events if isinstance(e, ACPToolCallEvent)]
    assert [(e.tool_call_id, e.title, e.status) for e in finished] == [
        ("tc-bg", "npx vitest run", "completed")
    ]


@pytest.mark.asyncio
async def test_question_between_turns_waits_for_the_conversation():
    reported: list[int] = []
    events: list = []
    bridge = _OpenHandsACPBridge()
    bridge.elicitation_enabled = True
    bridge.on_autonomous_activity = lambda: reported.append(1)

    task = asyncio.create_task(bridge.create_elicitation("Which variant?", _form()))
    await asyncio.sleep(0.05)
    assert reported == [1]
    assert not task.done()

    bridge.on_event = events.append
    await bridge.adopt_backlog()
    for _ in range(100):
        if any(isinstance(e, ACPElicitationRequestEvent) for e in events):
            break
        await asyncio.sleep(0.01)
    request = next(e for e in events if isinstance(e, ACPElicitationRequestEvent))
    bridge.respond_elicitation(request.id, "accept", {"question_0": "A"})

    response = await asyncio.wait_for(task, 1)
    assert isinstance(response, AcceptElicitationResponse)


def test_astep_shows_work_done_between_turns_without_prompting(tmp_path, monkeypatch):
    monkeypatch.setattr(acp_agent_module, "_ACP_AUTONOMOUS_TURN_QUIET_SECONDS", 0.1)
    agent = ACPAgent(acp_command=["echo", "test"])
    state = ConversationState.create(
        id=__import__("uuid").uuid4(),
        agent=agent,
        workspace=LocalWorkspace(working_dir=str(tmp_path)),
    )
    conversation = MagicMock()
    conversation.state = state
    bridge = _OpenHandsACPBridge()
    agent._client = bridge
    agent._conn = MagicMock()
    agent._session_id = "sess-1"
    triggered: list[int] = []
    agent.set_autonomous_turn_handler(lambda: triggered.append(1))
    bridge.on_autonomous_activity = agent._on_autonomous_activity
    emitted: list = []

    executor = AsyncExecutor()
    try:
        agent._executor = executor

        async def _work_on_its_own() -> None:
            await bridge.session_update("sess-1", _chunk("Tests pass. "))
            await bridge.session_update("sess-1", _tool_call("tc-1"))
            await bridge.session_update("sess-1", _chunk("Committed."))

        executor.run_async(_work_on_its_own)
        assert triggered == [1]
        assert agent.autonomous_turn_pending

        asyncio.run(agent.astep(conversation, on_event=emitted.append))
    finally:
        executor.close()

    agent._conn.prompt.assert_not_called()
    assert not agent.autonomous_turn_pending
    texts = [
        c.text
        for e in emitted
        if isinstance(e, MessageEvent)
        for c in e.llm_message.content
        if isinstance(c, TextContent)
    ]
    assert texts == ["Tests pass. "]
    assert any(
        isinstance(e, ACPToolCallEvent) and e.tool_call_id == "tc-1" for e in emitted
    )
    finish = [
        e.action
        for e in emitted
        if isinstance(e, ActionEvent) and isinstance(e.action, FinishAction)
    ]
    assert [a.message for a in finish] == ["Committed."]
    assert state.execution_status == ConversationExecutionStatus.FINISHED


@pytest.mark.asyncio
async def test_arun_takes_up_work_done_between_turns(tmp_path):
    agent = ACPAgent(acp_command=["echo", "test"])
    conversation = LocalConversation(
        agent=agent,
        workspace=str(tmp_path),
        max_iteration_per_run=3,
        stuck_detection=False,
    )
    conversation.send_message("already answered")
    conversation.state.agent_state = {
        ACP_LAST_PROMPT_USER_MESSAGE_ID: conversation.state.last_user_message_id
    }
    conversation.state.execution_status = ConversationExecutionStatus.FINISHED
    agent._autonomous_turn_pending = True
    prompts_seen: list[MessageEvent | None] = []

    async def adopting_astep(
        self: ACPAgent,
        conv: LocalConversation,
        on_event: ConversationCallbackType,  # noqa: ARG001
        on_token: ConversationTokenCallbackType | None = None,  # noqa: ARG001
        prompt_message: MessageEvent | None = None,
    ) -> None:
        prompts_seen.append(prompt_message)
        self._autonomous_turn_pending = False
        conv.state.transition(ConversationExecutionStatus.FINISHED, "test")

    from unittest.mock import patch

    with (
        patch.object(ACPAgent, "init_state", autospec=True),
        patch.object(ACPAgent, "astep", new=adopting_astep),
    ):
        await asyncio.wait_for(conversation.arun(), timeout=1.0)

    assert prompts_seen == [None]
    assert conversation.state.execution_status == ConversationExecutionStatus.FINISHED
