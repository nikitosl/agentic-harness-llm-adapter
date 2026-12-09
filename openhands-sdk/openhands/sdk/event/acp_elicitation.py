"""An ACP agent's question to the person (a form elicitation) and its answer.

ACP agents ask the client for input with ``elicitation/create``: Claude Code
renders its ``AskUserQuestion`` tool this way and Codex its
``request_user_input``. When the conversation's agent has
``acp_elicitation`` on, the bridge records the question as an
:class:`ACPElicitationRequestEvent` and waits, inside the agent's turn, for
the person's answer; the answer, or its cancellation, is recorded as an
:class:`ACPElicitationResponseEvent` pointing back at the question.

A question is pending until its response event exists. The wait lives in
the running ACP turn, so a question left without a response by a restart is
closed as cancelled when the agent starts again.

Neither event reaches an LLM: the ACP server gets the answer as the
elicitation's result.
"""

from typing import Any, Literal

from pydantic import Field
from rich.text import Text

from openhands.sdk.event.base import Event
from openhands.sdk.event.types import EventID, SourceType, ToolCallID


ElicitationAction = Literal["accept", "decline", "cancel"]


class ACPElicitationRequestEvent(Event):
    """An ACP agent asked the person to fill in a form."""

    source: SourceType = "agent"
    message: str = Field(description="What the agent asks, shown above the form.")
    requested_schema: dict[str, Any] = Field(
        description=(
            "The form, as the flat JSON Schema object of ACP form elicitation: "
            "`string` fields with `oneOf` options, `array` fields with "
            "`items.anyOf` options, and free-text `string` fields."
        )
    )
    tool_call_id: ToolCallID | None = Field(
        default=None, description="The ACP tool call that asks, if any."
    )

    @property
    def visualize(self) -> Text:
        content = Text()
        content.append("Question: ", style="bold")
        content.append(self.message)
        return content


class ACPElicitationResponseEvent(Event):
    """The person's answer to an :class:`ACPElicitationRequestEvent`."""

    source: SourceType = "user"
    request_id: EventID = Field(description="The question answered.")
    action: ElicitationAction = Field(
        description=(
            "`accept` with the filled-in `content`, `decline` when the person "
            "chose not to answer, `cancel` when the question was withdrawn "
            "(interrupt, a new message, restart)."
        )
    )
    content: dict[str, Any] | None = Field(
        default=None, description="The form's values, when accepted."
    )

    @property
    def visualize(self) -> Text:
        content = Text()
        content.append(f"Answer ({self.action})", style="bold")
        if self.content:
            content.append(f": {self.content}")
        return content
