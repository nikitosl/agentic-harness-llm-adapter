"""Tests for parent/child conversation relationships."""

import asyncio
import threading
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openhands.agent_server.api import add_domain_error_handler
from openhands.agent_server.config import Config
from openhands.agent_server.conversation_router import conversation_router
from openhands.agent_server.conversation_service import (
    ConversationService,
    subtask_agent_name,
)
from openhands.agent_server.dependencies import get_conversation_service
from openhands.agent_server.event_service import EventService, RunSlot
from openhands.agent_server.exceptions import (
    ConversationRunLimitExceeded,
    InvalidParentConversation,
)
from openhands.agent_server.message_sender import SenderError
from openhands.agent_server.models import (
    ConversationInfo,
    SendMessageRequest,
    StartChildConversationRequest,
    StartChildConversationResponse,
    StartConversationRequest,
)
from openhands.agent_server.persistence import PersistedSettings, ServerStores
from openhands.sdk import LLM, Message, TextContent
from openhands.sdk.agent.acp_agent import ACPAgent
from openhands.sdk.agent.base import AgentBase
from openhands.sdk.conversation.request import ConversationWorktreeOptions
from openhands.sdk.conversation.state import (
    ConversationExecutionStatus,
    ConversationState,
)
from openhands.sdk.event import ActionEvent, MessageEvent
from openhands.sdk.git.exceptions import GitCommandError
from openhands.sdk.git.utils import run_git_command
from openhands.sdk.launch import LaunchStores
from openhands.sdk.llm import MessageToolCall
from openhands.sdk.profiles.agent_profile import ACPAgentProfile
from openhands.sdk.profiles.resolver import ProfileNotFound
from openhands.sdk.tool.builtins import FinishAction
from openhands.sdk.workspace import LocalWorkspace
from tests.fixtures.agents import FixtureAgent
from tests.sdk.launch import fakes


def _start_request(
    workspace_dir: Path,
    parent_conversation_id: UUID | None = None,
    conversation_id: UUID | None = None,
) -> StartConversationRequest:
    return StartConversationRequest(
        agent=FixtureAgent(llm=LLM(model="gpt-4o", usage_id="test-llm")),
        workspace=LocalWorkspace(working_dir=str(workspace_dir)),
        parent_conversation_id=parent_conversation_id,
        conversation_id=conversation_id,
    )


@pytest.fixture
def workspace_dir(tmp_path) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return workspace


@pytest.mark.asyncio
async def test_start_conversation_records_parent(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent_info, _ = await service.start_conversation(_start_request(workspace_dir))
        child_info, is_new = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )

        assert is_new
        assert child_info.parent_conversation_id == parent_info.id
        assert child_info.sub_conversation_ids == []


@pytest.mark.asyncio
async def test_parent_lists_children_and_children_report_parent(
    tmp_path, workspace_dir
):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent_info, _ = await service.start_conversation(_start_request(workspace_dir))
        child_a, _ = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )
        child_b, _ = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )

        parent = await service.get_conversation(parent_info.id)
        assert parent is not None
        assert sorted(parent.sub_conversation_ids, key=str) == sorted(
            [child_a.id, child_b.id], key=str
        )
        assert parent.parent_conversation_id is None

        for child_id in (child_a.id, child_b.id):
            child = await service.get_conversation(child_id)
            assert child is not None
            assert child.parent_conversation_id == parent_info.id


@pytest.mark.asyncio
async def test_relationship_survives_service_reload(tmp_path, workspace_dir):
    conversations_dir = tmp_path / "conversations"
    async with ConversationService(conversations_dir=conversations_dir) as service:
        parent_info, _ = await service.start_conversation(_start_request(workspace_dir))
        child_info, _ = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )

    # Fresh service over the same directory exercises _load_catalog_sync.
    async with ConversationService(conversations_dir=conversations_dir) as service:
        parent = await service.get_conversation(parent_info.id)
        child = await service.get_conversation(child_info.id)
        assert parent is not None and child is not None
        assert child.parent_conversation_id == parent_info.id
        assert parent.sub_conversation_ids == [child_info.id]


@pytest.mark.asyncio
async def test_unknown_parent_is_rejected(tmp_path, workspace_dir):
    missing_parent_id = uuid4()
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        with pytest.raises(InvalidParentConversation, match=str(missing_parent_id)):
            await service.start_conversation(
                _start_request(workspace_dir, parent_conversation_id=missing_parent_id)
            )


@pytest.mark.asyncio
async def test_self_parent_is_rejected(tmp_path, workspace_dir):
    conversation_id = uuid4()
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        with pytest.raises(InvalidParentConversation, match="its own parent"):
            await service.start_conversation(
                _start_request(
                    workspace_dir,
                    parent_conversation_id=conversation_id,
                    conversation_id=conversation_id,
                )
            )


@pytest.mark.asyncio
async def test_cross_workspace_parent_is_rejected(tmp_path):
    workspace_a = tmp_path / "workspace-a"
    workspace_a.mkdir()
    workspace_b = tmp_path / "workspace-b"
    workspace_b.mkdir()
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent_info, _ = await service.start_conversation(_start_request(workspace_a))
        with pytest.raises(InvalidParentConversation, match="different workspace"):
            await service.start_conversation(
                _start_request(workspace_b, parent_conversation_id=parent_info.id)
            )


