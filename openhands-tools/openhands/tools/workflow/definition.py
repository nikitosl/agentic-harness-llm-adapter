"""Read persisted workflow actions and observations."""

from typing import Literal

from pydantic import Field

from openhands.sdk.tool import Action, Observation


class WorkflowAction(Action):
    """Schema for running a Python dynamic workflow script."""

    name: str = Field(description="A short name for this workflow run.")
    script: str = Field(
        description=(
            "Python workflow script to run. It must define `async def main(wf):` "
            "and coordinate work only through the provided `wf` object."
        )
    )
    max_concurrency: int = Field(
        default=8,
        ge=1,
        le=64,
        description=(
            "Maximum number of sub-agent tasks to run concurrently. "
            "Consider 2–4 for LLM-heavy workflows to avoid hitting API rate limits."
        ),
    )


class WorkflowObservation(Observation):
    """Observation from a dynamic workflow run."""

    name: str = Field(description="The workflow name that was executed.")
    status: Literal["completed", "error"] = Field(
        description="The workflow execution status."
    )
