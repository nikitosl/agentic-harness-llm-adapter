import pytest

from openhands.agent_server.config import Config
from openhands.agent_server.errors import status_for
from openhands.agent_server.launch import launch_source, server_launch_stores
from openhands.agent_server.openai.service import _create_conversation_request
from openhands.agent_server.persistence import (
    PersistedSettings,
    ServerStores,
)
from openhands.sdk import LLM
from openhands.sdk.conversation.request import StartConversationRequest
from openhands.sdk.errors import DomainError
from openhands.sdk.launch import ResolvedLaunch
from openhands.sdk.profiles import ACPAgentProfile
from openhands.sdk.settings.model import ACPAgentSettings


@pytest.fixture
def config(tmp_path, monkeypatch) -> Config:
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(tmp_path / "settings"))
    monkeypatch.setattr(
        "openhands.agent_server.launch.discover_profile_skills", lambda: []
    )
    config = Config(
        conversations_path=tmp_path / "conversations",
        workspace_path=tmp_path / "workspace",
        session_api_keys=[],
    )
    stores = ServerStores.from_config(config)
    stores.llm_profiles.save("fast", LLM(model="fast-model"))
    stores.llm_profiles.save("slow", LLM(model="slow-model"))
    return config


def _activate(config: Config, profile: ACPAgentProfile):
    stores = ServerStores.from_config(config)
    stores.agent_profiles.save(profile)
    stores.settings.save(PersistedSettings(active_agent_profile_id=str(profile.id)))


def _gateway_request(config: Config, model: str) -> StartConversationRequest:
    return _create_conversation_request(
        model=model,
        system_text="Answer briefly.",
        user_content=[],
        config=config,
        stores=ServerStores.from_config(config),
        conversation_id=None,
    )


def _launch(config: Config, request: StartConversationRequest) -> ResolvedLaunch:
    stores = ServerStores.from_config(config)
    settings = stores.settings.load() or PersistedSettings()
    source = launch_source(
        request,
        lambda: server_launch_stores(settings, stores, config.cipher, ()),
        config.cipher,
    )
    assert isinstance(source, ResolvedLaunch)
    return source


def test_the_gateway_launches_an_acp_profile_with_its_own_model(config):
    profile = ACPAgentProfile(name="acp", acp_server="claude-code")
    _activate(config, profile)

    launched = _launch(config, _gateway_request(config, "openhands_fast"))

    assert isinstance(launched.settings, ACPAgentSettings)
    assert launched.profile is not None
    assert launched.profile.agent_profile_id == profile.id
    assert launched.profile.llm_profile_ref is None


def test_without_a_profile_the_gateway_requires_configuration(config):
    with pytest.raises(DomainError) as exc_info:
        _gateway_request(config, "openhands_fast")
    assert status_for(exc_info.value) == 409
    assert not ServerStores.from_config(config).agent_profiles.list()


def test_an_unknown_gateway_model_is_not_found(config):
    _activate(config, ACPAgentProfile(name="acp", acp_server="claude-code"))

    with pytest.raises(DomainError) as exc_info:
        _gateway_request(config, "openhands_missing")

    assert status_for(exc_info.value) == 404