@pytest.mark.asyncio
async def test_delete_parent_orphans_children(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent_info, _ = await service.start_conversation(_start_request(workspace_dir))
        child_a, _ = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )
        child_b, _ = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )

        assert await service.delete_conversation(parent_info.id)

        # Children survive as top-level conversations; the pointer dangles.
        for child_id in (child_a.id, child_b.id):
            child = await service.get_conversation(child_id)
            assert child is not None
            assert child.parent_conversation_id == parent_info.id


@pytest.mark.asyncio
async def test_delete_child_shrinks_parent_children(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent_info, _ = await service.start_conversation(_start_request(workspace_dir))
        child_a, _ = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )
        child_b, _ = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )

        assert await service.delete_conversation(child_a.id)

        parent = await service.get_conversation(parent_info.id)
        assert parent is not None
        assert parent.sub_conversation_ids == [child_b.id]


@pytest.mark.asyncio
async def test_search_conversations_include_children(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent_info, _ = await service.start_conversation(_start_request(workspace_dir))
        child_info, _ = await service.start_conversation(
            _start_request(workspace_dir, parent_conversation_id=parent_info.id)
        )

        page = await service.search_conversations()
        by_id = {info.id: info for info in page.items}
        assert by_id[parent_info.id].sub_conversation_ids == [child_info.id]
        assert by_id[child_info.id].parent_conversation_id == parent_info.id


@pytest.mark.asyncio
async def test_top_level_conversation_has_no_relationships(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        info, _ = await service.start_conversation(_start_request(workspace_dir))
        assert info.parent_conversation_id is None
        assert info.sub_conversation_ids == []


def test_router_maps_invalid_parent_to_422(tmp_path):
    app = FastAPI()
    add_domain_error_handler(app)
    app.include_router(conversation_router, prefix="/api")
    service = AsyncMock(spec=ConversationService)
    service.start_conversation.side_effect = InvalidParentConversation(
        f"Parent conversation {uuid4()} not found"
    )
    app.dependency_overrides[get_conversation_service] = lambda: service
    client = TestClient(app)

    payload = _start_request(tmp_path, parent_conversation_id=uuid4()).model_dump(
        mode="json", exclude_defaults=False
    )
    payload["agent"] = ACPAgent(acp_command=["echo", "test"]).model_dump(mode="json")
    response = client.post("/api/conversations", json=payload)

    assert response.status_code == 422
    assert "not found" in response.json()["detail"]


# ---------------------------------------------------------------------------
# Server-side child launches (start_child_conversation)
# ---------------------------------------------------------------------------


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir()
    (repo_dir / "README.md").write_text("# test repo\n")
    run_git_command(["git", "init", "-b", "main"], repo_dir)
    run_git_command(["git", "add", "README.md"], repo_dir)
    run_git_command(
        [
            "git",
            "-c",
            "user.name=OpenHands Test",
            "-c",
            "user.email=openhands@example.com",
            "commit",
            "-m",
            "init",
        ],
        repo_dir,
    )


def _event_service_factory(services: dict[UUID, Any]):
    """Stand in for EventService so no agent loop (and no LLM call) runs."""

    def factory(**kwargs):
        stored = kwargs["stored"]
        agent = cast(AgentBase, kwargs.get("agent"))
        event_service = AsyncMock(spec=EventService)
        event_service.stored = stored
        event_service.get_conversation.return_value = SimpleNamespace(
            agent=agent, max_budget_per_run=kwargs.get("initial_max_budget_per_run")
        )
        event_service.get_state.return_value = ConversationState(
            id=stored.id,
            agent=agent,
            workspace=stored.workspace,
            execution_status=ConversationExecutionStatus.IDLE,
        )
        services[stored.id] = event_service
        return event_service

    return factory


@dataclass
class _ChildLaunch:
    parent_id: UUID
    result: StartChildConversationResponse | None
    parent: ConversationInfo | None
    child: ConversationInfo | None
    services: dict[UUID, Any]
    worktree_root: Path


async def _launch_child(
    tmp_path: Path,
    workspace_dir: Path,
    request: StartChildConversationRequest,
    *,
    launch_stores: LaunchStores | None = None,
    parent_tags: dict[str, str] | None = None,
) -> _ChildLaunch:
    """Start a parent in *workspace_dir*, then launch a child from it.

    *launch_stores* are the profile stores the server resolves
    ``agent_profile_id`` with; without them the server has none.
    """
    services: dict[UUID, Any] = {}
    worktree_root = tmp_path / "conversation-worktrees"
    parent_request = _start_request(workspace_dir).model_copy(
        update={"tags": parent_tags or {"source": "test"}}
    )
    server_stores = None
    if launch_stores is not None:
        server_stores = ServerStores.from_config(Config())
        server_stores.settings.save(PersistedSettings())
    with (
        patch(
            "openhands.agent_server.conversation_service.EventService",
            side_effect=_event_service_factory(services),
        ),
        patch(
            "openhands.agent_server.conversation_service.server_launch_stores",
            return_value=launch_stores,
        ),
    ):
        async with ConversationService(
            conversations_dir=tmp_path / "conversations",
            conversation_worktree_root=worktree_root,
            stores=server_stores,
        ) as service:
            parent_info, _ = await service.start_conversation(parent_request)
            result = await service.start_child_conversation(parent_info.id, request)
            parent = await service.get_conversation(parent_info.id)
            child = (
                await service.get_conversation(result.conversation_id)
                if result
                else None
            )
    return _ChildLaunch(
        parent_id=parent_info.id,
        result=result,
        parent=parent,
        child=child,
        services=services,
        worktree_root=worktree_root,
    )


@pytest.mark.asyncio
async def test_start_child_conversation_links_child_to_parent(tmp_path, workspace_dir):
    request = StartChildConversationRequest(task="Write the docs")

    launch = await _launch_child(tmp_path, workspace_dir, request)

    assert launch.result is not None
    assert launch.result.parent_conversation_id == launch.parent_id
    assert launch.parent is not None
    assert launch.parent.sub_conversation_ids == [launch.result.conversation_id]
    assert launch.child is not None
    assert launch.child.parent_conversation_id == launch.parent_id


@pytest.mark.asyncio
async def test_start_child_conversation_delivers_task_as_first_message(
    tmp_path, workspace_dir
):
    """The task is the parent's message, so it carries the parent as sender:
    it does not read as the user's own (it closes no user question)."""
    request = StartChildConversationRequest(task="Write the docs")

    launch = await _launch_child(tmp_path, workspace_dir, request)

    assert launch.result is not None
    child_service = launch.services[launch.result.conversation_id]
    child_service.send_message.assert_awaited_once_with(
        Message(role="user", content=[TextContent(text="Write the docs")]),
        False,
        sender=f"conversation:{launch.parent_id.hex}",
    )
    # The run is admitted with the slot acquired before the child was persisted.
    child_service.run.assert_awaited_once()
    assert child_service.run.await_args is not None
    assert isinstance(child_service.run.await_args.kwargs["run_slot"], RunSlot)


@pytest.mark.asyncio
async def test_start_child_conversation_inherits_parent_configuration(
    tmp_path, workspace_dir
):
    request = StartChildConversationRequest(task="Write the docs", title="Docs")

    launch = await _launch_child(tmp_path, workspace_dir, request)

    assert launch.result is not None
    child_stored = launch.services[launch.result.conversation_id].stored
    assert child_stored.tags == {"source": "test"}
    assert child_stored.title == "Docs"
    assert launch.result.title == "Docs"


@pytest.mark.asyncio
async def test_start_child_conversation_shares_workspace_outside_git_repo(
    tmp_path, workspace_dir
):
    request = StartChildConversationRequest(task="Write the docs", isolation="worktree")

    launch = await _launch_child(tmp_path, workspace_dir, request)

    assert launch.result is not None
    assert launch.result.isolation == "shared"
    assert launch.result.workspace == str(workspace_dir)


@pytest.mark.asyncio
@pytest.mark.parametrize("subdirectory", ["", "src/pkg"])
async def test_start_child_conversation_uses_worktree_in_git_repo(
    tmp_path, subdirectory
):
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    workspace_dir = repo_dir / subdirectory
    workspace_dir.mkdir(parents=True, exist_ok=True)
    request = StartChildConversationRequest(task="Fix the bug", isolation="worktree")

    launch = await _launch_child(tmp_path, workspace_dir, request)

    assert launch.result is not None
    child_id = launch.result.conversation_id
    expected_worktree = launch.worktree_root / str(child_id) / repo_dir.name
    assert launch.result.isolation == "worktree"
    assert launch.result.workspace == str(expected_worktree / subdirectory)
    assert (expected_worktree / ".git").exists()
    assert (
        run_git_command(
            ["git", "--no-pager", "branch", "--show-current"], expected_worktree
        )
        == f"openhands/{child_id}"
    )


@pytest.mark.asyncio
async def test_start_child_conversation_uses_remote_default_with_unborn_head(tmp_path):
    remote_dir = tmp_path / "remote"
    _init_git_repo(remote_dir)
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    run_git_command(["git", "init", "-b", "main"], repo_dir)
    run_git_command(["git", "remote", "add", "origin", str(remote_dir)], repo_dir)
    run_git_command(
        ["git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"],
        repo_dir,
    )

    launch = await _launch_child(
        tmp_path, repo_dir, StartChildConversationRequest(task="Write the docs")
    )

    assert launch.result is not None
    assert launch.result.isolation == "worktree"
    assert launch.result.workspace is not None
    child_workspace = Path(launch.result.workspace)
    assert child_workspace != repo_dir
    assert (child_workspace / "README.md").read_text() == "# test repo\n"
    assert run_git_command(
        ["git", "rev-parse", "HEAD"], child_workspace
    ) == run_git_command(["git", "rev-parse", "HEAD"], remote_dir)
    assert (
        run_git_command(
            ["git", "rev-parse", "--abbrev-ref", "@{upstream}"], child_workspace
        )
        == "origin/main"
    )
    with pytest.raises(GitCommandError):
        run_git_command(["git", "rev-parse", "--verify", "HEAD"], repo_dir)


@pytest.mark.asyncio
async def test_start_child_conversation_shared_isolation_keeps_parent_directory(
    tmp_path,
):
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    request = StartChildConversationRequest(task="Fix the bug", isolation="shared")

    launch = await _launch_child(tmp_path, repo_dir, request)

    assert launch.result is not None
    assert launch.result.isolation == "shared"
    assert launch.result.workspace == str(repo_dir)
    assert not (launch.worktree_root / str(launch.result.conversation_id)).exists()


@pytest.mark.asyncio
async def test_start_child_conversation_refused_when_run_limit_reached(tmp_path):
    """A full server refuses the launch before anything is persisted."""
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    services: dict[UUID, Any] = {}
    worktree_root = tmp_path / "conversation-worktrees"
    request = StartChildConversationRequest(task="Fix the bug", isolation="worktree")

    with patch(
        "openhands.agent_server.conversation_service.EventService",
        side_effect=_event_service_factory(services),
    ):
        async with ConversationService(
            conversations_dir=tmp_path / "conversations",
            conversation_worktree_root=worktree_root,
            max_concurrent_runs=1,
        ) as service:
            parent_info, _ = await service.start_conversation(_start_request(repo_dir))
            with await RunSlot.acquire(service._run_semaphore):
                with pytest.raises(ConversationRunLimitExceeded):
                    await service.start_child_conversation(parent_info.id, request)
            parent = await service.get_conversation(parent_info.id)

    assert parent is not None
    assert parent.sub_conversation_ids == []
    assert set(services) == {parent_info.id}
    assert not worktree_root.exists()


@pytest.mark.asyncio
async def test_start_child_conversation_unknown_parent_returns_none(tmp_path):
    request = StartChildConversationRequest(task="anything")

    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        result = await service.start_child_conversation(uuid4(), request)

    assert result is None


def _child_client(service: ConversationService) -> TestClient:
    app = FastAPI()
    add_domain_error_handler(app)
    app.include_router(conversation_router, prefix="/api")
    app.dependency_overrides[get_conversation_service] = lambda: service
    return TestClient(app)


def test_router_creates_child_conversation():
    parent_id, child_id = uuid4(), uuid4()
    service = AsyncMock(spec=ConversationService)
    service.start_child_conversation.return_value = StartChildConversationResponse(
        conversation_id=child_id,
        parent_conversation_id=parent_id,
        status="idle",
        title="Docs",
        workspace="/workspace",
        isolation="shared",
    )

    response = _child_client(service).post(
        f"/api/conversations/{parent_id}/children",
        json={"task": "Write the docs", "title": "Docs", "isolation": "shared"},
    )

    assert response.status_code == 201
    assert response.json()["conversation_id"] == str(child_id)
    assert response.json()["parent_conversation_id"] == str(parent_id)
    service.start_child_conversation.assert_awaited_once_with(
        parent_id,
        StartChildConversationRequest(
            task="Write the docs", title="Docs", isolation="shared"
        ),
    )


def test_router_maps_missing_child_parent_to_404():
    service = AsyncMock(spec=ConversationService)
    service.start_child_conversation.return_value = None

    response = _child_client(service).post(
        f"/api/conversations/{uuid4()}/children", json={"task": "anything"}
    )

    assert response.status_code == 404
    assert "Parent conversation not found" in response.json()["detail"]


def test_router_rejects_child_with_empty_task():
    service = AsyncMock(spec=ConversationService)

    response = _child_client(service).post(
        f"/api/conversations/{uuid4()}/children", json={"task": ""}
    )

    assert response.status_code == 422
    service.start_child_conversation.assert_not_awaited()


# ---------------------------------------------------------------------------
# A first message sent by another conversation (initial_message sender)
# ---------------------------------------------------------------------------


def _first_message_from(
    workspace_dir: Path, sender_id: UUID, conversation_id: UUID | None = None
) -> StartConversationRequest:
    request = _start_request(workspace_dir, conversation_id=conversation_id)
    return request.model_copy(
        update={
            "initial_message": SendMessageRequest(
                content=[TextContent(text="Write the changelog.")],
                sender_conversation_id=sender_id,
            )
        }
    )


@pytest.mark.asyncio
async def test_first_message_records_the_sending_conversation(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        sender_info, _ = await service.start_conversation(_start_request(workspace_dir))
        with patch.object(EventService, "run", AsyncMock(return_value=None)):
            info, _ = await service.start_conversation(
                _first_message_from(workspace_dir, sender_info.id)
            )

        event_service = await service.get_event_service(info.id)
        assert event_service is not None
        page = await event_service.search_events(kind="MessageEvent")
        (first,) = page.items
        assert isinstance(first, MessageEvent)
        assert first.sender == f"conversation:{sender_info.id.hex}"
        header, text = first.llm_message.content
        assert isinstance(header, TextContent) and isinstance(text, TextContent)
        assert header.text.startswith(
            f"[Sent by [untitled conversation](conversation:{sender_info.id.hex}), "
            "another "
            "conversation, not by the user."
        )
        assert text.text == "Write the changelog."


@pytest.mark.asyncio
async def test_first_message_from_an_unknown_conversation_is_refused(
    tmp_path, workspace_dir
):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        with pytest.raises(SenderError, match="Sender conversation not found"):
            await service.start_conversation(
                _first_message_from(workspace_dir, uuid4())
            )
        assert (await service.search_conversations()).items == []


def test_router_maps_an_unknown_sender_to_422(tmp_path):
    app = FastAPI()
    add_domain_error_handler(app)
    app.include_router(conversation_router, prefix="/api")
    service = AsyncMock(spec=ConversationService)
    service.start_conversation.side_effect = SenderError(
        "Sender conversation not found"
    )
    app.dependency_overrides[get_conversation_service] = lambda: service
    client = TestClient(app)

    payload = _first_message_from(tmp_path, uuid4()).model_dump(mode="json")
    payload["agent"] = ACPAgent(acp_command=["echo", "test"]).model_dump(mode="json")
    response = client.post("/api/conversations", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"] == "Sender conversation not found"


# ---------------------------------------------------------------------------
# Delegated children: another agent profile, a worktree from the parent's
# HEAD, and a report back to the parent when the child's run ends
# ---------------------------------------------------------------------------


def _codex_profile() -> ACPAgentProfile:
    return ACPAgentProfile(name="reviewer", revision=3, acp_server="codex")


@pytest.mark.asyncio
async def test_start_child_conversation_launches_requested_agent_profile(
    tmp_path, workspace_dir
):
    profile = _codex_profile()
    request = StartChildConversationRequest(
        task="Review the change", isolation="shared", agent_profile_id=profile.id
    )

    launch = await _launch_child(
        tmp_path, workspace_dir, request, launch_stores=fakes.stores(profile)
    )

    assert launch.result is not None
    child_service = launch.services[launch.result.conversation_id]
    child_agent = child_service.get_conversation().agent
    assert isinstance(child_agent, ACPAgent)
    assert child_agent.acp_server == "codex"
    child_stored = child_service.stored
    assert child_stored.launched_agent_profile is not None
    assert child_stored.launched_agent_profile.agent_profile_id == profile.id
    assert child_stored.launched_agent_profile.revision == 3
    # Everything but the agent (and its CLI label) still comes from the parent.
    assert child_stored.tags == {"source": "test", "acpserver": "codex"}
    assert launch.result.workspace == str(workspace_dir)
    assert launch.child is not None
    assert launch.child.parent_conversation_id == launch.parent_id


@pytest.mark.parametrize(
    ("profile", "expected"),
    [
        (_codex_profile(), "codex"),
        # OpenCode runs as a custom ACP server; its command names the CLI.
        (
            ACPAgentProfile(
                name="oc",
                acp_server="custom",
                acp_command="/Users/me/.opencode/bin/opencode",
                acp_args=["acp"],
            ),
            "opencode",
        ),
    ],
)
@pytest.mark.asyncio
async def test_child_of_another_agent_is_tagged_with_its_own_cli(
    tmp_path, workspace_dir, profile, expected
):
    # Canvas labels a conversation by its ``acpserver`` tag; the child must not
    # inherit the parent's.
    request = StartChildConversationRequest(
        task="Review the change", isolation="shared", agent_profile_id=profile.id
    )

    launch = await _launch_child(
        tmp_path,
        workspace_dir,
        request,
        launch_stores=fakes.stores(profile),
        parent_tags={"source": "test", "acpserver": "claude-code"},
    )

    assert launch.result is not None
    child_stored = launch.services[launch.result.conversation_id].stored
    assert child_stored.tags == {"source": "test", "acpserver": expected}


@pytest.mark.asyncio
async def test_start_child_conversation_without_profile_keeps_parent_agent(
    tmp_path, workspace_dir
):
    request = StartChildConversationRequest(task="Write the docs")

    launch = await _launch_child(tmp_path, workspace_dir, request)

    assert launch.result is not None
    parent_agent = launch.services[launch.parent_id].get_conversation().agent
    child_service = launch.services[launch.result.conversation_id]
    assert type(child_service.get_conversation().agent) is type(parent_agent)
    assert child_service.stored.launched_agent_profile is None


@pytest.mark.asyncio
async def test_start_child_conversation_unknown_agent_profile_persists_nothing(
    tmp_path, workspace_dir
):
    services: dict[UUID, Any] = {}
    worktree_root = tmp_path / "conversation-worktrees"
    stores = ServerStores.from_config(Config())
    stores.settings.save(PersistedSettings())
    request = StartChildConversationRequest(task="Review", agent_profile_id=uuid4())

    with (
        patch(
            "openhands.agent_server.conversation_service.EventService",
            side_effect=_event_service_factory(services),
        ),
        patch(
            "openhands.agent_server.conversation_service.server_launch_stores",
            return_value=fakes.stores(_codex_profile()),
        ),
    ):
        async with ConversationService(
            conversations_dir=tmp_path / "conversations",
            conversation_worktree_root=worktree_root,
            stores=stores,
        ) as service:
            parent_info, _ = await service.start_conversation(
                _start_request(workspace_dir)
            )
            with pytest.raises(ProfileNotFound):
                await service.start_child_conversation(parent_info.id, request)
            parent = await service.get_conversation(parent_info.id)

    assert parent is not None
    assert parent.sub_conversation_ids == []
    assert set(services) == {parent_info.id}
    assert not worktree_root.exists()


def test_router_maps_unknown_child_agent_profile_to_404():
    service = AsyncMock(spec=ConversationService)
    service.start_child_conversation.side_effect = ProfileNotFound(
        "Agent profile 'x' not found"
    )

    response = _child_client(service).post(
        f"/api/conversations/{uuid4()}/children",
        json={"task": "Review", "agent_profile_id": str(uuid4())},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Agent profile 'x' not found"


def test_router_passes_delegation_options_to_the_service():
    parent_id, child_id, profile_id = uuid4(), uuid4(), uuid4()
    service = AsyncMock(spec=ConversationService)
    service.start_child_conversation.return_value = StartChildConversationResponse(
        conversation_id=child_id, parent_conversation_id=parent_id, status="idle"
    )

    response = _child_client(service).post(
        f"/api/conversations/{parent_id}/children",
        json={
            "task": "Review",
            "agent_profile_id": str(profile_id),
            "worktree_options": {"base": "head"},
            "notify_parent": True,
        },
    )

    assert response.status_code == 201
    service.start_child_conversation.assert_awaited_once_with(
        parent_id,
        StartChildConversationRequest(
            task="Review",
            agent_profile_id=profile_id,
            worktree_options=ConversationWorktreeOptions(base="head"),
            notify_parent=True,
        ),
    )


def _commit_on_task_branch(repo_dir: Path) -> str:
    """Check out a ``task`` branch one commit ahead of ``main``; return it."""
    run_git_command(["git", "checkout", "-b", "task"], repo_dir)
    (repo_dir / "feature.py").write_text("print('done')\n")
    run_git_command(["git", "add", "feature.py"], repo_dir)
    run_git_command(
        [
            "git",
            "-c",
            "user.name=OpenHands Test",
            "-c",
            "user.email=openhands@example.com",
            "commit",
            "-m",
            "feature",
        ],
        repo_dir,
    )
    return run_git_command(["git", "rev-parse", "HEAD"], repo_dir)


@pytest.mark.asyncio
@pytest.mark.parametrize("base", ["head", None])
async def test_start_child_conversation_worktree_base(tmp_path, base):
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    main_head = run_git_command(["git", "rev-parse", "main"], repo_dir)
    task_head = _commit_on_task_branch(repo_dir)
    request = StartChildConversationRequest(
        task="Review the task branch",
        worktree_options=(
            ConversationWorktreeOptions(base=base) if base is not None else None
        ),
    )

    launch = await _launch_child(tmp_path, repo_dir, request)

    assert launch.result is not None
    assert launch.result.isolation == "worktree"
    assert launch.result.workspace is not None
    child_head = run_git_command(
        ["git", "rev-parse", "HEAD"], Path(launch.result.workspace)
    )
    assert child_head == (task_head if base == "head" else main_head)


@pytest.mark.asyncio
@pytest.mark.parametrize("notify_parent", [True, False])
async def test_start_child_conversation_records_notify_parent(
    tmp_path, workspace_dir, notify_parent
):
    request = StartChildConversationRequest(task="Write the docs")
    if notify_parent:
        request = request.model_copy(update={"notify_parent": True})

    launch = await _launch_child(tmp_path, workspace_dir, request)

    assert launch.result is not None
    child_stored = launch.services[launch.result.conversation_id].stored
    assert child_stored.notify_parent is notify_parent


class _EchoAgent(FixtureAgent):
    """Answers each turn with the latest user message, then finishes."""

    async def astep(self, conversation, on_event, on_token=None):
        last_user_message = [
            event
            for event in conversation.state.events
            if isinstance(event, MessageEvent) and event.source == "user"
        ][-1]
        text = "".join(
            part.text
            for part in last_user_message.llm_message.content
            if isinstance(part, TextContent)
        )
        on_event(
            MessageEvent(
                source="agent",
                llm_message=Message(
                    role="assistant", content=[TextContent(text=f"echo: {text}")]
                ),
            )
        )
        conversation.state.transition(ConversationExecutionStatus.FINISHED, "echoed")


def _messages_from(service: EventService, sender_id: UUID) -> list[str]:
    return [
        "".join(
            part.text
            for part in event.llm_message.content
            if isinstance(part, TextContent)
        )
        for event in service.get_conversation().state.events
        if isinstance(event, MessageEvent)
        and event.sender == f"conversation:{sender_id.hex}"
    ]


_LONG_COMMAND = "Run the long command"
_long_command_may_end = threading.Event()


class _LongCommandAgent(_EchoAgent):
    """Echoes like _EchoAgent, but holds the long command's turn until released."""

    async def astep(self, conversation, on_event, on_token=None):
        user_messages = [
            event
            for event in conversation.state.events
            if isinstance(event, MessageEvent) and event.source == "user"
        ]
        if _LONG_COMMAND in str(user_messages[-1].llm_message.content):
            await asyncio.to_thread(_long_command_may_end.wait, 10)
        await super().astep(conversation, on_event, on_token)


async def _start_echo_parent(
    service: ConversationService,
    workspace_dir: Path,
    agent_cls: type[_EchoAgent] = _EchoAgent,
):
    info, _ = await service.start_conversation(
        StartConversationRequest(
            agent=agent_cls(llm=LLM(model="gpt-4o", usage_id="echo")),
            workspace=LocalWorkspace(working_dir=str(workspace_dir)),
            autotitle=False,
        )
    )
    parent = await service.get_event_service(info.id)
    assert parent is not None
    return parent


async def _settle(*services: EventService) -> None:
    for event_service in services:
        await event_service.wait_for_run_completion(10)


@pytest.mark.asyncio
async def test_child_reports_each_finished_run_to_its_parent(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent = await _start_echo_parent(service, workspace_dir)
        result = await service.start_child_conversation(
            parent.stored.id,
            StartChildConversationRequest(
                task="Write the docs",
                title="Docs",
                isolation="shared",
                notify_parent=True,
            ),
        )
        assert result is not None
        child_id = result.conversation_id
        child = await service.get_event_service(child_id)
        assert child is not None
        await _settle(child, parent)

        assert _messages_from(parent, child_id) == [
            f'[subtask] {{"conversation_id": "{child_id}", "title": "Docs", '
            '"agent": null, "status": "finished"}\n\necho: Write the docs'
        ]
        # The report starts the parent's agent.
        assert (await parent.get_agent_final_response()).startswith("echo: [subtask] ")

        # A later run of the child (e.g. review fixes) reports again.
        await child.send_message(
            Message(role="user", content=[TextContent(text="Fix the review")]),
            True,
        )
        await _settle(child, parent)

        reports = _messages_from(parent, child_id)
        assert len(reports) == 2
        assert reports[1].endswith("\n\necho: Fix the review")


class _SilentAgent(FixtureAgent):
    """Finishes every turn without saying anything."""

    async def astep(self, conversation, on_event, on_token=None):
        conversation.state.transition(ConversationExecutionStatus.FINISHED, "quiet")


class _EmptyFinishAgent(FixtureAgent):
    """Ends every turn with an empty finish, as an ACP turn that showed nothing."""

    async def astep(self, conversation, on_event, on_token=None):
        on_event(
            ActionEvent(
                source="agent",
                thought=[],
                action=FinishAction(message=""),
                tool_name="finish",
                tool_call_id="finish",
                tool_call=MessageToolCall(
                    id="finish", name="finish", arguments="{}", origin="completion"
                ),
                llm_response_id="finish",
            )
        )
        conversation.state.transition(ConversationExecutionStatus.FINISHED, "quiet")


@pytest.mark.asyncio
@pytest.mark.parametrize("quiet_agent", [_SilentAgent, _EmptyFinishAgent])
async def test_run_without_new_input_or_answer_is_not_reported(
    tmp_path, workspace_dir, quiet_agent
):
    # An ACP server's chatter between turns starts a run that shows nothing;
    # it must not wake the lead with an empty report.
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent = await _start_echo_parent(service, workspace_dir)
        result = await service.start_child_conversation(
            parent.stored.id,
            StartChildConversationRequest(
                task="Review the PR", isolation="shared", notify_parent=True
            ),
        )
        assert result is not None
        child = await service.get_event_service(result.conversation_id)
        assert child is not None
        await _settle(child, parent)
        assert len(_messages_from(parent, result.conversation_id)) == 1

        child.get_conversation().agent = quiet_agent(
            llm=LLM(model="gpt-4o", usage_id="quiet")
        )
        for _ in range(2):
            await child.run()
            await _settle(child, parent)

        assert len(_messages_from(parent, result.conversation_id)) == 1


@pytest.mark.asyncio
async def test_report_that_failed_to_arrive_is_sent_by_the_next_run(
    tmp_path, workspace_dir
):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent = await _start_echo_parent(service, workspace_dir)
        result = await service.start_child_conversation(
            parent.stored.id,
            StartChildConversationRequest(
                task="Review the PR", isolation="shared", notify_parent=True
            ),
        )
        assert result is not None
        child = await service.get_event_service(result.conversation_id)
        assert child is not None
        await _settle(child, parent)

        with patch.object(
            parent, "send_message", AsyncMock(side_effect=RuntimeError("down"))
        ):
            await child.send_message(
                Message(role="user", content=[TextContent(text="Check abc123")]),
                True,
            )
            await _settle(child, parent)
        assert len(_messages_from(parent, result.conversation_id)) == 1

        await child.run()
        await _settle(child, parent)

        reports = _messages_from(parent, result.conversation_id)
        assert len(reports) == 2
        assert reports[1].endswith("\n\necho: Check abc123")


@pytest.mark.asyncio
async def test_run_for_a_new_message_is_reported_even_without_an_answer(
    tmp_path, workspace_dir
):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent = await _start_echo_parent(service, workspace_dir)
        result = await service.start_child_conversation(
            parent.stored.id,
            StartChildConversationRequest(
                task="Review the PR", isolation="shared", notify_parent=True
            ),
        )
        assert result is not None
        child = await service.get_event_service(result.conversation_id)
        assert child is not None
        await _settle(child, parent)

        child.get_conversation().agent = _SilentAgent(
            llm=LLM(model="gpt-4o", usage_id="silent")
        )
        await child.send_message(
            Message(role="user", content=[TextContent(text="Check abc123")]), True
        )
        await _settle(child, parent)

        # The lead learns the run it asked for has ended.
        assert len(_messages_from(parent, result.conversation_id)) == 2


@pytest.mark.asyncio
async def test_report_waits_for_the_parents_run_to_end(tmp_path, workspace_dir):
    # A report sent into a running ACP turn would cancel the lead's tool call,
    # which its CLI then shows as the user declining it.
    _long_command_may_end.clear()
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent = await _start_echo_parent(service, workspace_dir, _LongCommandAgent)
        await parent.send_message(
            Message(role="user", content=[TextContent(text=_LONG_COMMAND)]), True
        )
        result = await service.start_child_conversation(
            parent.stored.id,
            StartChildConversationRequest(
                task="Write the docs", isolation="shared", notify_parent=True
            ),
        )
        assert result is not None
        child = await service.get_event_service(result.conversation_id)
        assert child is not None
        await _settle(child)
        await asyncio.sleep(0.2)

        assert _messages_from(parent, result.conversation_id) == []

        _long_command_may_end.set()
        async with asyncio.timeout(10):
            while not (await parent.get_agent_final_response()).startswith(
                "echo: [subtask] "
            ):
                await asyncio.sleep(0.05)

        assert await parent.get_agent_final_response() == (
            _messages_from(parent, result.conversation_id)[0].join(["echo: ", ""])
        )


@pytest.mark.asyncio
async def test_waiting_report_skips_a_deleted_parent(tmp_path, workspace_dir, caplog):
    _long_command_may_end.clear()
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent = await _start_echo_parent(service, workspace_dir, _LongCommandAgent)
        await parent.send_message(
            Message(role="user", content=[TextContent(text=_LONG_COMMAND)]), True
        )
        result = await service.start_child_conversation(
            parent.stored.id,
            StartChildConversationRequest(
                task="Write the docs", isolation="shared", notify_parent=True
            ),
        )
        assert result is not None
        child = await service.get_event_service(result.conversation_id)
        assert child is not None
        await _settle(child)
        report_tasks = tuple(service._report_tasks)
        assert report_tasks

        deletion = asyncio.create_task(service.delete_conversation(parent.stored.id))
        await asyncio.sleep(0.2)
        _long_command_may_end.set()
        assert await deletion
        await asyncio.gather(*report_tasks)

        assert not (tmp_path / "conversations" / parent.stored.id.hex).exists()
        assert "Could not report" not in caplog.text


@pytest.mark.asyncio
async def test_child_without_notify_parent_reports_nothing(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent = await _start_echo_parent(service, workspace_dir)
        result = await service.start_child_conversation(
            parent.stored.id,
            StartChildConversationRequest(task="Write the docs", isolation="shared"),
        )
        assert result is not None
        child = await service.get_event_service(result.conversation_id)
        assert child is not None
        await _settle(child, parent)

        assert _messages_from(parent, result.conversation_id) == []
        assert (
            await child.get_state()
        ).execution_status == ConversationExecutionStatus.FINISHED


@pytest.mark.asyncio
async def test_child_of_a_deleted_parent_still_finishes(tmp_path, workspace_dir):
    async with ConversationService(
        conversations_dir=tmp_path / "conversations"
    ) as service:
        parent = await _start_echo_parent(service, workspace_dir)
        parent_id = parent.stored.id
        result = await service.start_child_conversation(
            parent_id,
            StartChildConversationRequest(
                task="Write the docs", isolation="shared", notify_parent=True
            ),
        )
        assert result is not None
        child = await service.get_event_service(result.conversation_id)
        assert child is not None
        await _settle(child, parent)
        assert await service.delete_conversation(parent_id)

        await child.send_message(
            Message(role="user", content=[TextContent(text="One more thing")]),
            True,
        )
        await _settle(child)

        assert (
            await child.get_state()
        ).execution_status == ConversationExecutionStatus.FINISHED
        assert await child.get_agent_final_response() == "echo: One more thing"
        assert await service.get_conversation(parent_id) is None


@pytest.mark.parametrize(
    ("agent", "agent_state", "expected"),
    [
        (ACPAgent(acp_command=["echo"], acp_server="codex"), {}, "codex"),
        (
            ACPAgent(acp_command=["/x/bin/opencode", "acp"], acp_server="custom"),
            {},
            "opencode",
        ),
        # OpenCode runs as a custom ACP server; its runtime names the CLI.
        (
            ACPAgent(acp_command=["echo"], acp_server="custom"),
            {"acp_agent_name": "OpenCode"},
            "opencode",
        ),
        (_EchoAgent(llm=LLM(model="gpt-4o", usage_id="echo")), {}, None),
    ],
)
def test_subtask_report_names_the_childs_cli(agent, agent_state, expected):
    assert subtask_agent_name(agent, agent_state) == expected
