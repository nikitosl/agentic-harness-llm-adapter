# MCP client and tools

A Python program reaches Model Context Protocol servers through `openhands.sdk.mcp`. `MCPServer(...)` describes a local server started as a subprocess (`command`, `args`, `env`, `cwd`; stdio transport) or a remote one reached over streamable HTTP or SSE (`url`, `transport`, `headers`, `auth`); `Agent.mcp_config` holds a `{"name": MCPServer(...)}` mapping that the conversation expands with its secrets and hands to the agent. `create_mcp_tools(mcp_config, timeout=30.0)` opens one FastMCP client for all enabled servers on a background event loop and lists their tools: `client.tools` is the servers' raw `mcp.types.Tool` list, with names prefixed `<server>_` when there are several servers, and calls go over the same client connection. The client negotiates the protocol with each server when it connects: the sessionless `server/discover` protocol with a server that answers it, the `initialize` handshake and one MCP session with any other server and over SSE. Remote servers can authenticate with a bearer token, API key, basic auth, custom header or OAuth 2 (dynamic client registration and token refresh against the discovered token endpoint).

Source: `openhands-sdk/openhands/sdk/mcp/`, `openhands-sdk/openhands/sdk/conversation/impl/local_conversation.py`, `openhands-sdk/openhands/sdk/skills/utils.py` (MCP variable expansion)

Examples: none.

## Sub-features

- `S09.config-model`: `MCPServer` forbids unknown fields, requires `command` for stdio and `url` for remote transports, refuses `auth` together with an explicit `Authorization` header, and `coerce_mcp_config` also accepts the external `{"mcpServers": {...}}` shape while `create_mcp_tools` rejects it. Unit: `tests/sdk/mcp/test_create_mcp_tool.py` (`test_create_mcp_tools_rejects_external_config_shapes`). Example: none. Real-LLM: none.
- `S09.config-secrets`: `env`, `headers` and credential values are `SecretStr`, redacted in dumps unless a cipher is in context, round-trip through encrypted JSON, and never appear in persisted conversation state or state-update events. Unit: `tests/sdk/mcp/test_mcp_config_secrets.py`, `tests/sdk/conversation/test_mcp_secrets_serialization_leak.py`. Example: none. Real-LLM: none.
- `S09.stdio-server`: a `command`/`args` server is started as a subprocess and its tools are listed with their input schemas. Unit: `tests/sdk/mcp/test_create_mcp_tool.py::test_create_mcp_tools_stdio_server` (spawns `tests/sdk/mcp/stdio_test_server.py`). Example: none. Real-LLM: none.
- `S09.http-sse-server`: `url` servers connect over streamable HTTP or SSE (transport inferred from a `/sse` URL when omitted), tools from several servers carry `<server>_` prefixes, and calls return the server's result. Unit: `tests/sdk/mcp/test_create_mcp_tool.py` (`test_create_mcp_tools_http_server`, `test_create_mcp_tools_sse_server`, `test_create_mcp_tools_mixed_servers`, `test_create_mcp_tools_transport_inferred_from_url`, `test_execute_http_tool`, `test_execute_sse_tool`). Example: none. Real-LLM: none.
- `S09.static-auth`: `auth` strategies `none`, `bearer`, `api_key` (custom `header_name`), `basic` and `header` turn into the right HTTP headers. Unit: `tests/sdk/mcp/test_create_mcp_tool.py::test_mcp_auth_credentials_to_http_headers`. Example: none. Real-LLM: none.
- `S09.oauth`: `auth=MCPOAuthAuthCredential(strategy="oauth2", authentication=MCPOAuthAuthentication(...))` builds a FastMCP OAuth client with the given scopes, client id/secret or metadata URL and an optional token store or factory; an expired token is refreshed against the token endpoint discovered from server metadata, falling back to `<origin>/token`, and a valid token is sent without discovery. Unit: `tests/sdk/mcp/test_oauth.py`, `tests/sdk/mcp/test_create_mcp_tool.py` (`test_prepare_mcp_config_*oauth*`). Example: none. Real-LLM: none.
- `S09.enabled-flag`: `MCPServer(enabled=False)` keeps a server configured but never connects to it; if every server is disabled `create_mcp_tools` raises. Unit: `tests/sdk/mcp/test_create_mcp_tool.py` (`test_create_mcp_tools_skips_disabled_servers`, `test_create_mcp_tools_all_servers_disabled`). Example: none. Real-LLM: none.
- `S09.listing-timeout`: tool listing that exceeds `timeout` (30 s by default) raises `MCPTimeoutError` naming the servers and closes the client; an unreachable server raises. Unit: `tests/sdk/mcp/test_create_mcp_tool.py` (`test_create_mcp_tools_timeout_error_message`, `test_create_mcp_tools_connection_to_nonexistent_server`). Example: none. Real-LLM: none.
- `S09.session-reuse`: all calls go through one client connection (one subprocess for a stdio server), so what the server keeps per process persists across calls and tools, and closing the client releases the connection. What the server keeps per MCP session (counters, auth tokens keyed by session id) persists only on a handshake connection (`S09.protocol-negotiation`), where every call carries the same session id; on a `server/discover` connection there is no session and the server sees a different session id on every call. Unit: `tests/sdk/mcp/test_stateful_mcp.py`. Example: none. Real-LLM: none.
- `S09.protocol-negotiation`: `MCPClient` connects with FastMCP `mode="auto"`: it probes `server/discover` and uses the sessionless protocol when the server answers it (stdio and streamable HTTP to a current FastMCP server; `client.initialize_result` is `None`), and falls back to the `initialize` handshake when the server does not (`client.initialize_result` is set); SSE always uses the handshake. Unit: `tests/sdk/mcp/test_create_mcp_tool.py::test_create_mcp_tools_http_server` (`mode == "auto"`, `initialize_result is None`), `tests/sdk/mcp/test_stateful_mcp.py` (SSE keeps a session). Example: none. Real-LLM: none.
- `S09.config-var-expansion`: `${VAR}` and `${VAR:-default}` placeholders in `Agent.mcp_config` (and Claude Code plugin `.mcp.json`) are expanded from conversation secrets before the agent gets them. Unit: `tests/sdk/skills/test_mcp_config_expansion.py`, `tests/sdk/conversation/test_local_conversation_plugins.py::TestPluginMcpSecretsExpansion`. Example: none. Real-LLM: none.

