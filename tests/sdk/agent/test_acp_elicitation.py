"""ACP form elicitations reach the person instead of being declined (#6765)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from acp.schema import (
    AcceptElicitationResponse,
    CancelElicitationResponse,
    DeclineElicitationResponse,
    ElicitationFormSessionMode,
)

import openhands.sdk.agent.acp_agent as acp_agent_module
from openhands.sdk.agent.acp_agent import ACPAgent, _OpenHandsACPBridge
from openhands.sdk.event import (
    ACPElicitationRequestEvent,
    ACPElicitationResponseEvent,
    MessageEvent,
)
from openhands.sdk.llm import Message, TextContent


SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "question_0": {
            "type": "string",
            "title": "Cache",
            "oneOf": [
                {"const": "Redis", "title": "Redis", "description": "Fast"},
                {"const": "SQLite", "title": "SQLite"},
            ],
        },
        "question_0_custom": {"type": "string", "title": "Other"},
    },
}


def _form(tool_call_id: str | None = "tc-1") -> ElicitationFormSessionMode:
    return ElicitationFormSessionMode.model_validate(
        {"sessionId": "sess-1", "toolCallId": tool_call_id, "requestedSchema": SCHEMA}
    )


def _bridge(events: list) -> _OpenHandsACPBridge:
    bridge = _OpenHandsACPBridge()
    bridge.elicitation_enabled = True
    bridge.on_event = events.append
    return bridge


async def _wait_for_request(events: list) -> ACPElicitationRequestEvent:
    for _ in range(100):
        for event in events:
            if isinstance(event, ACPElicitationRequestEvent):
                return event
        await asyncio.sleep(0.01)
    raise AssertionError("no elicitation request event")


@pytest.mark.asyncio
async def test_declines_when_disabled():
    events: list = []
    bridge = _bridge(events)
    bridge.elicitation_enabled = False

    response = await bridge.create_elicitation("Which cache?", _form())

    assert isinstance(response, DeclineElicitationResponse)
    assert events == []


@pytest.mark.asyncio
async def test_declines_without_a_conversation_to_ask_in():
    bridge = _OpenHandsACPBridge()
    bridge.elicitation_enabled = True

    response = await bridge.create_elicitation("Which cache?", _form())

    assert isinstance(response, DeclineElicitationResponse)


@pytest.mark.asyncio
async def test_question_is_shown_and_the_answer_goes_back():
    events: list = []
    bridge = _bridge(events)

    task = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    assert request.message == "Which cache?"
    assert request.requested_schema == SCHEMA
    assert request.tool_call_id == "tc-1"
    assert bridge.pending_elicitation_ids() == [request.id]

    bridge.respond_elicitation(request.id, "accept", {"question_0": "Redis"})
    response = await asyncio.wait_for(task, 1)

    assert isinstance(response, AcceptElicitationResponse)
    assert response.content is not None
    assert response.content["question_0"] == "Redis"
    answer = events[-1]
    assert isinstance(answer, ACPElicitationResponseEvent)
    assert answer.request_id == request.id
    assert answer.action == "accept"
    assert answer.content == {"question_0": "Redis"}
    assert bridge.pending_elicitation_ids() == []


@pytest.mark.asyncio
async def test_decline_goes_back_as_decline():
    events: list = []
    bridge = _bridge(events)

    task = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    bridge.respond_elicitation(request.id, "decline")

    assert isinstance(await asyncio.wait_for(task, 1), DeclineElicitationResponse)
    assert events[-1].action == "decline"
    assert events[-1].content is None


@pytest.mark.asyncio
async def test_second_answer_and_unknown_question_are_refused():
    events: list = []
    bridge = _bridge(events)

    task = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    bridge.respond_elicitation(request.id, "decline")
    await asyncio.wait_for(task, 1)

    with pytest.raises(ValueError):
        bridge.respond_elicitation(request.id, "decline")
    with pytest.raises(ValueError):
        bridge.respond_elicitation("no-such-question", "decline")


@pytest.mark.asyncio
async def test_accept_needs_content():
    events: list = []
    bridge = _bridge(events)

    task = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    with pytest.raises(ValueError):
        bridge.respond_elicitation(request.id, "accept")
    bridge.respond_elicitation(request.id, "cancel")
    await asyncio.wait_for(task, 1)


@pytest.mark.asyncio
async def test_cancel_pending_cancels_every_question():
    events: list = []
    bridge = _bridge(events)

    task = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    bridge.cancel_pending_elicitations()

    assert isinstance(await asyncio.wait_for(task, 1), CancelElicitationResponse)
    assert events[-1].request_id == request.id
    assert events[-1].action == "cancel"


@pytest.mark.asyncio
async def test_cancelled_request_is_recorded_as_cancelled():
    events: list = []
    bridge = _bridge(events)

    task = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert events[-1].request_id == request.id
    assert events[-1].action == "cancel"
    assert bridge.pending_elicitation_ids() == []


@pytest.mark.asyncio
async def test_answer_from_another_thread():
    events: list = []
    bridge = _bridge(events)

    task = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    await asyncio.to_thread(
        bridge.respond_elicitation, request.id, "accept", {"question_0": "SQLite"}
    )

    assert isinstance(await asyncio.wait_for(task, 1), AcceptElicitationResponse)


@pytest.mark.asyncio
async def test_waiting_for_the_person_is_not_idle():
    events: list = []
    bridge = _bridge(events)
    bridge._last_activity_monotonic = 0.0  # long ago

    task = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    assert bridge.seconds_since_last_activity() == 0.0

    bridge.respond_elicitation(request.id, "decline")
    await asyncio.wait_for(task, 1)
    assert bridge.seconds_since_last_activity() < 5


def test_client_capabilities_advertise_forms_only_when_enabled():
    assert ACPAgent(acp_command=["x"])._acp_client_capabilities() is None
    capabilities = ACPAgent(
        acp_command=["x"], acp_elicitation=True
    )._acp_client_capabilities()
    assert capabilities is not None
    assert capabilities.elicitation is not None
    assert capabilities.elicitation.form is not None
    assert capabilities.elicitation.url is None


def test_agent_respond_needs_a_running_session():
    with pytest.raises(ValueError):
        ACPAgent(acp_command=["x"]).respond_elicitation("q", "decline")


@pytest.mark.asyncio
async def test_agent_respond_and_session_cancel_reach_the_bridge():
    events: list = []
    bridge = _bridge(events)
    agent = ACPAgent(acp_command=["x"], acp_elicitation=True)
    agent._client = bridge

    first = asyncio.create_task(bridge.create_elicitation("Which cache?", _form()))
    request = await _wait_for_request(events)
    agent.respond_elicitation(request.id, "decline")
    assert isinstance(await asyncio.wait_for(first, 1), DeclineElicitationResponse)

    events.clear()
    second = asyncio.create_task(bridge.create_elicitation("Again?", _form()))
    await _wait_for_request(events)
    agent._request_session_cancel()
    assert isinstance(await asyncio.wait_for(second, 1), CancelElicitationResponse)


def test_unanswered_questions_from_before_a_restart_are_cancelled():
    answered = ACPElicitationRequestEvent(message="a", requested_schema=SCHEMA)
    orphan = ACPElicitationRequestEvent(message="b", requested_schema=SCHEMA)
    history = [
        answered,
        ACPElicitationResponseEvent(request_id=answered.id, action="decline"),
        MessageEvent(
            source="user",
            llm_message=Message(role="user", content=[TextContent(text="hi")]),
        ),
        orphan,
    ]
    emitted: list = []

    ACPAgent._cancel_orphaned_elicitations(history, emitted.append)

    assert len(emitted) == 1
    assert emitted[0].request_id == orphan.id
    assert emitted[0].action == "cancel"


def test_events_round_trip():
    request = ACPElicitationRequestEvent(
        message="Which cache?", requested_schema=SCHEMA, tool_call_id="tc-1"
    )
    answer = ACPElicitationResponseEvent(
        request_id=request.id, action="accept", content={"question_0": "Redis"}
    )
    from openhands.sdk.event import Event

    assert Event.model_validate_json(request.model_dump_json()) == request
    assert Event.model_validate_json(answer.model_dump_json()) == answer
    assert request.source == "agent"
    assert answer.source == "user"


def test_elicitations_need_the_unstable_protocol_on_the_connection(monkeypatch):
    """ACP routes `elicitation/create` only on a connection with the unstable
    protocol on; without it the server's question fails as method-not-found."""
    made: list[dict] = []
    monkeypatch.setattr(
        acp_agent_module,
        "_ACPClientConnection",
        lambda *args, **kwargs: made.append(kwargs),
    )

    ACPAgent(acp_command=["x"], acp_elicitation=True)._open_acp_connection(
        "client", "writer", "reader"
    )
    ACPAgent(acp_command=["x"])._open_acp_connection("client", "writer", "reader")

    assert made == [{"use_unstable_protocol": True}, {"use_unstable_protocol": False}]
