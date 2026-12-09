from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from openhands.agent_server.api import create_app
from openhands.agent_server.config import Config
from openhands.sdk.profiles import ACPAgentProfile, AgentProfileStore


@pytest.fixture
def temp_settings_dir(tmp_path, monkeypatch):
    settings_dir = tmp_path / "settings"
    settings_dir.mkdir()
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(settings_dir))
    return settings_dir


@pytest.fixture
def client(temp_settings_dir):
    config = Config(static_files_path=None, session_api_keys=[], secret_key=None)
    return TestClient(create_app(config))


@pytest.fixture
def store(temp_settings_dir):
    return AgentProfileStore(temp_settings_dir / "agent-profiles")


def test_empty_store_has_no_active_profile(client):
    result = client.get("/api/agent-profiles")
    assert result.status_code == 200
    assert result.json() == {"profiles": [], "active_agent_profile_id": None}


def test_save_and_get_acp_profile(client, store) -> None:
    response = client.post(
        "/api/agent-profiles/codex",
        json={"acp_server": "codex", "acp_model": "gpt-5.5"},
    )

    assert response.status_code == 201
    assert store.load("codex").acp_server == "codex"
    assert client.get("/api/agent-profiles/codex").status_code == 200


def test_save_rejects_builtin_agent_profile(client) -> None:
    response = client.post(
        "/api/agent-profiles/legacy",
        json={"agent_kind": "openhands", "llm_profile_ref": "default"},
    )

    assert response.status_code == 422


def test_delete_active_acp_profile_keeps_agent_settings(client, store) -> None:
    store.save(ACPAgentProfile(name="codex", acp_server="codex", acp_model="gpt-5.5"))
    profile_id = client.get("/api/agent-profiles/codex").json()["profile"]["id"]
    assert client.post(f"/api/agent-profiles/{profile_id}/activate").status_code == 200
    assert (
        client.patch(
            "/api/settings",
            json={
                "agent_settings_diff": {
                    "acp_server": "codex",
                    "acp_model": "gpt-5.5",
                }
            },
        ).status_code
        == 200
    )

    assert client.delete("/api/agent-profiles/codex").status_code == 200
    settings = client.get("/api/settings").json()["agent_settings"]
    assert settings["acp_server"] == "codex"
    assert settings["acp_model"] == "gpt-5.5"


def test_materialize_valid_acp_profile(client, store) -> None:
    store.save(ACPAgentProfile(name="codex", acp_server="codex", acp_model="gpt-5.5"))

    response = client.post("/api/agent-profiles/codex/materialize")

    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert body["agent_kind"] == "acp"
    assert body["errors"] == []
    assert body["resolved_settings"]["agent_kind"] == "acp"


@pytest.mark.parametrize("kind", ["openhands", None])
def test_list_hides_legacy_default_and_preserves_its_file(client, store, kind):
    store.save(ACPAgentProfile(name="default", acp_server="codex"))
    first = client.get("/api/agent-profiles").json()
    legacy_id = first["active_agent_profile_id"]
    path = store.base_dir / "default.json"
    data = {"name": "default", "id": legacy_id}
    if kind is not None:
        data["agent_kind"] = kind
    legacy = json.dumps(data)
    path.write_text(legacy)
    for name in ("claude-code", "codex", "opencode"):
        store.save(ACPAgentProfile(name=name, acp_server=name))

    listing = client.get("/api/agent-profiles")
    assert listing.status_code == 200
    profiles = listing.json()["profiles"]
    assert {p["name"] for p in profiles} == {"claude-code", "codex", "opencode"}
    assert listing.json()["active_agent_profile_id"] in {p["id"] for p in profiles}
    assert (
        client.post(
            "/api/agent-profiles/default", json={"acp_server": "codex"}
        ).status_code
        == 409
    )
    assert (
        client.patch(
            "/api/settings", json={"active_agent_profile_id": legacy_id}
        ).status_code
        == 404
    )
    assert client.post(f"/api/agent-profiles/{legacy_id}/activate").status_code == 404
    assert path.read_text() == legacy
