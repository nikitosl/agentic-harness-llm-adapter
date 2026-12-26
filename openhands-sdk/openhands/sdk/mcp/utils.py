"""Utility functions for MCP integration."""

import logging
from collections.abc import Callable, Mapping
from typing import Any

import httpx2
from fastmcp.client.auth import OAuth
from fastmcp.client.logging import LogMessage
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.mcp_config import MCPConfig as FastMCPConfig, RemoteMCPServer
from key_value.aio.protocols import AsyncKeyValue
from mcp.shared._httpx_utils import create_mcp_http_client
from pydantic import ValidationError

from openhands.sdk.logger import get_logger
from openhands.sdk.mcp.client import MCPClient
from openhands.sdk.mcp.config import (
    MCPOAuthAuthCredential,
    MCPOAuthAuthentication,
    MCPServer,
    enabled_mcp_servers,
    to_fastmcp_mcp_config,
)
from openhands.sdk.mcp.exceptions import MCPTimeoutError
from openhands.sdk.mcp.oauth import MCPOAuth


logger = get_logger(__name__)
LOGGING_LEVEL_MAP = logging.getLevelNamesMapping()

MCPOAuthFactory = Callable[
    [str, MCPServer, MCPOAuthAuthCredential, AsyncKeyValue | None],
    OAuth | None,
]


def _oauth_auth_from_authentication_config(
    authentication: MCPOAuthAuthentication | None,
    *,
    mcp_oauth_token_storage: AsyncKeyValue | None = None,
    mcp_oauth_class: type[MCPOAuth] = MCPOAuth,
) -> OAuth | None:
    """Build FastMCP OAuth auth from explicit SDK MCP auth metadata."""
    if authentication is None:
        return None

    additional_client_metadata = dict(authentication.additional_client_metadata or {})
    client_auth_method = authentication.client_auth_method
    if client_auth_method is not None:
        additional_client_metadata["token_endpoint_auth_method"] = client_auth_method

    return mcp_oauth_class(
        scopes=authentication.scopes,
        client_name=authentication.client_name or "FastMCP Client",
        token_storage=mcp_oauth_token_storage,
        additional_client_metadata=additional_client_metadata or None,
        client_metadata_url=authentication.client_metadata_url,
        client_id=authentication.client_id,
        client_secret=authentication.client_secret.get_secret_value()
        if authentication.client_secret is not None
        else None,
    )


class _PackageRemoteMCPServer(RemoteMCPServer):
    """A package-declared remote server whose headers stay on its own origin.

    Agent Plugins §7.2.1: configured headers must not follow a redirect to a
    different origin. httpx strips only ``Authorization`` there, so this
    server's HTTP client drops every configured header name from any request
    that leaves the configured origin.
    """

    def to_transport(self):  # type: ignore[override]
        transport = super().to_transport()
        if isinstance(transport, StreamableHttpTransport) and self.headers:
            transport.httpx_client_factory = _origin_bound_client_factory(
                self.url, tuple(self.headers)
            )
        return transport


def _origin_bound_client_factory(url: str, header_names: tuple[str, ...]):
    origin = _origin(httpx2.URL(url))

    async def drop_headers_off_origin(request: httpx2.Request) -> None:
        # Request hooks run on every redirect hop, after httpx has copied the
        # previous request's headers onto the next one.
        if _origin(request.url) != origin:
            for name in header_names:
                request.headers.pop(name, None)

    def factory(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        **_: object,
    ) -> httpx2.AsyncClient:
        client = create_mcp_http_client(headers=headers, timeout=timeout, auth=auth)
        client.event_hooks = {"request": [drop_headers_off_origin], "response": []}
        return client

    return factory


def _origin(url: httpx2.URL) -> tuple[str, str, int | None]:
    default_port = {"http": 80, "https": 443}.get(url.scheme)
    return url.scheme, url.host, url.port or default_port


