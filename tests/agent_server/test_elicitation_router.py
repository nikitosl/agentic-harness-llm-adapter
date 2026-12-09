"""Tests for POST /api/conversations/{id}/elicitations/{request_id}/respond."""

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from acp.schema import (
    AcceptElicitationResponse,
    DeclineElicitationResponse,
    ElicitationFormSessionMode,
)
from fastapi import FastAPI

from openhands.agent_server.api import add_domain_error_handler
from openhands.agent_server.conversation_service import ConversationService
from openhands.agent_server.dependencies import (
    get_conversation_service,
    get_settings_store,
)
from openhands.agent_server.event_router import event_router
from openhands.agent_server.models import StartConversationRequest
from openhands.agent_server.persistence import ServerStores
from openhands.sdk import LLM
from openhands.sdk.agent import ACPAgent
from openhands.sdk.agent.acp_agent import _OpenHandsACPBridge
from openhands.sdk.event import ACPElicitationRequestEvent
from openhands.sdk.workspace import LocalWorkspace
from tests.agent_server.conftest import install_test_context
from tests.fixtures.agents import FixtureAgent


FORM = ElicitationFormSessionMode.model_validate(
    {
        "sessionId": "sess-1",
        "requestedSchema": {
            "type": "object",
            "properties": {
                "question_0": {
                    "type": "string",
                    "oneOf": [{"const": "Redis", "title": "Redis"}],
                }
            },
        },
    }
)


@pytest.fixture(autouse=True)
def no_acp_subprocess(monkeypatch):
    monkeypatch.setattr(ACPAgent, "init_state", lambda self, state, on_event: None)


@pytest.fixture
async def service(tmp_path) -> AsyncIterator[ConversationService]:
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        yield service


@pytest.fixture
async def client(
    service, server_stores: ServerStores
) -> AsyncIterator[httpx.AsyncClient]:
    app = FastAPI()
    add_domain_error_handler(app)
    install_test_context(app)
    app.dependency_overrides[get_settings_store] = lambda: server_stores.settings
    app.include_router(event_router, prefix="/api")
    app.dependency_overrides[get_conversation_service] = lambda: service
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _start(service, tmp_path, agent) -> UUID:
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    info, _ = await service.start_conversation(
        StartConversationRequest(
            agent=agent, workspace=LocalWorkspace(working_dir=str(workspace))
        )
    )
    return info.id


async def _ask(service, cid: UUID) -> tuple[asyncio.Task, str]:
    """Put a pending question on the conversation's ACP bridge."""
    event_service = await service.get_event_service(cid)
    assert event_service is not None
    events: list = []
    bridge = _OpenHandsACPBridge()
    bridge.elicitation_enabled = True
    bridge.on_event = events.append
    event_service.get_conversation().agent._client = bridge
    task = asyncio.create_task(bridge.create_elicitation("Which cache?", FORM))
    for _ in range(100):
        requests = [e for e in events if isinstance(e, ACPElicitationRequestEvent)]
        if requests:
            return task, requests[0].id
        await asyncio.sleep(0.01)
    raise AssertionError("no question")


def _url(cid: UUID, request_id: str) -> str:
    return f"/api/conversations/{cid}/elicitations/{request_id}/respond"


@pytest.mark.asyncio
async def test_an_answer_reaches_the_waiting_agent(client, service, tmp_path):
    cid = await _start(service, tmp_path, ACPAgent(acp_command=["echo"]))
    task, request_id = await _ask(service, cid)

    response = await client.post(
        _url(cid, request_id),
        json={"action": "accept", "content": {"question_0": "Redis"}},
    )

    assert response.status_code == 200, response.text
    answer = await asyncio.wait_for(task, 1)
    assert isinstance(answer, AcceptElicitationResponse)
    assert answer.content == {"question_0": "Redis"}


@pytest.mark.asyncio
async def test_decline_needs_no_content(client, service, tmp_path):
    cid = await _start(service, tmp_path, ACPAgent(acp_command=["echo"]))
    task, request_id = await _ask(service, cid)

    response = await client.post(_url(cid, request_id), json={"action": "decline"})

    assert response.status_code == 200, response.text
    assert isinstance(await asyncio.wait_for(task, 1), DeclineElicitationResponse)


@pytest.mark.asyncio
async def test_answers_to_no_pending_question_are_refused(client, service, tmp_path):
    cid = await _start(service, tmp_path, ACPAgent(acp_command=["echo"]))
    task, request_id = await _ask(service, cid)

    unknown = await client.post(_url(cid, "missing"), json={"action": "decline"})
    no_content = await client.post(_url(cid, request_id), json={"action": "accept"})
    bad_action = await client.post(_url(cid, request_id), json={"action": "maybe"})
    first = await client.post(_url(cid, request_id), json={"action": "decline"})
    second = await client.post(_url(cid, request_id), json={"action": "decline"})
    await asyncio.wait_for(task, 1)

    assert unknown.status_code == 400
    assert no_content.status_code == 400
    assert bad_action.status_code == 422
    assert first.status_code == 200
    assert second.status_code == 400


@pytest.mark.asyncio
async def test_an_openhands_agent_has_no_questions_to_answer(client, service, tmp_path):
    cid = await _start(
        service,
        tmp_path,
        FixtureAgent(
            llm=LLM(model="gpt-4o", usage_id="test-llm", api_key="k"), tools=[]
        ),
    )

    response = await client.post(_url(cid, "q"), json={"action": "decline"})

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_conversation_info_shows_a_question_waiting_for_an_answer(
    client, service, tmp_path
):
    cid = await _start(service, tmp_path, ACPAgent(acp_command=["echo"]))

    async def waiting() -> tuple[bool, bool]:
        info = await service.get_conversation(cid)
        page = await service.search_conversations()
        [row] = [item for item in page.items if item.id == cid]
        assert info is not None
        return info.waiting_for_answer, row.waiting_for_answer

    assert await waiting() == (False, False)
    task, request_id = await _ask(service, cid)
    assert await waiting() == (True, True)

    await client.post(_url(cid, request_id), json={"action": "decline"})
    await asyncio.wait_for(task, 1)
    assert await waiting() == (False, False)
