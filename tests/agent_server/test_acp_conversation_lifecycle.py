import json
import shlex
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openhands.agent_server.api import create_app
from openhands.agent_server.config import Config


FAKE_ACP = (
    Path(__file__).resolve().parents[2]
    / ".agents/skills/verify-sdk/programs/S21/fake_acp.py"
)


def _send_turn(client, conversation_id, turn):
    url = f"/api/conversations/{conversation_id}/events"
    response = client.post(
        url,
        json={
            "run": True,
            "content": [{"type": "text", "text": f"turn {turn}"}],
        },
    )
    assert response.status_code == 200, response.text
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        events = client.get(f"{url}/search").json()["items"]
        replies = [
            e
            for e in events
            if e.get("source") == "agent" and "listed 2 files" in json.dumps(e)
        ]
        if len(replies) >= turn:
            break
        time.sleep(0.05)
    else:
        raise AssertionError(f"No ACP response to turn {turn}")


@pytest.mark.parametrize(
    "tags", [{}, {"automationid": "scheduled-job"}], ids=["chat", "automation"]
)
def test_acp_profile_survives_server_restart_and_fork(tmp_path, monkeypatch, tags):
    monkeypatch.setenv("FAKE_ACP_SESSIONS", str(tmp_path / "acp-sessions"))
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(tmp_path / "settings"))
    config = Config(
        conversations_path=tmp_path / "conversations",
        workspace_path=tmp_path,
        static_files_path=None,
        session_api_keys=[],
    )
    with TestClient(create_app(config)) as client:
        response = client.post(
            "/api/agent-profiles/test",
            json={
                "acp_server": "custom",
                "acp_command": shlex.join([sys.executable, str(FAKE_ACP)]),
            },
        )
        assert response.status_code == 201, response.text
        profile_id = client.get("/api/agent-profiles").json()["active_agent_profile_id"]
        result = client.post(
            "/api/conversations",
            json={
                "agent_profile_id": profile_id,
                "tags": tags,
                "workspace": {"working_dir": str(tmp_path)},
            },
        )
        assert result.status_code == 201, result.text
        source = result.json()["id"]
        assert result.json()["tags"] == tags

        for turn in (1, 2):
            _send_turn(client, source, turn)

    with TestClient(create_app(config)) as client:
        result = client.get(f"/api/conversations/{source}")
        assert result.status_code == 200, result.text
        assert result.json()["agent"]["kind"] == "ACPAgent"
        _send_turn(client, source, 3)
        fork = client.post(f"/api/conversations/{source}/fork", json={})
        assert fork.status_code == 201, fork.text
        assert fork.json()["id"] != source
        assert fork.json()["agent"]["kind"] == "ACPAgent"


