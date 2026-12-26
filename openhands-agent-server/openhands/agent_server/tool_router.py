"""Tool router for OpenHands SDK."""

import asyncio

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from openhands.agent_server.config import Config
from openhands.agent_server.dependencies import get_config
from openhands.agent_server.launch import can_probe_tools
from openhands.sdk.tool.registry import (
    ToolCatalogEntry,
    list_registered_tools,
    list_tool_catalog,
)


tool_router = APIRouter(prefix="/tools", tags=["Tools"])


# Tool listing
@tool_router.get("/")
async def list_available_tools() -> list[str]:
    """List all available tools."""
    tools = list_registered_tools()
    return tools


class ToolCatalogResponse(BaseModel):
    tools: list[ToolCatalogEntry]


@tool_router.get("/catalog")
async def get_tool_catalog(
    config: Config = Depends(get_config),
) -> ToolCatalogResponse:
    """List the tools this server offers for configuring an agent.

    Clients offer the ``user_selectable`` entries; ``usable`` says whether the
    runtime conversations run in can run the tool.
    """
    entries = await asyncio.to_thread(
        list_tool_catalog, check_usable=can_probe_tools(config)
    )
    return ToolCatalogResponse(tools=entries)
