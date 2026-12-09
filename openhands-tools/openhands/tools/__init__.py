"""Runtime tools package.

This is the primary import surface for the published ``openhands-tools``
distribution.

Most tool implementations live in explicit submodules (e.g.
``openhands.tools.terminal``). However, we also provide a small set of
convenience re-exports here for the most common tools and presets.

The curated public surface is tracked via ``__all__`` so CI can detect breaking
changes.

Note: BrowserToolSet is intentionally NOT re-exported here to avoid forcing
downstream consumers (e.g., OpenHands-CLI) to bundle the browser-use package
and its heavy dependencies. Users who need browser tools should import directly
from ``openhands.tools.browser_use``.
"""

from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from typing import Any


try:
    __version__ = version("openhands-tools")
except PackageNotFoundError:
    __version__ = "0.0.0"  # fallback for editable/unbuilt environments


_EXPORT_MODULES = {
    "AskOracleTool": "openhands.tools.ask_oracle",
    "FileEditorTool": "openhands.tools.file_editor",
    "TaskTrackerTool": "openhands.tools.task_tracker",
    "TerminalTool": "openhands.tools.terminal",
}


def __getattr__(name: str) -> Any:
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = vars(import_module(module_name))[name]
    globals()[name] = value
    return value


__all__ = [
    "__version__",
    "AskOracleTool",
    "FileEditorTool",
    "TaskTrackerTool",
    "TerminalTool",
]
