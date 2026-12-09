"""Wire schemas for events in archived project conversations."""

from pydantic import BaseModel, Field

from openhands.sdk.event.types import UnmaskedID
from openhands.sdk.tool import Action, Observation


class ProjectConversationSummary(BaseModel):
    conversation_id: UnmaskedID
    title: str | None = None
    execution_status: str
    attention: str
    resolved: str | None = None
    turn: str | None = None
    ask: str | None = None
    automation_id: str | None = None
    parent_conversation_id: UnmaskedID | None = None
    updated_at: str | None = None


class ListWorkersAction(Action):
    pass


class ListWorkersObservation(Observation):
    project_id: UnmaskedID | None = None
    conversations: list[ProjectConversationSummary] = Field(default_factory=list)


class MessageWorkerAction(Action):
    conversation_id: str
    message: str = Field(min_length=1)


class MessageWorkerObservation(Observation):
    conversation_id: UnmaskedID | None = None


class WriteArtifactAction(Action):
    path: str
    name: str | None = Field(default=None)


class WriteArtifactObservation(Observation):
    project_id: UnmaskedID | None = None
    name: str | None = None
    size: int | None = None


class ReadArtifactAction(Action):
    name: str
    path: str | None = Field(default=None)


class ReadArtifactObservation(Observation):
    project_id: UnmaskedID | None = None
    name: str | None = None
    path: str | None = Field(default=None)


class ListArtifactsAction(Action):
    pass


class ListArtifactsObservation(Observation):
    project_id: UnmaskedID | None = None


class ReadWorkerAction(Action):
    conversation_id: str
    limit: int = Field(default=20, ge=1, le=100)


class ReadWorkerObservation(Observation):
    conversation_id: UnmaskedID | None = None


class ReadProjectMemoryAction(Action):
    name: str = Field(default="MEMORY.md")


class ReadProjectMemoryObservation(Observation):
    name: str | None = None
    revision: str | None = None


class UpdateProjectMemoryAction(Action):
    name: str = Field(default="MEMORY.md")
    content: str
    base_revision: str | None = Field(default=None)


class UpdateProjectMemoryObservation(Observation):
    name: str | None = None
    revision: str | None = None


class ResolveConversationAction(Action):
    pass


class ResolveConversationObservation(Observation):
    pass
