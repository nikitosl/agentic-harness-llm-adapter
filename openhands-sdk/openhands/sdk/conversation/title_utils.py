"""Utility functions for generating conversation titles."""

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from typing import Final

from openhands.sdk.event import MessageEvent
from openhands.sdk.event.base import Event
from openhands.sdk.llm import LLM, Message, TextContent
from openhands.sdk.llm.call_context import LLMCallContext
from openhands.sdk.logger import get_logger


logger = get_logger(__name__)


CONVERSATION_CONTENT_PLACEHOLDER: Final[str] = "{conversation_content}"
MAX_LENGTH_PLACEHOLDER: Final[str] = "{max_length}"


def extract_message_text(event: MessageEvent) -> str | None:
    """Extract plain-text content from a message event."""
    if not event.llm_message.content:
        return None

    text_parts = []
    for content in event.llm_message.content:
        if isinstance(content, TextContent):
            text_parts.append(content.text)

    return " ".join(text_parts).strip() or None


def extract_first_user_message(events: Sequence[Event]) -> str | None:
    """Extract the first user message from conversation events.

    Args:
        events: List of conversation events.

    Returns:
        The first user message text, or None if no user message is found.
    """
    for event in events:
        if isinstance(event, MessageEvent) and event.source == "user":
            if text := extract_message_text(event):
                return text

    return None


_REASONING_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_UNCLOSED_REASONING = re.compile(r"<think>.*", re.DOTALL | re.IGNORECASE)


def strip_reasoning_blocks(text: str) -> str:
    """Remove inline ``<think>`` reasoning from a model's text.

    Providers that do not split chain-of-thought into ``reasoning_content`` return it
    inline in ``content``. An unterminated block means the response was cut mid-thought,
    so everything from the opening tag on is reasoning too.
    """
    text = _REASONING_BLOCK.sub("", text)
    return _UNCLOSED_REASONING.sub("", text)


def _build_title_prompt(message: str, max_length: int, prompt: str | None) -> str:
    """Fill the caller's title prompt template, or build the default prompt."""
    template = (prompt or "").strip()
    if template:
        user_prompt = template.replace(
            CONVERSATION_CONTENT_PLACEHOLDER, message
        ).replace(MAX_LENGTH_PLACEHOLDER, str(max_length))
        if CONVERSATION_CONTENT_PLACEHOLDER not in template:
            user_prompt = f"{user_prompt}\n\nConversation content:\n{message}"
        return user_prompt
    return (
        f"Generate a title (maximum {max_length} characters) "
        f"for a conversation that starts with this message:\n\n"
        f"{message}"
    )


def generate_title_with_llm(
    message: str,
    llm: LLM,
    max_length: int = 50,
    *,
    call_context: LLMCallContext | None = None,
    on_error: Callable[[Exception], None] | None = None,
    prompt: str | None = None,
) -> str | None:
    """Generate a conversation title using LLM.

    Args:
        message: The first user message to generate title from.
        llm: The LLM to use for title generation.
        max_length: Maximum length of the generated title.
        on_error: Optional callback invoked with the exception when the LLM
            call fails. Title generation still falls back (returns None); the
            callback lets callers surface the otherwise-swallowed error.
        prompt: Optional user-message prompt override. The
            ``{conversation_content}`` and ``{max_length}`` placeholders are
            replaced when present. If the conversation placeholder is omitted,
            the message content is appended automatically.

    Returns:
        Generated title, or None if LLM fails or returns empty response.
    """
    user_prompt = _build_title_prompt(message, max_length, prompt)

    try:
        # Create messages for the LLM to generate a title
        messages = [
            Message(
                role="system",
                content=[
                    TextContent(
                        text=(
                            "You are a helpful assistant that generates concise, "
                            "descriptive titles for conversations with OpenHands. "
                            "OpenHands is a helpful AI agent that can interact "
                            "with a computer to solve tasks using bash terminal, "
                            "file editor, and browser. Given a user message, "
                            "generate a concise, "
                            "descriptive title for the conversation. Return only "
                            "the title, with no additional text, quotes, or "
                            "explanations."
                        )
                    )
                ],
            ),
            Message(
                role="user",
                content=[TextContent(text=user_prompt)],
            ),
        ]

        response = llm.generate(
            messages,
            store=False,
            call_context=call_context,
        )

        # Extract the title from the response
        if response.message.content and isinstance(
            response.message.content[0], TextContent
        ):
            title = strip_reasoning_blocks(response.message.content[0].text).strip()

            if not title:
                logger.warning(
                    "LLM returned only reasoning content for title generation"
                )
                return None

            # Ensure the title isn't too long
            if len(title) > max_length:
                title = (
                    title[: max_length - 3] + "..."
                    if max_length > 3
                    else title[:max_length]
                )

            return title
        else:
            logger.warning("LLM returned empty response for title generation")
            return None

    except Exception as e:
        logger.warning(f"Error generating conversation title with LLM: {e}")
        # Non-fatal (we fall back to truncation), but let callers surface the
        # otherwise-invisible LLM error to the UI (issue #16686).
        if on_error is not None:
            on_error(e)
        return None


