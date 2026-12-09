"""Tests for the GET /conversations/{id}/agent_handoff endpoint."""

import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openhands.agent_server import agent_handoff
from openhands.agent_server.api import add_domain_error_handler
from openhands.agent_server.conversation_router import conversation_router
from openhands.agent_server.conversation_service import ConversationService
from openhands.agent_server.dependencies import get_conversation_service
from openhands.agent_server.event_service import EventService


SESSION_ID = "ses_secret_session_id"


@pytest.fixture
def client():
    app = FastAPI()
    add_domain_error_handler(app)
    app.include_router(conversation_router, prefix="/api")
    return TestClient(app)


def _state(acp_server, agent_state):
    return SimpleNamespace(
        agent=SimpleNamespace(acp_server=acp_server), agent_state=agent_state
    )


@pytest.fixture
def conversation(client):
    event_service = AsyncMock(spec=EventService)
    service = AsyncMock(spec=ConversationService)
    service.get_event_service.return_value = event_service
    client.app.dependency_overrides[get_conversation_service] = lambda: service
    yield event_service
    client.app.dependency_overrides.clear()


def _get(client):
    return client.get(f"/api/conversations/{uuid4()}/agent_handoff")


def _fake_cli(markdown: str):
    def run(cmd, **kwargs):
        Path(cmd[cmd.index("--write-md") + 1]).write_text(markdown)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return run


@pytest.mark.parametrize("acp_server", ["claude-code", "codex", "opencode"])
def test_returns_cli_continues_summary(client, conversation, acp_server, tmp_path):
    conversation.get_state.return_value = _state(
        acp_server,
        {"acp_session_id": SESSION_ID, "acp_session_cwd": str(tmp_path)},
    )

    with patch.object(
        agent_handoff.subprocess, "run", side_effect=_fake_cli("# Handoff\nok")
    ) as run:
        response = _get(client)

    assert response.status_code == 200
    assert response.json() == {"markdown": "# Handoff\nok"}
    cmd = run.call_args.args[0]
    assert cmd[:3] == ["npx", "-y", agent_handoff.CLI_CONTINUES_PACKAGE]
    assert cmd[3:7] == ["inspect", SESSION_ID, "--preset", "standard"]
    assert run.call_args.kwargs["cwd"] == str(tmp_path)
    written = Path(cmd[cmd.index("--write-md") + 1])
    assert not written.exists()


@pytest.mark.parametrize(
    "agent_name",
    [
        "OpenCode",
        "@agentclientprotocol/codex-acp",
        "@agentclientprotocol/claude-agent-acp",
    ],
)
def test_custom_acp_uses_reported_agent_name(
    client, conversation, tmp_path, agent_name
):
    conversation.get_state.return_value = _state(
        "custom",
        {
            "acp_agent_name": agent_name,
            "acp_session_id": SESSION_ID,
            "acp_session_cwd": str(tmp_path),
        },
    )

    with patch.object(
        agent_handoff.subprocess, "run", side_effect=_fake_cli("# OpenCode handoff")
    ):
        response = _get(client)

    assert response.status_code == 200
    assert response.json() == {"markdown": "# OpenCode handoff"}


def test_unsupported_agent_is_not_supported(client, conversation):
    conversation.get_state.return_value = _state(
        "gemini-cli", {"acp_session_id": SESSION_ID}
    )

    with patch.object(agent_handoff.subprocess, "run") as run:
        response = _get(client)

    assert response.status_code == 501
    run.assert_not_called()


def test_conversation_without_acp_session_is_not_found(client, conversation):
    conversation.get_state.return_value = _state("codex", {})

    response = _get(client)

    assert response.status_code == 404


def test_cli_failure_is_upstream_failed_without_session_id(client, conversation):
    conversation.get_state.return_value = _state(
        "codex", {"acp_session_id": SESSION_ID}
    )
    failed = subprocess.CompletedProcess([], 1, "", f"Session {SESSION_ID} not found")

    with patch.object(agent_handoff.subprocess, "run", return_value=failed):
        response = _get(client)

    assert response.status_code == 502
    assert SESSION_ID not in response.text


def test_successful_summary_redacts_session_id(client, conversation):
    conversation.get_state.return_value = _state(
        "opencode", {"acp_session_id": SESSION_ID}
    )

    with patch.object(
        agent_handoff.subprocess,
        "run",
        side_effect=_fake_cli(f"# Session Origin\nSession ID: {SESSION_ID}\n"),
    ):
        response = _get(client)

    assert response.status_code == 200
    assert SESSION_ID not in response.text
    assert response.json() == {"markdown": "# Session Origin\nSession ID: [redacted]\n"}


def test_cli_timeout_is_upstream_timeout(client, conversation):
    conversation.get_state.return_value = _state(
        "claude-code", {"acp_session_id": SESSION_ID}
    )

    with patch.object(
        agent_handoff.subprocess,
        "run",
        side_effect=subprocess.TimeoutExpired(["npx"], 1),
    ):
        response = _get(client)

    assert response.status_code == 504
    assert SESSION_ID not in response.text