## How to get to it (agent POV)

- `MCPServer`, `MCPOAuthAuthCredential`, `MCPOAuthAuthentication` import from `openhands.sdk.mcp`; the static credential classes (`MCPBearerAuthCredential`, `MCPApiKeyAuthCredential`, `MCPBasicAuthCredential`, `MCPHeaderAuthCredential`, `MCPNoneAuthCredential`) from `openhands.sdk.mcp.config`.
- Direct use: `with create_mcp_tools(mcp_config, timeout=30.0, mcp_oauth_token_storage=..., mcp_oauth_factory=...) as client: for tool in client.tools: ...` (`mcp.types.Tool`); `client.call_async_from_sync(client.call_tool, ...)` calls one over the open connection. `client.mode` and `client.initialize_result` show what was negotiated. Covers every sub-feature.
- `Agent.mcp_config` with `conversation.update_secrets({...})` / `Conversation(secrets=...)` feed `S09.config-var-expansion`.
- Plugins add servers through `.mcp.json` or `mcp.json` (S08).
- Env vars: none of its own.

## Driving it

Preconditions:
- `uv sync --dev` has run (provides `fastmcp` and `uvicorn`); `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.

Every server here is `programs/S09/mcp_server.py`, a small FastMCP server the programs start over stdio, streamable HTTP or SSE on a free local port (tools: `echo`, `add`, `getenv`, `reverse`, `counter`, `session`, `nested`, `kind_echo`, `fail`, `picture`, `structured`, `slow`, `headers`, `die`, `register_extra`, `remove_extra`, `register_late`; with `--payload-tools` also `resource` and `structured_only`, with `--shadow-terminal` `terminal` and `sibling_check`; options for OAuth endpoints, a slow or failing start, a transient 503, and an HTTP server without `server/discover`).

- **Secret placeholders in `mcp_config` (`S09.config-var-expansion`), blocked.** The former recipe proved the expansion through tool calls of the built-in agent, which was removed; no program here drives a conversation's `mcp_config` expansion yet. The plugin recipes in S08 cover the same expansion for a Claude Code `.mcp.json`.
- **Disabled servers (`S09.enabled-flag`).** `create_mcp_tools` with everything disabled or a disabled server beside an enabled one.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S09/client --arg timeout \
    --check all_disabled_error contains "All configured MCP servers are disabled: off" \
    --check mixed_enabled_names_sample len-eq 3
  ```
- **Listing timeout and unreachable servers (`S09.listing-timeout`).** A stdio server that sleeps 20 s before serving, listed with `timeout=2`, and a URL nothing listens on.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S09/client --arg timeout \
    --check slow_error contains "MCP tool listing timed out after 2 seconds" \
    --check slow_error contains "MCP servers configured: sleepy" --check slow_seconds lt 15 \
    --check unreachable_error eq "MCPError: MCP Connection Failure"
  ```
- **stdio, streamable HTTP and SSE together (`S09.stdio-server`, `S09.http-sse-server`).** One config with a stdio server, an HTTP server (`transport="http"`) and an SSE server given only a `/sse` URL.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S09/client --arg transports \
    --check has_prefixed eq '["local_echo", "web_echo", "stream_echo"]' --check unprefixed_echo eq false \
    --check echo.local contains "echo: local" --check echo.web contains "echo: web" \
    --check echo.stream contains "echo: stream" --check single_server_names_unprefixed eq true
  ```
