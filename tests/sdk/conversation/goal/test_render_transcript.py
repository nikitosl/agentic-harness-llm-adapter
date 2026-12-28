"""The exact transcript the goal judge sees for an ACP agent's turn.

An ACP turn persists the user's message, the ACP server's tool calls (which
are not LLM-convertible), state updates, and the FinishAction/FinishObservation
pair that closes the turn. The judge sees only the messages and the finish.
"""

import json

from openhands.sdk.conversation.goal import judge_goal
from openhands.sdk.conversation.goal.judge import _render_transcript
from openhands.sdk.event import (
    ACPToolCallEvent,
    ActionEvent,
    ConversationStateUpdateEvent,
    LLMConvertibleEvent,
    MessageEvent,
    ObservationEvent,
    SystemPromptEvent,
)
from openhands.sdk.llm import Message, MessageToolCall, TextContent
from openhands.sdk.tool import FinishAction, FinishObservation
from tests.fixtures.test_llm import TestLLM


def _acp_turn() -> list:
    answer = "Fixed the failing test; token <secret-hidden> was not logged."
    finish = ActionEvent(
        thought=[],
        action=FinishAction(message=answer),
        tool_name="finish",
        tool_call_id="call-1",
        tool_call=MessageToolCall(
            id="call-1",
            name="finish",
            arguments=json.dumps({"message": answer}),
            origin="completion",
        ),
        llm_response_id="response-1",
    )
    return [
        SystemPromptEvent(
            system_prompt=TextContent(text="<SOUL>...big system prompt...</SOUL>")
        ),
        MessageEvent(
            source="user",
            llm_message=Message(
                role="user", content=[TextContent(text="Fix the failing test")]
            ),
        ),
        ACPToolCallEvent(tool_call_id="acp-1", title="uv run pytest", status="done"),
        ConversationStateUpdateEvent(key="execution_status", value="running"),
        finish,
        ObservationEvent(
            observation=FinishObservation.from_text(text=answer),
            action_id=finish.id,
            tool_name="finish",
            tool_call_id="call-1",
        ),
    ]


def test_render_transcript_for_judge():
    events = _acp_turn()
    convertible = [e for e in events if isinstance(e, LLMConvertibleEvent)]

    transcript = _render_transcript(convertible)

    # The system prompt and the ACP server's own tool calls are left out; the
    # user's request and the finished turn are what the judge audits.
    assert transcript == (
        "user: Fix the failing test\n\n"
        "tool: Fixed the failing test; token <secret-hidden> was not logged."
    )

    judge = TestLLM.from_messages(
        [
            Message(
                role="assistant",
                content=[TextContent(text='{"score": 0.8, "complete": true}')],
            )
        ]
    )
    verdict = judge_goal(judge, "Fix the failing test", events)
    assert verdict.complete is True
    assert verdict.score == 0.8
