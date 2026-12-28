"""In-memory OAuth token storage for FastMCP MCP clients.

FastMCP's OAuth client reads and writes an ``AsyncKeyValue`` token store.
This adapter maps FastMCP's token/client-info/expiry keys onto an
``MCPOAuthState`` so a server test can hand the refreshed state back to the
caller.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple, SupportsFloat

from openhands.sdk.mcp.config import (
    MCPOAuthState,
    MCPOAuthTokenStorageField,
)


class _OAuthKeySpec(NamedTuple):
    suffix: str
    collection: str
    field: MCPOAuthTokenStorageField


_OAUTH_KEY_SPECS: tuple[_OAuthKeySpec, ...] = (
    _OAuthKeySpec("/tokens", "mcp-oauth-token", "tokens"),
    _OAuthKeySpec("/client_info", "mcp-oauth-client-info", "client_info"),
    _OAuthKeySpec("/token_expiry", "mcp-oauth-token-expiry", "token_expires_at"),
)


def _state_field_for_fastmcp_key(
    key: str,
    collection: str | None,
) -> MCPOAuthTokenStorageField | None:
    for spec in _OAUTH_KEY_SPECS:
        if collection == spec.collection and key.endswith(spec.suffix):
            return spec.field
    return None


class InMemoryMCPOAuthTokenStore:
    """In-memory store used by non-mutating MCP install probes."""

    def __init__(
        self,
        *,
        state: MCPOAuthState | None = None,
    ):
        self._state = state or MCPOAuthState()

    def export_state(self) -> MCPOAuthState:
        return self._state

    async def get(
        self, key: str, *, collection: str | None = None
    ) -> dict[str, Any] | None:
        field = _state_field_for_fastmcp_key(key, collection)
        if field is None:
            return None
        return self._state.get_token_storage_value(field)

    async def ttl(
        self, key: str, *, collection: str | None = None
    ) -> tuple[dict[str, Any] | None, float | None]:
        return await self.get(key, collection=collection), None

    async def put(
        self,
        key: str,
        value: Mapping[str, Any],
        *,
        collection: str | None = None,
        ttl: SupportsFloat | None = None,
    ) -> None:
        del ttl
        field = _state_field_for_fastmcp_key(key, collection)
        if field is not None:
            self._state = self._state.with_token_storage_value(field, value)

    async def delete(self, key: str, *, collection: str | None = None) -> bool:
        field = _state_field_for_fastmcp_key(key, collection)
        if field is None:
            return False
        state, deleted = self._state.without_token_storage_value(field)
        if deleted:
            self._state = state
        return deleted

    async def get_many(
        self, keys: Sequence[str], *, collection: str | None = None
    ) -> list[dict[str, Any] | None]:
        return [await self.get(key, collection=collection) for key in keys]

    async def ttl_many(
        self, keys: Sequence[str], *, collection: str | None = None
    ) -> list[tuple[dict[str, Any] | None, float | None]]:
        return [await self.ttl(key, collection=collection) for key in keys]

    async def put_many(
        self,
        keys: Sequence[str],
        values: Sequence[Mapping[str, Any]],
        *,
        collection: str | None = None,
        ttl: SupportsFloat | None = None,
    ) -> None:
        if len(keys) != len(values):
            raise ValueError("keys and values must have the same length")
        for key, value in zip(keys, values, strict=True):
            await self.put(key, value, collection=collection, ttl=ttl)

    async def delete_many(
        self, keys: Sequence[str], *, collection: str | None = None
    ) -> int:
        deleted = 0
        for key in keys:
            if await self.delete(key, collection=collection):
                deleted += 1
        return deleted
