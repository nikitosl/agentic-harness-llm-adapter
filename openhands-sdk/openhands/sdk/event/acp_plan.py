"""ACPPlanEvent — an ACP agent's current task plan.

ACP agents report their plan with ``plan`` session updates: Claude Code
renders its ``TodoWrite`` tool this way and Codex its ``update_plan``. Each
update carries the *whole* plan, so the latest :class:`ACPPlanEvent` in a
conversation is its current plan.

Not an ``LLMConvertibleEvent``: the plan is the ACP server's own state.
"""

from typing import Literal

from pydantic import BaseModel, Field
from rich.text import Text

from openhands.sdk.event.base import Event
from openhands.sdk.event.types import SourceType


class ACPPlanEntry(BaseModel):
    """One task of an ACP agent's plan."""

    content: str = Field(description="What the task is meant to accomplish.")
    status: Literal["pending", "in_progress", "completed"]
    priority: Literal["high", "medium", "low"]


class ACPPlanEvent(Event):
    """The full, current plan of an ACP agent (replaces any earlier one)."""

    source: SourceType = "agent"
    entries: list[ACPPlanEntry] = Field(
        default_factory=list, description="Every task of the plan, in order."
    )

    @property
    def visualize(self) -> Text:
        content = Text()
        content.append("Plan:", style="bold")
        for entry in self.entries:
            content.append(f"\n[{entry.status}] {entry.content}")
        return content
