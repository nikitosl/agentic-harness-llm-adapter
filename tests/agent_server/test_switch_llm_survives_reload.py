"""Real-like end-to-end test that a conversation's agent lives only in
base_state.json.

Drives the *real* ``ConversationService`` against a *real* on-disk
persistence directory (no mocks of the conversation, event service, or SDK):
meta.json never carries the agent, so a duplicated agent copy cannot revert
the persisted one on reload.
"""

import json

import pytest

from openhands.agent_server.conversation_service import ConversationService
from openhands.agent_server.models import StartConversationRequest
from openhands.sdk import LLM
from openhands.sdk.workspace import LocalWorkspace
from tests.fixtures.agents import FixtureAgent


def _request(workspace_dir, model: str, usage_id: str) -> StartConversationRequest:
    return StartConversationRequest(
        agent=FixtureAgent(llm=LLM(model=model, usage_id=usage_id)),
        workspace=LocalWorkspace(working_dir=str(workspace_dir)),
    )


def _read_json(path):
    return json.loads(path.read_text())


@pytest.mark.asyncio
async def test_new_conversation_agent_only_in_base_state(tmp_path):
    """A brand-new conversation persists the agent to base_state.json only —
    never to meta.json — so the duplication that caused the bug cannot recur.
    """
    conversations_dir = tmp_path / "conversations"
    workspace_dir = tmp_path / "workspace"
    workspace_dir.mkdir()

    async with ConversationService(conversations_dir=conversations_dir) as service:
        info, _ = await service.start_conversation(
            _request(workspace_dir, "gpt-4o", "primary")
        )
        conv_id = info.id

    conv_dir = conversations_dir / conv_id.hex
    meta = _read_json(conv_dir / "meta.json")
    base_state = _read_json(conv_dir / "base_state.json")
    assert "agent" not in meta
    assert base_state["agent"]["llm"]["model"] == "gpt-4o"
