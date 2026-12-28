"""LocalConversation lazily resolves persistent memory (``AgentContext.load_memory``).

Memory resolution mirrors project skills: AgentContext cannot read the
workspace at validation time, so LocalConversation loads the MEMORY.md indexes
on the first ``send_message()`` and the result lands in the agent's context,
which renders it into the system message suffix.
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from openhands.sdk.context.agent_context import AgentContext
from openhands.sdk.context.memory import MEMORY_INDEX_RELPATH
from openhands.sdk.conversation.impl.local_conversation import LocalConversation
from openhands.sdk.llm import Message, TextContent
from tests.fixtures.agents import FixtureAgent
from tests.fixtures.test_llm import TestLLM


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Keep the user memory tier (``~/.openhands/memory/``) off the host home."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    # USERPROFILE is what Path.home() reads on Windows, where HOME is a no-op.
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


def _agent(agent_context: AgentContext) -> FixtureAgent:
    return FixtureAgent(
        llm=TestLLM.from_messages(
            [Message(role="assistant", content=[TextContent(text="ok")])],
            model="test-model",
        ),
        agent_context=agent_context,
    )


def _write_memory_index(workspace: Path, text: str) -> None:
    index = workspace / MEMORY_INDEX_RELPATH
    index.parent.mkdir(parents=True)
    index.write_text(text)


def _system_message_suffix(tmp_path: Path, agent_context: AgentContext) -> str:
    """The system message suffix of the agent after the first message."""
    conversation = LocalConversation(
        agent=_agent(agent_context),
        workspace=tmp_path / "workspace",
        persistence_dir=tmp_path / "conversation",
        delete_on_close=True,
    )
    try:
        conversation.send_message("hi")
        context = conversation.agent.agent_context
        assert context is not None
        return context.get_system_message_suffix() or ""
    finally:
        conversation.close()


def test_load_memory_flag_injects_memory_into_system_prompt(tmp_path: Path):
    workspace = tmp_path / "workspace"
    _write_memory_index(workspace, "- SENTINEL_MEMORY_789\n")

    suffix = _system_message_suffix(tmp_path, AgentContext(load_memory=True))

    assert "<MEMORY_CONTEXT>" in suffix
    assert "SENTINEL_MEMORY_789" in suffix


def test_load_memory_flag_off_ignores_memory_files(tmp_path: Path):
    workspace = tmp_path / "workspace"
    _write_memory_index(workspace, "- SENTINEL_MEMORY_789\n")

    suffix = _system_message_suffix(tmp_path, AgentContext())

    assert "SENTINEL_MEMORY_789" not in suffix
    assert "<MEMORY_CONTEXT>" not in suffix


def test_load_memory_without_memory_files_is_noop(tmp_path: Path):
    (tmp_path / "workspace").mkdir()

    suffix = _system_message_suffix(tmp_path, AgentContext(load_memory=True))

    assert "<MEMORY_CONTEXT>" not in suffix


def test_load_memory_failure_does_not_prevent_startup(tmp_path: Path):
    workspace = tmp_path / "workspace"
    _write_memory_index(workspace, "- SENTINEL_MEMORY_789\n")

    with patch(
        "openhands.sdk.conversation.impl.local_conversation.load_memory",
        side_effect=OSError("disk error"),
    ):
        suffix = _system_message_suffix(tmp_path, AgentContext(load_memory=True))

    assert "<MEMORY_CONTEXT>" not in suffix
