"""Tests for the Agent immutability contract."""

import pytest
from pydantic import ValidationError

from openhands.sdk.llm import LLM
from tests.fixtures.agents import FixtureAgent


def test_agent_is_frozen():
    agent = FixtureAgent(llm=LLM(model="gpt-4o-mini", usage_id="test-llm"), tools=[])

    with pytest.raises(ValidationError, match="Instance is frozen"):
        agent.agent_context = None
