"""Session summary used when a conversation's task moves to another agent.

The summary comes from cli-continues, which reads the ACP agent's own session
store (Claude Code, Codex, OpenCode) and writes a markdown handoff: recent
conversation, tool activity, modified files and decisions. The fork is pinned
to a commit because upstream does not read OpenCode 2.4 sessions.
"""

import subprocess
import tempfile
from pathlib import Path

from openhands.sdk.errors import NotFound, NotSupported, UpstreamFailed, UpstreamTimeout


CLI_CONTINUES_PACKAGE = (
    "github:nikitosl/cli-continues#b03bb732b86d20724609fe1d4c5b565bb4fce79f"
)
# The first run downloads and builds the package before reading the session.
CLI_CONTINUES_TIMEOUT_SECONDS = 120
SUPPORTED_ACP_SERVERS = frozenset({"claude-code", "codex", "opencode"})
CUSTOM_ACP_AGENT_NAMES = {
    "claude-code": "claude-code",
    "codex": "codex",
    "opencode": "opencode",
    "@agentclientprotocol/claude-agent-acp": "claude-code",
    "@agentclientprotocol/codex-acp": "codex",
}


def resolve_acp_server(acp_server: str | None, agent_state: dict) -> str | None:
    """Resolve the native CLI behind a configured custom ACP profile."""
    if acp_server != "custom":
        return acp_server
    agent_name = agent_state.get("acp_agent_name")
    if not isinstance(agent_name, str):
        return None
    return CUSTOM_ACP_AGENT_NAMES.get(agent_name.strip().casefold())


def build_agent_handoff(acp_server: str | None, agent_state: dict) -> str:
    """Markdown summary of the conversation's ACP session.

    The session id works as a bearer credential for ``session/load``, so it
    never appears in errors or logs.
    """
    if acp_server not in SUPPORTED_ACP_SERVERS:
        raise NotSupported("No session summary for this agent.")
    session_id = agent_state.get("acp_session_id")
    if not session_id:
        raise NotFound("The conversation has no agent session yet.")

    with tempfile.TemporaryDirectory(prefix="agent-handoff-") as tmp:
        output = Path(tmp) / "handoff.md"
        try:
            result = subprocess.run(
                [
                    "npx",
                    "-y",
                    CLI_CONTINUES_PACKAGE,
                    "inspect",
                    session_id,
                    "--preset",
                    "standard",
                    "--write-md",
                    str(output),
                ],
                cwd=agent_state.get("acp_session_cwd") or None,
                capture_output=True,
                text=True,
                timeout=CLI_CONTINUES_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise UpstreamTimeout("The session summary took too long.") from None
        except OSError:
            raise UpstreamFailed("The session summary tool could not start.") from None
        if result.returncode != 0 or not output.exists():
            raise UpstreamFailed("The session summary tool failed.")
        return output.read_text(encoding="utf-8").replace(session_id, "[redacted]")