def test_planner_uses_acp_plan_mode_without_changing_saved_profile(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(tmp_path / "settings"))
    config = Config(
        conversations_path=tmp_path / "chats",
        workspace_path=tmp_path,
        static_files_path=None,
        session_api_keys=[],
    )
    journal = tmp_path / "requests.jsonl"
    monkeypatch.setenv("FAKE_ACP_JOURNAL", str(journal))
    with TestClient(create_app(config)) as client:
        profile = client.post(
            "/api/agent-profiles/planner",
            json={
                "acp_server": "custom",
                "acp_command": shlex.join([sys.executable, str(FAKE_ACP)]),
            },
        )
        assert profile.status_code == 201
        profile_id = client.get("/api/agent-profiles").json()["active_agent_profile_id"]
        response = client.post(
            "/api/conversations",
            json={
                "agent_profile_id": profile_id,
                "agent_launch_additions": {"acp_session_mode": "plan"},
                "workspace": {"working_dir": str(tmp_path)},
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["agent"]["acp_session_mode"] == "plan"
        _send_turn(client, response.json()["id"], 1)
        requests = [json.loads(line) for line in journal.read_text().splitlines()]
        assert any(
            entry["kind"] == "set_mode" and entry["mode"] == "plan"
            for entry in requests
        )
        assert (
            client.get("/api/agent-profiles/planner")
            .json()["profile"]
            .get("acp_session_mode")
            != "plan"
        )


def test_project_routes_are_absent(tmp_path):
    app = create_app(Config(conversations_path=tmp_path, static_files_path=None))
    with TestClient(app) as client:
        response = client.get("/api/projects")
        assert response.status_code == 404
        assert response.json().get("detail") == "Not Found"


def test_legacy_chat_is_readable_and_cannot_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(tmp_path / "settings"))
    config = Config(
        conversations_path=tmp_path / "chats",
        workspace_path=tmp_path,
        static_files_path=None,
        session_api_keys=[],
    )
    with TestClient(create_app(config)) as client:
        assert (
            client.post(
                "/api/agent-profiles/codex", json={"acp_server": "codex"}
            ).status_code
            == 201
        )
        profile_id = client.get("/api/agent-profiles").json()["active_agent_profile_id"]
        chat = client.post(
            "/api/conversations",
            json={
                "agent_profile_id": profile_id,
                "workspace": {"working_dir": str(tmp_path)},
            },
        ).json()["id"]
        saved = client.post(
            f"/api/conversations/{chat}/events",
            json={
                "run": False,
                "content": [{"type": "text", "text": "archived message"}],
            },
        )
        assert saved.status_code == 200, saved.text
        placeholder = client.post(
            f"/api/conversations/{chat}/events",
            json={
                "run": False,
                "content": [{"type": "text", "text": "old project action"}],
            },
        )
        assert placeholder.status_code == 200

    path = next(config.conversations_path.glob("*/base_state.json"))
    state = json.loads(path.read_bytes())
    legacy_state = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "conversations"
        / "v1_11_5_cli_default"
        / "base_state.json"
    )
    state["agent"] = json.loads(legacy_state.read_bytes())["agent"]
    action_path = next(
        p
        for p in (path.parent / "events").glob("*.json")
        if "old project action" in p.read_text()
    )
    action_id = json.loads(action_path.read_bytes())["id"]
    action = {
        "id": action_id,
        "kind": "ActionEvent",
        "source": "agent",
        "thought": [],
        "tool_name": "read_artifact",
        "tool_call_id": "call1",
        "tool_call": {
            "id": "call1",
            "origin": "completion",
            "name": "read_artifact",
            "arguments": '{"name":"notes"}',
        },
        "llm_response_id": "response1",
        "action": {"kind": "ReadArtifactAction", "name": "notes"},
    }
    action_path.write_text(json.dumps(action))
    original = json.dumps(state).encode()
    path.write_bytes(original)
    with TestClient(create_app(config)) as client:
        url = f"/api/conversations/{chat}"
        detail = client.get(url)
        assert detail.status_code == 200, detail.text
        assert detail.json()["agent"]["kind"] == "Agent"
        assert detail.json()["runtime_info"]["can_resume"] is False
        listing = client.get("/api/conversations/search").json()["items"]
        assert (
            next(row for row in listing if row["id"] == chat)["runtime_info"][
                "can_resume"
            ]
            is False
        )
        events = client.get(url + "/events/search")
        assert events.status_code == 200
        assert "archived message" in json.dumps(events.json()["items"])
        historical_action = next(
            e for e in events.json()["items"] if e["id"] == action_id
        )
        assert historical_action["kind"] == "ActionEvent"
        assert historical_action["action"]["name"] == "notes"
        assert (
            client.post(
                url + "/events",
                json={"role": "user", "content": [{"type": "text", "text": "hello"}]},
            ).status_code
            == 409
        )
    assert path.read_bytes() == original


def test_server_rejects_registered_non_acp_agent(tmp_path):
    from openhands.sdk import LLM
    from tests.fixtures.agents import FixtureAgent

    agent = FixtureAgent(llm=LLM(model="test"))
    app = create_app(Config(conversations_path=tmp_path, static_files_path=None))
    with TestClient(app) as client:
        result = client.post(
            "/api/conversations",
            json={
                "agent": agent.model_dump(mode="json"),
                "workspace": {"working_dir": str(tmp_path)},
            },
        )
        assert result.status_code == 422, result.text
        assert "ACPAgent" in result.text
