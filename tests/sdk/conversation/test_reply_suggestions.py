"""Tests for quick replies to an agent message that waits for the person."""

import pytest

from openhands.sdk.conversation.reply_suggestions import (
    ReplySuggestion,
    generate_reply_suggestions_with_acp_cli,
)


CLAUDE_ACP = ["npx", "-y", "@agentclientprotocol/claude-agent-acp"]


def _generate(output: str, message: str = "Делать по этой схеме?"):
    return generate_reply_suggestions_with_acp_cli(
        message, CLAUDE_ACP, run_cli=lambda *_: output
    )


def test_a_question_gets_the_replies_the_model_wrote():
    output = (
        '[{"text": "Делай", "send": true},'
        ' {"text": "Нет, есть уточнения: ", "send": false}]'
    )

    assert _generate(output) == [
        ReplySuggestion(text="Делай", send=True),
        ReplySuggestion(text="Нет, есть уточнения: ", send=False),
    ]


def test_replies_are_found_inside_a_code_fence():
    output = '```json\n[{"text": "Согласовано", "send": true}]\n```'

    assert _generate(output) == [ReplySuggestion(text="Согласовано", send=True)]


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
        "Вариант 3",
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
        "always end with a reply that stops",
    ):
        assert phrase in " ".join(prompts[0].split())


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
