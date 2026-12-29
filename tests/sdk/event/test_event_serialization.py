"""Comprehensive tests for event serialization and deserialization."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from openhands.sdk.conversation.event_store import EventLog
from openhands.sdk.event import (
    ActionEvent,
    AgentErrorEvent,
    Event,
    MessageEvent,
    ObservationEvent,
    SystemPromptEvent,
)
from openhands.sdk.event.error_classification import FailureKind
from openhands.sdk.io.local import LocalFileStore
from openhands.sdk.llm import (
    Message,
    MessageToolCall,
    TextContent,
)
from openhands.sdk.tool import Action, Observation


class EventSerializationMockEvent(Event):
    test_field: str = "test_value"


class EventsSerializationMockAction(Action):
    """Mock action for testing."""

    def execute(self) -> "EventsSerializationMockObservation":
        return EventsSerializationMockObservation(
            content=[TextContent(text="mock result")]
        )


class EventsSerializationMockObservation(Observation):
    """Mock observation for testing."""

    pass


def test_event_base_serialization() -> None:
    """Test basic Event serialization/deserialization."""
    event = EventSerializationMockEvent(source="agent", test_field="custom_value")

    json_data = event.model_dump_json()
    deserialized = EventSerializationMockEvent.model_validate_json(json_data)
    assert deserialized == event


def test_system_prompt_event_serialization() -> None:
    """Test SystemPromptEvent serialization/deserialization."""
    event = SystemPromptEvent(
        system_prompt=TextContent(text="You are a helpful assistant")
    )

    json_data = event.model_dump_json()
    deserialized = SystemPromptEvent.model_validate_json(json_data)
    assert deserialized == event


def test_system_prompt_event_still_sends_empty_tools() -> None:
    """Clients on released SDKs require `tools`, so it is sent empty."""
    event = SystemPromptEvent(system_prompt=TextContent(text="prompt"))

    data = event.model_dump(mode="json")

    assert data["tools"] == []
    assert SystemPromptEvent.model_validate(data) == event


def test_system_prompt_event_schema_declares_tools_always_empty() -> None:
    """The API schema says what `tools` holds: nothing, not untyped items."""
    schema = SystemPromptEvent.model_json_schema(mode="serialization")

    tools = schema["properties"]["tools"]

    assert tools["type"] == "array"
    assert tools["maxItems"] == 0
    assert tools["items"] != {}


def test_system_prompt_event_loads_stored_tools_and_sends_them_empty() -> None:
    """Events stored before the field was retired carry real tool definitions."""
    stored = {
        "kind": "SystemPromptEvent",
        "source": "agent",
        "system_prompt": {"type": "text", "text": "prompt"},
        "tools": [{"name": "terminal", "description": "Run commands"}],
    }

    event = SystemPromptEvent.model_validate(stored)

    assert event.system_prompt.text == "prompt"
    assert event.model_dump(mode="json")["tools"] == []


def test_action_event_serialization() -> None:
    """Test ActionEvent serialization/deserialization."""
    action = EventsSerializationMockAction()
    tool_call = MessageToolCall(
        id="call_123",
        name="mock_tool",
        arguments="{}",
        origin="completion",
    )
    event = ActionEvent(
        thought=[TextContent(text="I need to do something")],
        action=action,
        tool_name="mock_tool",
        tool_call_id="call_123",
        tool_call=tool_call,
        llm_response_id="response_456",
    )

    json_data = event.model_dump_json()
    deserialized = ActionEvent.model_validate_json(json_data)

    # Check that the core fields are preserved
    assert deserialized.id == event.id
    assert deserialized.timestamp == event.timestamp
    assert deserialized.source == event.source
    assert deserialized.thought == event.thought
    assert deserialized.tool_name == event.tool_name
    assert deserialized.tool_call_id == event.tool_call_id
    assert deserialized.tool_call == event.tool_call
    assert deserialized.llm_response_id == event.llm_response_id
    # Action is deserialized as Action, so we can't check exact equality


def test_observation_event_serialization() -> None:
    """Test ObservationEvent serialization/deserialization."""
    observation = EventsSerializationMockObservation(
        content=[TextContent(text="test result")]
    )
    event = ObservationEvent(
        observation=observation,
        action_id="action_123",
        tool_name="mock_tool",
        tool_call_id="call_123",
    )

    json_data = event.model_dump_json()
    deserialized = ObservationEvent.model_validate_json(json_data)

    # Check that the core fields are preserved
    assert deserialized.id == event.id
    assert deserialized.timestamp == event.timestamp
    assert deserialized.source == event.source
    assert deserialized.action_id == event.action_id
    assert deserialized.tool_name == event.tool_name
    assert deserialized.tool_call_id == event.tool_call_id
    # Observation is deserialized as Observation, so we can't check exact equality


def test_message_event_serialization() -> None:
    """Test MessageEvent serialization/deserialization."""
    from openhands.sdk.llm import Message

    llm_message = Message(
        role="user",
        content=[TextContent(text="Hello, world!")],
    )
    event = MessageEvent(source="user", llm_message=llm_message)

    json_data = event.model_dump_json()
    deserialized = MessageEvent.model_validate_json(json_data)
    assert deserialized == event


def test_agent_error_event_serialization() -> None:
    """Test AgentErrorEvent serialization/deserialization."""
    event = AgentErrorEvent(
        error="Something went wrong", tool_call_id="call_001", tool_name="test_tool"
    )

    json_data = event.model_dump_json()
    deserialized = AgentErrorEvent.model_validate_json(json_data)
    assert deserialized == event


@pytest.mark.parametrize("recovery_reason", [None, "server_restart"])
def test_agent_error_provenance_survives_event_log_round_trip(
    tmp_path: Path, recovery_reason: str | None
) -> None:
    payload = {
        "kind": "AgentErrorEvent",
        "source": "agent",
        "error": "Interrupted execution",
        "tool_call_id": "call_001",
        "tool_name": "test_tool",
        "classification": {"kind": "internal", "retryable": False},
    }
    if recovery_reason is not None:
        payload["recovery_reason"] = recovery_reason
    event = Event.model_validate_json(json.dumps(payload))
    assert isinstance(event, AgentErrorEvent)
    assert event.recovery_reason == recovery_reason

    store = LocalFileStore(str(tmp_path))
    log = EventLog(store)
    log.append(event)
    del log
    restored = EventLog(store)[0]

    assert isinstance(restored, AgentErrorEvent)
    assert restored == event
    assert restored.recovery_reason == recovery_reason
    assert restored.classification is not None
    assert restored.classification.kind == FailureKind.INTERNAL
    assert restored.classification.retryable is False


def test_extra_fields_forbidden():
    """Test that extra fields are forbidden in events."""
    data_with_extra = {
        "type": "SystemPromptEvent",
        "source": "agent",
        "id": "test-id",
        "timestamp": "2023-01-01T00:00:00",
        "system_prompt": {"text": "Test"},
        "extra_field": "should_not_be_allowed",
    }

    with pytest.raises(ValidationError) as exc_info:
        SystemPromptEvent.model_validate(data_with_extra)

    assert "extra_forbidden" in str(exc_info.value)


def test_event_deserialize():
    original = MessageEvent(
        source="user",
        llm_message=Message(
            role="user",
            content=[TextContent(text="Hello There!")],
        ),
        activated_skills=[],
        extended_content=[],
    )
    dumped = original.model_dump_json()
    loaded = Event.model_validate_json(dumped)
    assert loaded == original
