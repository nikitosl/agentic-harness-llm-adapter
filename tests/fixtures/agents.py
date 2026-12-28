"""Inert agent for tests of state, tool registration and conversation services."""

from openhands.sdk.agent.base import AgentBase
from openhands.sdk.conversation.state import ConversationExecutionStatus
from openhands.sdk.event import MessageEvent
from openhands.sdk.llm import LLM


class FixtureAgent(AgentBase):
    def step(self, conversation, on_event, on_token=None) -> None:
        raise AssertionError("This fixture does not execute agent turns")


class ScriptedReplyAgent(FixtureAgent):
    """One scripted text reply per turn, from the agent's scripted LLM."""

    def step(self, conversation, on_event, on_token=None):
        if type(self.llm).completion is LLM.completion:
            raise AssertionError("A scripted completion is required")
        messages = [
            event.llm_message
            for event in conversation.state.events
            if isinstance(event, MessageEvent)
        ]
        response = self.llm.completion(messages=messages)
        on_event(MessageEvent(source="agent", llm_message=response.message))
        conversation.state.transition(
            ConversationExecutionStatus.FINISHED, "scripted reply"
        )

    async def astep(self, conversation, on_event, on_token=None):
        if type(self.llm).acompletion is LLM.acompletion:
            raise AssertionError("A scripted asynchronous completion is required")
        messages = [
            event.llm_message
            for event in conversation.state.events
            if isinstance(event, MessageEvent)
        ]
        response = await self.llm.acompletion(messages=messages)
        on_event(MessageEvent(source="agent", llm_message=response.message))
        conversation.state.transition(
            ConversationExecutionStatus.FINISHED, "scripted reply"
        )