- **Protocol negotiation, and what it changes (`S09.protocol-negotiation`, `S09.session-reuse`).** Four servers, one client each: stdio, streamable HTTP, streamable HTTP that answers `server/discover` with "Method not found" (`--handshake-only`), and SSE. On each: three `session` calls (the server reports the call's session id and that session's call count), then two `counter` calls.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S09/client --arg negotiation \
    --check stdio.mode eq auto --check stdio.has_initialize_result eq false \
    --check stdio.session_ids eq 3 --check stdio.calls_in_session eq '[1, 1, 1]' \
    --check stdio.process_counter eq '["count=1", "count=2"]' --check stdio.same_process eq true \
    --check http.mode eq auto --check http.has_initialize_result eq false \
    --check http.session_ids eq 3 --check http.calls_in_session eq '[1, 1, 1]' \
    --check http.process_counter eq '["count=1", "count=2"]' \
    --check http_handshake_only.mode eq auto --check http_handshake_only.has_initialize_result eq true \
    --check http_handshake_only.session_ids eq 1 --check http_handshake_only.calls_in_session eq '[1, 2, 3]' \
    --check sse.mode eq auto --check sse.has_initialize_result eq true \
    --check sse.session_ids eq 1 --check sse.calls_in_session eq '[1, 2, 3]' \
    --check sse.process_counter eq '["count=1", "count=2"]'
  ```
  The process counter advances on every connection; the per-session count advances only where the handshake made a session.
- **Static auth headers (`S09.static-auth`).** One HTTP server, five configs with `none`, `bearer`, `api_key` (`header_name="X-Api-Key"`), `basic` and `header` credentials; the server's `headers` tool reports what arrived.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S09/client --arg auth \
    --check none len-eq 0 --check bearer.authorization eq "Bearer bear-tok" \
    --check apikey.x-api-key eq key-1 --check basic.authorization eq "Basic YW5uOnB3" \
    --check custom.x-team eq blue
  ```
- **OAuth tokens and refresh (`S09.oauth`).** `MCPOAuthAuthCredential(strategy="oauth2", authentication=MCPOAuthAuthentication(type="oauth", client_id=...))` with a token store holding what a finished login leaves: a valid token; an expired token with the server advertising `/oauth/token` in `/.well-known/oauth-authorization-server`; an expired token with no metadata.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S09/client --arg oauth \
    --check valid.authorization eq "Bearer stored-access-token" --check valid.server_log len-eq 0 \
    --check expired.authorization eq "Bearer fresh-access-token" \
    --check expired.server_log eq '["metadata", "/oauth/token grant=refresh_token refresh=stored-refresh-token"]' \
    --check expired_no_metadata.authorization eq "Bearer fresh-access-token" \
    --check expired_no_metadata.server_log eq '["/token grant=refresh_token refresh=stored-refresh-token"]'
  ```
- **Interactive OAuth login (`S09.oauth`), blocked.** The first login (dynamic client registration and the browser consent screen) needs a browser and an OAuth-protected server account.
- **Config model and secrets (`S09.config-model`, `S09.config-secrets`).**
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S09/client --arg config \
    --check unknown_field_error eq true --check stdio_without_command_error eq true \
    --check http_without_url_error eq true --check auth_and_header_error eq true \
    --check coerce_external eq '["x"]' --check create_rejects_external contains "create_mcp_tools expects native MCP servers" \
    --check secret_in_plain_dump eq false --check secret_in_cipher_dump eq false --check cipher_roundtrip eq env-secret
  ```

## Gotchas

- Remote `http://` URLs are accepted in `MCPServer`; only Agent Plugins packages (S08) require `https` for non-loopback hosts.
- A bare `MCPOAuthAuthCredential(strategy="oauth2")` without a token store leaves the flow to FastMCP's interactive browser login; in a sandbox without a browser, pass `mcp_oauth_token_storage` or a pre-registered client through `MCPOAuthAuthentication`.
- Whether an MCP server keeps per-session state for the agent depends on what the client negotiated, not on the `transport` field: a streamable-HTTP or stdio server that answers `server/discover` gets a sessionless connection (a new session id per call, no standing notification stream), so a server that stores login or progress under the session id loses it between calls. Check `client.initialize_result is None` on the client `create_mcp_tools` returns.
