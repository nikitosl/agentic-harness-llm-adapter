"""Read persisted planning_file_editor actions and observations."""

from openhands.tools.file_editor.definition import (
    FileEditorAction,
    FileEditorObservation,
)


class PlanningFileEditorAction(FileEditorAction):
    """Schema for planning file editor operations.

    Inherits from FileEditorAction but restricts editing to PLAN.md only.
    Allows viewing any file but only editing PLAN.md.
    """


class PlanningFileEditorObservation(FileEditorObservation):
    """Observation from planning file editor operations.

    Inherits from FileEditorObservation - same structure, just different type.
    """
