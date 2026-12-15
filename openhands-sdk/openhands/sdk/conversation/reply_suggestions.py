"""Quick replies to an agent message that waits for the person's decision.

One call of the ACP agent's own CLI, like titling (see ``title_utils``), reads
the agent's last message and, when it asks the person something, proposes a
few short answers for the UI to offer as buttons.
"""

import json
import re
from collections.abc import Sequence
from typing import Final

from pydantic import BaseModel, ValidationError

from openhands.sdk.conversation.title_utils import (
    TITLE_CLI_TIMEOUT_SECONDS,
    TitleCLIRunner,
    acp_title_cli_command,
    run_title_cli,
    strip_reasoning_blocks,
)
from openhands.sdk.logger import get_logger


logger = get_logger(__name__)

MAX_REPLY_SUGGESTIONS: Final[int] = 4
MAX_REPLY_LENGTH: Final[int] = 80

_SYSTEM_PROMPT: Final[str] = (
    "You suggest the person's short replies to an AI agent's message. "
    "Return only a JSON array."
)

_PROMPT: Final[str] = """\
Below is the last message an AI coding agent wrote to the person it works for,
and the person's last request to the agent.

If the message waits for the person's decision or answer (a question, a request
to approve, to choose, or to write a given word) or offers optional next steps,
suggest 2-4 short replies the person would most likely send, in the language
of the message. Base them on what the agent actually offered and on what the
person asked for. If the message ends with a list of options for the person,
they are usually good: prefer them and copy each one you use word for word.
You may still skip some of them or add replies of your own.
Each reply leads to a different outcome (for example: agree, agree with
changes, decline); never offer synonyms of the same answer, and only
one reply stops here. Make each reply understandable on its
own, as an instruction to the agent, not a bare word: "Check every day", not
"Daily". Write each reply as the person would type it in a chat, starting with
a capital letter. Put the most likely reply first, and always end with a reply
that stops here, such as "Nothing for now" or "Let's do it later". Each reply is
an object {{"text": ..., "send": ...}}; mark the reply that stops here with
"stop": true. "send" is true when the text is a complete answer, and false when
the person would go on typing details after it (then end the text with ": ").

If the message neither waits for the person nor offers next steps, return [].

Return only the JSON array, with no other text.

The person's last request:
{request}

The agent's message:
{message}"""

_JSON_ARRAY = re.compile(r"\[.*\]", re.DOTALL)
_CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)


class ReplySuggestion(BaseModel):
    """A reply the person can send with one click."""

    text: str
    # False: the UI puts the text into the composer for the person to finish.
    send: bool = True


def acp_reply_cli_command(acp_command: Sequence[str]) -> list[str] | None:
    """The titling CLI command of this ACP server, with the reply role.

    Claude answers on Sonnet: Haiku, fine for a title, mixes up languages and
    rewrites the agent's own options into worse ones.
    """
    command = acp_title_cli_command(acp_command)
    if command is not None and "--system-prompt" in command:
        command[command.index("--system-prompt") + 1] = _SYSTEM_PROMPT
    if command is not None and "--model" in command:
        command[command.index("--model") + 1] = "sonnet"
    return command


def parse_reply_suggestions(
    output: str, stop_text: str = "Nothing for now"
) -> list[ReplySuggestion]:
    """The replies in the model's answer; none when it holds no valid array.

    The reply that stops here goes last; ``stop_text`` stands in for it when
    the model forgot it.
    """
    match = _JSON_ARRAY.search(strip_reasoning_blocks(output))
    if match is None:
        return []
    try:
        items = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(items, list):
        return []
    replies: list[ReplySuggestion] = []
    stop: ReplySuggestion | None = None
    for item in items:
        try:
            reply = ReplySuggestion.model_validate(item)
        except ValidationError:
            continue
        if not reply.text.strip() or len(reply.text) > MAX_REPLY_LENGTH:
            continue
        if isinstance(item, dict) and item.get("stop") is True:
            stop = stop or reply
        else:
            replies.append(reply)
    if not replies:
        return []
    return [
        *replies[: MAX_REPLY_SUGGESTIONS - 1],
        stop or ReplySuggestion(text=stop_text),
    ]


def generate_reply_suggestions_with_acp_cli(
    message: str,
    acp_command: Sequence[str],
    *,
    request: str | None = None,
    run_cli: TitleCLIRunner = run_title_cli,
) -> list[ReplySuggestion]:
    """Replies to ``message``, the answer to ``request``, from one CLI call.

    Gives none for an ACP server without a known CLI, or when the CLI is
    missing, fails, times out or answers nothing usable.
    """
    command = acp_reply_cli_command(acp_command)
    if command is None:
        return []
    try:
        output = run_cli(
            command,
            _PROMPT.format(message=message, request=request or "(unknown)"),
            TITLE_CLI_TIMEOUT_SECONDS,
        )
    except Exception as e:
        logger.warning(f"Reply suggestions CLI {command[0]!r} failed: {e}")
        return []
    stop_text = (
        "Пока ничего не делать" if _CYRILLIC.search(message) else "Nothing for now"
    )
    return parse_reply_suggestions(output, stop_text)
