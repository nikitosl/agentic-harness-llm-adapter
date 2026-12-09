"""Read persisted task actions and observations."""

from collections.abc import Sequence

from pydantic import Field
from pydantic.json_schema import SkipJsonSchema
from rich.text import Text

from openhands.sdk import ImageContent, TextContent
from openhands.sdk.event.types import UnmaskedID
from openhands.sdk.tool import Action, Observation


class TaskAction(Action):
    """Schema for launching a sub-agent task."""

    description: str | None = Field(
        default=None,
        description="A short (3-5 word) description of the task.",
    )
    prompt: str = Field(
        description="The task for the agent to perform.",
    )
    subagent_type: str = Field(
        default="general-purpose",
        description="The type of specialized agent to use for this task.",
    )
    resume: str | None = Field(
        default=None,
        description="Task ID of the task to resume from.",
    )
    max_turns: SkipJsonSchema[int | None] = Field(
        default=None,
        description="Deprecated: This field is ignored and will be removed "
        "in version 2. Maximum iterations are now determined by "
        "the agent definition or parent conversation.",
        deprecated=True,
        ge=1,
    )


class TaskObservation(Observation):
    """Observation from a task execution."""

    task_id: UnmaskedID = Field(description="The unique identifier of the task.")
    subagent: str = Field(description="The subagent of the task.")
    status: str = Field(description="The status of the task.")

    def _get_task_info(self) -> str:
        return (
            f"Task ID: {self.task_id}\nSubagent: {self.subagent}\nStatus: {self.status}"
        )

    @property
    def visualize(self) -> Text:
        text = Text()
        text.append(self._get_task_info(), style="blue")
        text.append("\n")

        if self.is_error:
            text.append("❌ ", style="red bold")
            text.append(self.ERROR_MESSAGE_HEADER, style="bold red")

        text.append(self.text)
        return text

    @property
    def to_llm_content(self) -> Sequence[TextContent | ImageContent]:
        """
        Default content formatting for converting observation to LLM readable content.
        Subclasses can override to provide richer content (e.g., images, diffs).
        """
        llm_content: list[TextContent | ImageContent] = [
            TextContent(text=self._get_task_info())
        ]
        if self.is_error:
            llm_content.append(TextContent(text=self.ERROR_MESSAGE_HEADER))
        llm_content.extend(self.content)
        return llm_content
