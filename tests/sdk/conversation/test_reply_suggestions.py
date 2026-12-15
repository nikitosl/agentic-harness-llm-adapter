"""Tests for quick replies to an agent message that waits for the person."""

import pytest

from openhands.sdk.conversation.reply_suggestions import (
    ReplySuggestion,
    generate_reply_suggestions_with_acp_cli,
)
from openhands.sdk.conversation.title_utils import acp_title_cli_command


CLAUDE_ACP = ["npx", "-y", "@agentclientprotocol/claude-agent-acp"]


def _generate(output: str, message: str = "Делать по этой схеме?"):
    return generate_reply_suggestions_with_acp_cli(
        message, CLAUDE_ACP, run_cli=lambda *_: output
    )


def test_a_question_gets_the_replies_the_model_wrote():
    output = (
        '[{"text": "Пока не нужно", "send": true, "stop": true},'
        ' {"text": "Делай", "send": true},'
        ' {"text": "Нет, есть уточнения: ", "send": false}]'
    )

    assert _generate(output) == [
        ReplySuggestion(text="Делай", send=True),
        ReplySuggestion(text="Нет, есть уточнения: ", send=False),
        ReplySuggestion(text="Пока не нужно", send=True),
    ]


def test_a_way_to_stop_is_added_when_the_model_forgot_it():
    output = '[{"text": "Проверяй каждый день", "send": true}]'

    assert _generate(output) == [
        ReplySuggestion(text="Проверяй каждый день"),
        ReplySuggestion(text="Пока ничего не делать"),
    ]


def test_the_added_way_to_stop_follows_the_message_language():
    replies = generate_reply_suggestions_with_acp_cli(
        "Shall I open a PR?",
        CLAUDE_ACP,
        run_cli=lambda *_: '[{"text": "Open it", "send": true}]',
    )

    assert replies[-1] == ReplySuggestion(text="Nothing for now")


def test_replies_are_found_inside_a_code_fence():
    output = '```json\n[{"text": "Согласовано", "send": true}]\n```'

    assert _generate(output)[0] == ReplySuggestion(text="Согласовано", send=True)


@pytest.mark.parametrize("output", ["[]", "", "no idea", '{"text": "x"}', "[1, 2]"])
def test_no_replies_when_the_model_gives_none(output):
    assert _generate(output) == []


def test_at_most_four_replies_without_blank_ones():
    items = ", ".join(f'{{"text": "Вариант {i}", "send": true}}' for i in range(6))
    output = f'[{{"text": "  ", "send": true}}, {items}]'

    assert [r.text for r in _generate(output)] == [
        "Вариант 0",
        "Вариант 1",
        "Вариант 2",
        "Пока ничего не делать",
    ]


def test_the_prompt_carries_the_agent_message_and_the_claude_reply_role():
    calls: list[tuple[list[str], str]] = []

    def cli(command: list[str], prompt: str, timeout: float) -> str:
        calls.append((command, prompt))
        return "[]"

    generate_reply_suggestions_with_acp_cli(
        "Если макет устраивает, напишите «согласовано».", CLAUDE_ACP, run_cli=cli
    )

    [(command, prompt)] = calls
    assert command[:2] == ["claude", "-p"]
    system_prompt = command[command.index("--system-prompt") + 1]
    assert "title" not in system_prompt.lower()
    assert "Если макет устраивает, напишите «согласовано»." in prompt


def test_the_prompt_carries_the_persons_request():
    prompts: list[str] = []

    def cli(command: list[str], prompt: str, timeout: float) -> str:
        prompts.append(prompt)
        return "[]"

    generate_reply_suggestions_with_acp_cli(
        "Могу проверять цели каждый день. Напиши, как часто проверять.",
        CLAUDE_ACP,
        request="Мониторь эти 2 цели",
        run_cli=cli,
    )

    assert "Мониторь эти 2 цели" in prompts[0]


def test_the_prompt_asks_for_actions_on_the_offer_and_a_way_to_stop():
    prompts: list[str] = []

    def cli(command: list[str], prompt: str, timeout: float) -> str:
        prompts.append(prompt)
        return "[]"

    generate_reply_suggestions_with_acp_cli("Делать?", CLAUDE_ACP, run_cli=cli)

    for phrase in (
        "what the agent actually offered",
        "understandable on its own",
        "not a bare word",
        "offers optional next steps",
        '"stop": true',
    ):
        assert phrase in " ".join(prompts[0].split())


def test_claude_replies_come_from_sonnet_while_titles_stay_on_haiku():
    commands: list[list[str]] = []

    def cli(command: list[str], prompt: str, timeout: float) -> str:
        commands.append(command)
        return "[]"

    generate_reply_suggestions_with_acp_cli("Делать?", CLAUDE_ACP, run_cli=cli)

    [command] = commands
    assert command[command.index("--model") + 1] == "sonnet"
    title_command = acp_title_cli_command(CLAUDE_ACP)
    assert title_command is not None
    assert title_command[title_command.index("--model") + 1] == "haiku"


def test_the_prompt_prefers_the_options_the_agent_listed():
    prompts: list[str] = []

    def cli(command: list[str], prompt: str, timeout: float) -> str:
        prompts.append(prompt)
        return "[]"

    generate_reply_suggestions_with_acp_cli("Делать?", CLAUDE_ACP, run_cli=cli)

    prompt = " ".join(prompts[0].split())
    assert "ends with a list of options" in prompt
    assert "copy each one you use word for word" in prompt
    assert "skip some of them or add replies of your own" in prompt


def test_no_cli_call_for_an_unknown_acp_server():
    def cli(*_):
        raise AssertionError("must not run")

    assert (
        generate_reply_suggestions_with_acp_cli("Делать?", ["my-acp"], run_cli=cli)
        == []
    )


def test_a_failing_cli_gives_no_replies():
    def cli(*_):
        raise RuntimeError("claude exited with 1")

    assert (
        generate_reply_suggestions_with_acp_cli("Делать?", CLAUDE_ACP, run_cli=cli)
        == []
    )
