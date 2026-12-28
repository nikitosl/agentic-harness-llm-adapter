"""MCP (Model Context Protocol) integration for agent-sdk."""

from typing import TYPE_CHECKING

from openhands.sdk.mcp.client import MCPClient
from openhands.sdk.mcp.config import (
    MCPAuthCredential,
    MCPOAuthAuthCredential,
    MCPOAuthAuthentication,
    MCPOAuthState,
    MCPOAuthStateResponse,
    MCPServer,
    to_fastmcp_mcp_config,
)
from openhands.sdk.mcp.exceptions import (
    MCPError,
    MCPServerStartError,
    MCPTimeoutError,
)


if TYPE_CHECKING:
    from openhands.sdk.mcp.utils import create_mcp_tools


def __getattr__(name: str):
    if name == "create_mcp_tools":
        from openhands.sdk.mcp import utils

        value = getattr(utils, name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


__all__ = [
    "MCPClient",
    "MCPAuthCredential",
    "MCPOAuthAuthCredential",
    "MCPOAuthAuthentication",
    "MCPOAuthState",
    "MCPOAuthStateResponse",
    "MCPServer",
    "create_mcp_tools",
    "to_fastmcp_mcp_config",
    "MCPError",
    "MCPServerStartError",
    "MCPTimeoutError",
]