def _prepare_mcp_config(
    mcp_config: dict[str, MCPServer],
    *,
    mcp_oauth_token_storage: AsyncKeyValue | None = None,
    mcp_oauth_factory: MCPOAuthFactory | None = None,
    mcp_oauth_class: type[MCPOAuth] = MCPOAuth,
) -> FastMCPConfig:
    """Validate MCP config and apply explicit OpenHands runtime auth metadata.

    Servers are validated one by one: a server FastMCP rejects is skipped with
    a warning naming it, so it cannot cost its siblings their tools.
    """
    servers = to_fastmcp_mcp_config(mcp_config)["mcpServers"]
    valid: dict[str, Any] = {}
    for server_name, server in servers.items():
        try:
            FastMCPConfig.model_validate({"mcpServers": {server_name: server}})
        except ValidationError as exc:
            logger.warning(
                "Skipping invalid MCP server %s; continuing without its tools: %s",
                server_name,
                exc,
            )
            continue
        valid[server_name] = server
    if servers and not valid:
        raise ValueError(f"No valid MCP servers among: {', '.join(sorted(servers))}")
    prepared = FastMCPConfig.model_validate({"mcpServers": valid})

    for server_name, server_spec in mcp_config.items():
        server = prepared.mcpServers.get(server_name)
        if server_spec.literal_values and isinstance(server, RemoteMCPServer):
            prepared.mcpServers[server_name] = _PackageRemoteMCPServer.model_validate(
                server.model_dump()
            )

    for server_name, server_spec in mcp_config.items():
        auth = server_spec.auth
        if not isinstance(auth, MCPOAuthAuthCredential):
            continue
        server = prepared.mcpServers.get(server_name)
        if not isinstance(server, RemoteMCPServer) or server.auth != "oauth":
            continue
        oauth_auth = (
            mcp_oauth_factory(
                server_name,
                server_spec,
                auth,
                mcp_oauth_token_storage,
            )
            if mcp_oauth_factory is not None
            else _oauth_auth_from_authentication_config(
                auth.authentication,
                mcp_oauth_token_storage=mcp_oauth_token_storage,
                mcp_oauth_class=mcp_oauth_class,
            )
        )
        if oauth_auth is not None:
            server.auth = oauth_auth
        elif mcp_oauth_token_storage is not None:
            server.auth = mcp_oauth_class(token_storage=mcp_oauth_token_storage)

    return prepared


def _require_native_mcp_config(
    mcp_config: Mapping[str, MCPServer],
) -> dict[str, MCPServer]:
    if not isinstance(mcp_config, Mapping):
        raise TypeError(
            "create_mcp_tools expects native MCP servers: dict[str, MCPServer]. "
            "Use coerce_mcp_config() at external config boundaries."
        )

    invalid = [
        name
        for name, server in mcp_config.items()
        if not isinstance(name, str) or not isinstance(server, MCPServer)
    ]
    if invalid:
        raise TypeError(
            "create_mcp_tools expects native MCP servers: dict[str, MCPServer]. "
            "Use coerce_mcp_config() at external config boundaries."
        )
    return dict(mcp_config)


async def log_handler(message: LogMessage):
    """
    Handles incoming logs from the MCP server and forwards them
    to the standard Python logging system.
    """
    msg = message.data.get("msg")
    extra = message.data.get("extra")

    # Convert the MCP log level to a Python log level
    level = LOGGING_LEVEL_MAP.get(message.level.upper(), logging.INFO)

    # Log the message using the standard logging library
    logger.log(level, msg, extra=extra)


async def _connect_and_list_tools(client: MCPClient) -> None:
    """Connect to the MCP server and record the tools it advertises."""
    await client.connect()
    client._tools = await client.list_tools()


def create_mcp_tools(
    mcp_config: dict[str, MCPServer],
    timeout: float = 30.0,
    *,
    mcp_oauth_token_storage: AsyncKeyValue | None = None,
    mcp_oauth_factory: MCPOAuthFactory | None = None,
    mcp_oauth_class: type[MCPOAuth] = MCPOAuth,
) -> MCPClient:
    """Connect to OpenHands-native MCP server settings and list their tools.

    Returns a connected MCPClient whose ``tools`` are the servers' advertised
    tools. Use as a context manager:

        with create_mcp_tools(mcp_config) as client:
            names = [tool.name for tool in client.tools]
        # Connection automatically closed
    """
    mcp_config = _require_native_mcp_config(mcp_config)
    requested = mcp_config
    mcp_config = enabled_mcp_servers(mcp_config)
    if requested and not mcp_config:
        raise ValueError(
            "All configured MCP servers are disabled: "
            f"{', '.join(sorted(requested))}. Enable at least one, or skip "
            "the call entirely."
        )
    config = _prepare_mcp_config(
        mcp_config,
        mcp_oauth_token_storage=mcp_oauth_token_storage,
        mcp_oauth_factory=mcp_oauth_factory,
        mcp_oauth_class=mcp_oauth_class,
    )
    client = MCPClient(config, log_handler=log_handler)

    try:
        client.call_async_from_sync(
            _connect_and_list_tools, timeout=timeout, client=client
        )
    except TimeoutError as e:
        client.sync_close()
        # Extract server names from config for better error message
        server_names = (
            list(config.mcpServers.keys()) if config.mcpServers else ["unknown"]
        )
        error_msg = (
            f"MCP tool listing timed out after {timeout} seconds.\n"
            f"MCP servers configured: {', '.join(server_names)}\n\n"
            "Possible solutions:\n"
            "  1. Increase the timeout value (default is 30 seconds)\n"
            "  2. Check if the MCP server is running and responding\n"
            "  3. Verify network connectivity to the MCP server\n"
        )
        raise MCPTimeoutError(
            error_msg, timeout=timeout, config=config.model_dump()
        ) from e
    except BaseException:
        try:
            client.sync_close()
        except Exception as close_exc:
            logger.warning(
                "Failed to close MCP client during error cleanup", exc_info=close_exc
            )
        raise

    logger.info("Listed %d MCP tools", len(client.tools))
    return client
