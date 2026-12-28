"""A damaged event log must not make a persisted conversation unloadable.

Losing one event file (a partially synced store, an overeager cleanup tool, or
the secret-masking rewrite from #6160) used to strand the whole conversation:
the scan stopped at the gap, the persisted leaf resolved to an unknown id, and
every event route failed with 500 "Unknown event_id" after a restart (#6174).

Now every surviving event is indexed, a lost ancestor is bridged so the branch
keeps its system prompt, and a lost HEAD is moved once on load.
"""

import os
import uuid

from openhands.sdk import LLM
from openhands.sdk.conversation.state import ConversationState
from openhands.sdk.event import SystemPromptEvent
from openhands.sdk.event.llm_convertible import MessageEvent
from openhands.sdk.io import LocalFileStore
from openhands.sdk.llm import Message, TextContent
from openhands.sdk.workspace import LocalWorkspace
from tests.fixtures.agents import FixtureAgent


def _agent() -> FixtureAgent:
    return FixtureAgent(llm=LLM(model="test-model", usage_id="test-usage"))


def _user_event(text: str, event_id: str | None = None) -> MessageEvent:
    event = MessageEvent(
        llm_message=Message(role="user", content=[TextContent(text=text)]),
        source="user",
    )
    return event.model_copy(update={"id": event_id}) if event_id else event


def _init_state(state: ConversationState) -> None:
    """Record the system prompt an agent emits when a conversation starts."""
    state.append_event(
        SystemPromptEvent(system_prompt=TextContent(text="system prompt"))
    )


def _open(tmp_path, cid, agent: FixtureAgent | None = None) -> ConversationState:
    return ConversationState.create(
        id=cid,
        agent=agent,
        workspace=LocalWorkspace(working_dir=str(tmp_path)),
        file_store=LocalFileStore(str(tmp_path)),
    )


def _create_state(tmp_path, *, system_prompt: bool = True) -> ConversationState:
    """[SystemPromptEvent, event 0, event 1, event 2], or just the three events."""
    state = _open(tmp_path, uuid.uuid4(), _agent())
    if system_prompt:
        _init_state(state)
    for i in range(3):
        state.append_event(_user_event(f"event {i}"))
    return state


def _delete_event_file(tmp_path, disk_index: int) -> None:
    events_dir = os.path.join(str(tmp_path), "events")
    prefix = f"event-{disk_index:05d}-"
    name = next(n for n in os.listdir(events_dir) if n.startswith(prefix))
    os.remove(os.path.join(events_dir, name))


def _delete_all_event_files(tmp_path) -> None:
    events_dir = os.path.join(str(tmp_path), "events")
    for name in os.listdir(events_dir):
        if name.startswith("event-"):
            os.remove(os.path.join(events_dir, name))


def test_missing_middle_event_file_keeps_the_system_prompt_on_the_branch(tmp_path):
    state = _create_state(tmp_path)
    ids = [e.id for e in state.events]

    _delete_event_file(tmp_path, 2)  # event 1
    reloaded = _open(tmp_path, state.id)

    assert len(reloaded.events) == 3
    for evt_id in [ids[0], ids[1], ids[3]]:
        assert reloaded.events[reloaded.events.get_index(evt_id)].id == evt_id
    # The branch is bridged over the hole, so it still starts at the prompt
    # and keeps the history before the lost event.
    assert [e.id for e in reloaded.active_branch()] == [ids[0], ids[1], ids[3]]
    assert isinstance(reloaded.active_branch()[0], SystemPromptEvent)


def test_missing_leaf_event_file_moves_head_once(tmp_path, caplog):
    state = _create_state(tmp_path)
    ids = [e.id for e in state.events]

    _delete_event_file(tmp_path, 3)  # the leaf, event 2
    with caplog.at_level("WARNING"):
        reloaded = _open(tmp_path, state.id)

    assert reloaded.leaf_event_id == ids[2]
    assert [e.id for e in reloaded.active_branch()] == ids[:3]
    assert f"moved HEAD to '{ids[2]}'" in caplog.text
    assert reloaded.append_event(_user_event("after recovery")) == 3

    # The move was persisted: the next load has nothing left to repair.
    caplog.clear()
    with caplog.at_level("WARNING"):
        again = _open(tmp_path, state.id)
    assert "moved HEAD" not in caplog.text
    assert again.leaf_event_id == reloaded.leaf_event_id


def test_every_event_file_lost_still_accepts_events(tmp_path):
    state = _create_state(tmp_path)

    _delete_all_event_files(tmp_path)
    reloaded = _open(tmp_path, state.id)

    assert len(reloaded.events) == 0
    assert reloaded.leaf_event_id is None
    _init_state(reloaded)
    assert isinstance(reloaded.events[0], SystemPromptEvent)
    assert reloaded.append_event(_user_event("after recovery")) == 1


def test_legacy_log_with_a_gap_reloads_after_an_append(tmp_path):
    """Legacy events (no parent_id) chain by index; a new event behind the gap
    must not sort before the last survivor and close a cycle on reload."""
    state = _open(tmp_path, uuid.uuid4(), _agent())
    for i, c in enumerate("abc"):
        state._events.append(_user_event(f"legacy {i}", f"{c * 8}-0000-4000-8000-0"))
    _delete_event_file(tmp_path, 1)

    reloaded = _open(tmp_path, state.id)
    reloaded.append_event(_user_event("new", "11111111-0000-4000-8000-0"))
    again = _open(tmp_path, state.id)

    assert [e.id[:1] for e in again.active_branch()] == ["a", "c", "1"]


def test_intact_log_loads_unchanged(tmp_path):
    state = _create_state(tmp_path, system_prompt=False)

    reloaded = _open(tmp_path, state.id)

    assert len(reloaded.events) == 3
    assert [e.id for e in reloaded.active_branch()] == [e.id for e in reloaded.events]
