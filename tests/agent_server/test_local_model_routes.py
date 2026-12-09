import pytest
from fastapi.testclient import TestClient

from openhands.agent_server.api import create_app
from openhands.agent_server.config import Config


@pytest.mark.parametrize(
    "route", ["profiles", "llm/provider-connections", "meta-profiles", "tools/catalog"]
)
def test_local_model_settings_load(route, tmp_path, monkeypatch):
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(tmp_path))
    client = TestClient(create_app(Config(session_api_keys=[], static_files_path=None)))
    assert client.get(f"/api/{route}").status_code == 200


def test_profile_activation_schema_defaults_to_acp_behavior():
    from openhands.agent_server.profiles_router import ActivateProfileResponse

    schema = ActivateProfileResponse.model_json_schema()
    assert schema["properties"]["llm_applied"]["default"] is False