def generate_fallback_title(message: str, max_length: int = 50) -> str:
    """Generate a fallback title by truncating the first user message.

    Args:
        message: The first user message.
        max_length: Maximum length of the title.

    Returns:
        A truncated title.
    """
    title = message.strip()
    if len(title) > max_length:
        title = (
            title[: max_length - 3] + "..." if max_length > 3 else title[:max_length]
        )
    return title


def generate_title_from_message(
    message: str,
    llm: LLM | None = None,
    max_length: int = 50,
    *,
    call_context: LLMCallContext | None = None,
    on_error: Callable[[Exception], None] | None = None,
    prompt: str | None = None,
) -> str:
    """Generate a title from an already-extracted user message."""
    # Skip the ACP sentinel LLM — it has no credentials and cannot be
    # called. Detected via ``usage_id`` so the real model name can still
    # appear in logs and serialized state.
    llm_to_use = None if llm and llm.usage_id == "acp-managed" else llm

    if llm_to_use:
        llm_title = generate_title_with_llm(
            message,
            llm_to_use,
            max_length,
            call_context=call_context,
            on_error=on_error,
            prompt=prompt,
        )
        if llm_title:
            return llm_title

    return generate_fallback_title(message, max_length)


def generate_conversation_title(
    events: Sequence[Event],
    llm: LLM | None = None,
    max_length: int = 50,
    *,
    call_context: LLMCallContext | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> str:
    """Generate a title for a conversation based on the first user message.

    This is the main utility function that orchestrates the title generation process:
    1. Extract the first user message from events
    2. Try to generate title using LLM
    3. Fall back to simple truncation if LLM fails

    Args:
        events: List of conversation events.
        llm: Optional LLM to use for title generation.
        max_length: Maximum length of the generated title.

    Returns:
        A generated title for the conversation.

    Raises:
        ValueError: If no user messages are found in the conversation events.
    """
    # Find the first user message in the events
    first_user_message = extract_first_user_message(events)

    if not first_user_message:
        raise ValueError("No user messages found in conversation events")

    return generate_title_from_message(
        first_user_message,
        llm,
        max_length,
        call_context=call_context,
        on_error=on_error,
    )


# ACP agents have no callable LLM of their own (their ``llm`` is a sentinel),
# so without a title LLM profile their conversation is named by a short,
# separate call of the same agent's CLI, on the same subscription login.
TITLE_CLI_TIMEOUT_SECONDS: Final[float] = 60.0
TITLE_CLI_MAX_WORDS: Final[int] = 3

TitleCLIRunner = Callable[[list[str], str, float], str]
"""Runs ``command`` with ``prompt`` on stdin within ``timeout`` seconds and
returns its stdout. Raises when the CLI is missing, fails or times out."""

_TITLE_CLI_COMMANDS: Final[dict[str, list[str]]] = {
    "claude": [
        "claude",
        "-p",
        "--model",
        "haiku",
        "--tools",
        "",
        "--no-session-persistence",
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--system-prompt",
        "You write concise conversation titles. Return only the title.",
    ],
    # A ChatGPT login rejects API-only models, so Codex keeps the account's
    # configured model and only lowers its reasoning effort.
    "codex": [
        "codex",
        "exec",
        "-c",
        'model_reasoning_effort="low"',
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "-",
    ],
}

# Where a CLI lives when it is installed without being put on PATH: the
# ChatGPT desktop app bundles Codex.
_CLI_BUNDLED_PATHS: Final[dict[str, tuple[str, ...]]] = {
    "codex": (
        "/Applications/ChatGPT.app/Contents/Resources/codex-cli/"
        "CodexCLI.app/Contents/MacOS/codex",
    ),
}

# Launch-command basename prefixes of each ACP server, by the CLI it wraps.
_ACP_SERVER_CLIS: Final[tuple[tuple[str, str], ...]] = (
    ("claude-agent-acp", "claude"),
    ("claude-code-acp", "claude"),
    ("codex-acp", "codex"),
)

_TITLE_INSTRUCTION: Final[str] = (
    "Return only the title, with no additional text, quotes, or explanations."
)
_TITLE_PREFIX = re.compile(r"^title\s*:\s*", re.IGNORECASE)
_TITLE_WRAPPING: Final[str] = "\"'`«»“”‘’*"


def acp_title_cli_command(acp_command: Sequence[str]) -> list[str] | None:
    """The one-shot CLI command that titles a conversation of this ACP server.

    ``claude-agent-acp`` / ``claude-code-acp`` map to ``claude -p`` on Haiku and
    ``codex-acp`` to ``codex exec`` at low reasoning effort. Each launch-command token
    is reduced to its basename without an ``@version`` pin, as in
    ``detect_acp_provider_by_command``. Any other server gives ``None``.
    """
    for token in acp_command:
        base = token.rsplit("/", 1)[-1].lower()
        at = base.rfind("@")
        if at > 0:
            base = base[:at]
        for prefix, cli in _ACP_SERVER_CLIS:
            if base.startswith(prefix):
                return list(_TITLE_CLI_COMMANDS[cli])
    return None


def _resolve_cli(name: str) -> str:
    """The CLI on PATH, else a known bundled copy, else the bare name."""
    found = shutil.which(name)
    if found:
        return found
    return next(
        (path for path in _CLI_BUNDLED_PATHS.get(name, ()) if os.access(path, os.X_OK)),
        name,
    )


def run_title_cli(command: list[str], prompt: str, timeout: float) -> str:
    """Run a title CLI once, in an empty directory, and return its stdout.

    ``CLAUDECODE`` is dropped from the environment: Claude Code refuses to
    start while it is set, and it leaks in when the server itself was
    started from a Claude Code session. Non-essential traffic (telemetry,
    update checks) is turned off so the one-shot call starts faster, and so
    is extended thinking: Haiku otherwise reasons for thousands of tokens
    (close to a minute) before a title or a few short replies.
    """
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    env["MAX_THINKING_TOKENS"] = "0"
    with tempfile.TemporaryDirectory(prefix="oh-title-") as cwd:
        result = subprocess.run(
            [_resolve_cli(command[0]), *command[1:]],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            env=env,
            check=False,
        )
    if result.returncode != 0:
        raise RuntimeError(
            f"{command[0]} exited with {result.returncode}: "
            f"{result.stderr.strip()[-500:]}"
        )
    return result.stdout


def _clean_cli_title(output: str) -> str | None:
    """First non-empty line of the CLI's answer, unwrapped, capped in words."""
    text = strip_reasoning_blocks(output)
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    line = _TITLE_PREFIX.sub("", line).strip().strip(_TITLE_WRAPPING).strip()
    words = line.split()[:TITLE_CLI_MAX_WORDS]
    return " ".join(words) or None


def generate_title_with_acp_cli(
    message: str,
    acp_command: Sequence[str],
    prompt: str | None = None,
    max_length: int = 50,
    *,
    run_cli: TitleCLIRunner = run_title_cli,
) -> str | None:
    """Title an ACP conversation with one call of the agent's own CLI.

    Returns ``None`` (no title) for an ACP server without a known CLI, or when
    the CLI is missing, fails, times out or answers nothing.
    """
    command = acp_title_cli_command(acp_command)
    if command is None:
        logger.info("No title CLI for ACP command %s", list(acp_command))
        return None
    cli_prompt = (
        f"{_build_title_prompt(message, max_length, prompt)}\n\n{_TITLE_INSTRUCTION}"
    )
    try:
        output = run_cli(command, cli_prompt, TITLE_CLI_TIMEOUT_SECONDS)
    except Exception as e:
        logger.warning(f"Title CLI {command[0]!r} failed: {e}")
        return None
    return _clean_cli_title(output)
