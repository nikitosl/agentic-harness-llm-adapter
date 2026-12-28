"""Tests for Conversation constructor with secrets parameter."""

import tempfile

from pydantic import SecretStr

from openhands.sdk.conversation import Conversation
from openhands.sdk.conversation.impl.local_conversation import LocalConversation
from openhands.sdk.llm import LLM
from openhands.sdk.secret import SecretSource
from tests.fixtures.agents import FixtureAgent


# NOTE: module-level on purpose. A function-local ``SecretSource``
# (DiscriminatedUnionMixin) subclass auto-registers globally and makes the
# registry raise "Local classes not supported!" on any later discriminated-union
# validation in the same xdist worker (e.g. unrelated ConversationState
# deserialization).
class _DynamicTokenSource(SecretSource):
    def get_value(self):
        return "dynamic-token-789"


class _CallableApiKeySource(SecretSource):
    def get_value(self):
        return "callable-api-key"


def create_test_agent() -> FixtureAgent:
    """Create a test agent."""
    llm = LLM(model="gpt-4o-mini", api_key=SecretStr("test-key"), usage_id="test-llm")
    return FixtureAgent(llm=llm)


def test_local_conversation_constructor_with_secrets():
    """Test LocalConversation constructor accepts and initializes secrets."""
    agent = create_test_agent()

    # Test secrets as dict[str, str]
    test_secrets = {
        "API_KEY": "test-api-key-123",
        "DATABASE_URL": "postgresql://localhost/test",
        "AUTH_TOKEN": "bearer-token-456",
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        conv = Conversation(
            agent=agent, workspace=tmpdir, persistence_dir=tmpdir, secrets=test_secrets
        )

        # Verify it's a LocalConversation
        assert isinstance(conv, LocalConversation)

        # Verify secrets were initialized
        secret_registry = conv.state.secret_registry
        assert secret_registry is not None

        # Verify secrets are accessible through the secret registry
        env_vars = secret_registry.get_secrets_as_env_vars("echo $API_KEY")
        assert env_vars == {"API_KEY": "test-api-key-123"}

        env_vars = secret_registry.get_secrets_as_env_vars("echo $DATABASE_URL")
        assert env_vars == {"DATABASE_URL": "postgresql://localhost/test"}

        # Test multiple secrets in one command
        env_vars = secret_registry.get_secrets_as_env_vars(
            "export API_KEY=$API_KEY && export AUTH_TOKEN=$AUTH_TOKEN"
        )
        assert env_vars == {
            "API_KEY": "test-api-key-123",
            "AUTH_TOKEN": "bearer-token-456",
        }


def test_local_conversation_constructor_with_callable_secrets():
    """Test LocalConversation constructor with callable secrets."""
    agent = create_test_agent()

    test_secrets = {
        "STATIC_KEY": "static-value",
        "DYNAMIC_TOKEN": _DynamicTokenSource(),
        "API_KEY": _CallableApiKeySource(),
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        conv = Conversation(
            agent=agent, workspace=tmpdir, persistence_dir=tmpdir, secrets=test_secrets
        )

        # Verify it's a LocalConversation
        assert isinstance(conv, LocalConversation)

        # Verify callable secrets work
        secret_registry = conv.state.secret_registry

        env_vars = secret_registry.get_secrets_as_env_vars("echo $DYNAMIC_TOKEN")
        assert env_vars == {"DYNAMIC_TOKEN": "dynamic-token-789"}

        env_vars = secret_registry.get_secrets_as_env_vars("echo $API_KEY")
        assert env_vars == {"API_KEY": "callable-api-key"}

        env_vars = secret_registry.get_secrets_as_env_vars("echo $STATIC_KEY")
        assert env_vars == {"STATIC_KEY": "static-value"}


def test_local_conversation_constructor_without_secrets():
    """Test LocalConversation constructor works without secrets parameter."""
    agent = create_test_agent()

    with tempfile.TemporaryDirectory() as tmpdir:
        conv = Conversation(
            agent=agent,
            workspace=tmpdir,
            persistence_dir=tmpdir,
            # No secrets parameter
        )

        # Verify it's a LocalConversation
        assert isinstance(conv, LocalConversation)

        # Verify secrets manager exists but is empty
        secret_registry = conv.state.secret_registry
        assert secret_registry is not None

        # Should return empty dict for any command
        env_vars = secret_registry.get_secrets_as_env_vars("echo $API_KEY")
        assert env_vars == {}


def test_local_conversation_constructor_with_empty_secrets():
    """Test LocalConversation constructor with empty secrets dict."""
    agent = create_test_agent()

    with tempfile.TemporaryDirectory() as tmpdir:
        conv = Conversation(
            agent=agent,
            workspace=tmpdir,
            persistence_dir=tmpdir,
            secrets={},  # Empty dict
        )

        # Verify it's a LocalConversation
        assert isinstance(conv, LocalConversation)

        # Verify secrets manager exists but is empty
        secret_registry = conv.state.secret_registry
        assert secret_registry is not None

        # Should return empty dict for any command
        env_vars = secret_registry.get_secrets_as_env_vars("echo $API_KEY")
        assert env_vars == {}


def test_conversation_factory_routing_with_secrets():
    """Test that Conversation factory routes to LocalConversation with secrets."""
    agent = create_test_agent()
    test_secrets = {"API_KEY": "test-key"}

    # Test LocalConversation routing
    with tempfile.TemporaryDirectory() as tmpdir:
        local_conv = Conversation(agent=agent, workspace=tmpdir, secrets=test_secrets)
        assert isinstance(local_conv, LocalConversation)


def test_secrets_parameter_type_validation():
    """Test that secrets parameter accepts correct types."""
    agent = create_test_agent()

    # Test with valid dict[str, str]
    with tempfile.TemporaryDirectory() as tmpdir:
        conv = Conversation(agent=agent, workspace=tmpdir, secrets={"KEY": "value"})
        assert isinstance(conv, LocalConversation)

    with tempfile.TemporaryDirectory() as tmpdir:
        conv = Conversation(
            agent=agent, workspace=tmpdir, secrets={"KEY": "secret-value"}
        )  # type: ignore[dict-item]
        assert isinstance(conv, LocalConversation)

    # Test with None (should work)
    with tempfile.TemporaryDirectory() as tmpdir:
        conv = Conversation(agent=agent, workspace=tmpdir, secrets=None)
        assert isinstance(conv, LocalConversation)
