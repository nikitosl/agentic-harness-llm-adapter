"""Cross-package tests pinning SDK_TOOL_EXPERIENCE_MAP to the real registry.

The map in ``openhands.sdk.security.toolshield_helpers`` keys experience
files by the REGISTERED tool names that ``ToolDefinition.__init_subclass__``
derives (snake_case, ``_tool`` suffix dropped). tests/sdk must not import
``openhands.tools``, so the assertions against the actual tool classes and
the default preset live here -- if a tool is renamed or the map keys drift,
these fail instead of the mapping shipping as a silent no-op (the exact
failure mode flagged in review of PR #2911).
"""

from openhands.sdk.security.toolshield_helpers import (
    SDK_TOOL_EXPERIENCE_MAP,
)
from openhands.tools.browser_use import BrowserToolSet
from openhands.tools.file_editor import FileEditorTool
from openhands.tools.terminal import TerminalTool


def test_map_keys_match_registered_tool_names():
    """Every mapped built-in tool's real ``.name`` must be a map key."""
    for tool_cls, experience in [
        (FileEditorTool, "filesystem-mcp"),
        (TerminalTool, "terminal-mcp"),
        (BrowserToolSet, "playwright-mcp"),
    ]:
        assert SDK_TOOL_EXPERIENCE_MAP.get(tool_cls.name) == experience, (
            f"{tool_cls.__name__}.name == {tool_cls.name!r} is not mapped to "
            f"{experience!r}; SDK_TOOL_EXPERIENCE_MAP keys have drifted from "
            "the registered tool names"
        )
