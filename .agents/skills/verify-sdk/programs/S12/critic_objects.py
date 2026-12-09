"""Inspect critic objects using a stored finish event and an empty history."""

import json
from pathlib import Path

from pydantic import SecretStr, ValidationError
from rich.console import Console
from sdk_verify import emit

from openhands.sdk.critic import (
    AgentFinishedCritic,
    APIBasedCritic,
    CriticBase,
    CriticResult,
    EmptyPatchCritic,
    IterativeRefinementConfig,
    PassCritic,
)
from openhands.sdk.critic.impl.api.chat_template import ChatTemplateRenderer
from openhands.sdk.critic.impl.api.taxonomy import categorize_features
from openhands.sdk.event import ActionEvent
from openhands.sdk.llm import MessageToolCall
from openhands.sdk.tool.builtins.finish import FinishAction


REPO = Path(__file__).resolve().parents[5]


def raises(fn) -> bool:
    try:
        fn()
        return False
    except (ValidationError, ValueError, TypeError):
        return True


def rendered(text) -> str:
    console = Console(width=200, record=True, file=open("/dev/null", "w"))
    console.print(text)
    return console.export_text()


finished = [
    ActionEvent(
        thought=[],
        action=FinishAction(message="Done."),
        tool_name="finish",
        tool_call_id="finish-1",
        tool_call=MessageToolCall(
            id="finish-1", name="finish", arguments="{}", origin="completion"
        ),
        llm_response_id="response-1",
    )
]
unfinished = []
patch = "diff --git a/f.txt b/f.txt\n+x\n"

# Probabilities as the critic service returns them, grouped the way
# APIBasedCritic.evaluate does it (display threshold 0.2, sorted).
categorized = categorize_features(
    {
        "success": 0.62,
        "loop_behavior": 0.3,
        "insufficient_testing": 0.8,
        "scope_creep": 0.1,
        "correction": 0.4,
        "infrastructure_external_issue": 0.3,
        "sentiment_positive": 0.2,
        "sentiment_neutral": 0.3,
        "sentiment_negative": 0.5,
    }
)
scored = CriticResult(
    score=0.62, message="ok", metadata={"categorized_features": categorized}
)
plain = CriticResult(score=0.2, message='{"success": 0.2, "loop_behavior": 0.7}')

api = APIBasedCritic(
    api_key="sk-critic",
    iterative_refinement=IterativeRefinementConfig(
        success_threshold=0.6, max_iterations=2
    ),
)
low_issue = CriticResult(
    score=0.9,
    message="",
    metadata={
        "categorized_features": {
            "agent_behavioral_issues": [{"name": "loop_behavior", "probability": 0.5}]
        }
    },
)
high_issue = CriticResult(
    score=0.9,
    message="",
    metadata={
        "categorized_features": {
            "agent_behavioral_issues": [{"name": "loop_behavior", "probability": 0.8}]
        }
    },
)


class AlwaysRetry(PassCritic):
    """A program's own policy: always one more round, with its own prompt."""

    def should_refine(self, critic_result: CriticResult) -> bool:  # noqa: ARG002
        return True

    def get_followup_prompt(
        self,
        critic_result: CriticResult,  # noqa: ARG002
        iteration: int,
    ) -> str:
        return f"Round {iteration}: try again."


def no_key_inference() -> str | None:
    try:
        APIBasedCritic(api_key="   ")._get_api_key_value()
        return None
    except ValueError as exc:
        return str(exc)


# Chat template (fixture copy of Qwen/Qwen3-4B-Instruct-2507's tokenizer_config.json)
fixture = (
    REPO / "tests/fixtures/tokenizers/qwen3-4b-instruct-2507-tokenizer_config.json"
)
renderer = ChatTemplateRenderer(
    chat_template=json.loads(fixture.read_text())["chat_template"]
)
tool = {
    "type": "function",
    "function": {
        "name": "terminal",
        "description": "Run",
        "parameters": {"type": "object", "properties": {}},
    },
}


emit(
    {
        "ok": True,
        # S12.critic-result
        "success_at_half": CriticResult(score=0.5, message=None).success,
        "success_below_half": CriticResult(score=0.49, message=None).success,
        "score_above_one_rejected": raises(
            lambda: CriticResult(score=1.1, message=None)
        ),
        "score_below_zero_rejected": raises(
            lambda: CriticResult(score=-0.1, message=None)
        ),
        # S12.critic-display
        "display_scored": rendered(scored.visualize),
        "display_plain": rendered(plain.visualize),
        # S12.rule-critics
        "pass": PassCritic().evaluate(finished).score,
        "empty_patch_none": EmptyPatchCritic().evaluate(finished, git_patch=None).score,
        "empty_patch_blank": EmptyPatchCritic()
        .evaluate(finished, git_patch="  \n")
        .score,
        "empty_patch_with_patch": EmptyPatchCritic()
        .evaluate(finished, git_patch=patch)
        .score,
        "finished_with_patch": AgentFinishedCritic()
        .evaluate(finished, git_patch=patch)
        .score,
        "finished_no_patch": AgentFinishedCritic()
        .evaluate(finished, git_patch="")
        .score,
        "unfinished_with_patch": AgentFinishedCritic()
        .evaluate(unfinished, git_patch=patch)
        .score,
        "critic_base_abstract": raises(lambda: CriticBase()),  # type: ignore[abstract]
        # S12.refinement-config
        "config_defaults": IterativeRefinementConfig().model_dump(),
        "threshold_above_one_rejected": raises(
            lambda: IterativeRefinementConfig(success_threshold=1.5)
        ),
        "threshold_below_zero_rejected": raises(
            lambda: IterativeRefinementConfig(success_threshold=-0.1)
        ),
        "zero_iterations_rejected": raises(
            lambda: IterativeRefinementConfig(max_iterations=0)
        ),
        # S12.custom-refine-policy
        "api_refines_low_score": api.should_refine(
            CriticResult(score=0.3, message=None)
        ),
        "api_stops_at_threshold": api.should_refine(
            CriticResult(score=0.6, message=None)
        ),
        "api_issue_below_threshold": api.should_refine(low_issue),
        "api_issue_above_threshold": api.should_refine(high_issue),
        "api_issue_threshold_default": api.issue_threshold,
        "no_config_never_refines": APIBasedCritic(api_key="k").should_refine(
            high_issue
        ),
        "subclass_refines": AlwaysRetry().should_refine(
            CriticResult(score=1.0, message=None)
        ),
        "subclass_prompt": AlwaysRetry().get_followup_prompt(
            CriticResult(score=1.0, message=None), 2
        ),
        # S12.api-followup-prompt
        "api_followup": api.get_followup_prompt(scored, 1),
        "base_followup": PassCritic().get_followup_prompt(plain, 3),
        # S12.api-key-handling
        "key_str_is_secret": isinstance(
            APIBasedCritic(api_key="sk-a").api_key, SecretStr
        ),
        "key_secretstr": APIBasedCritic(
            api_key=SecretStr("sk-b")
        ).api_key.get_secret_value(),
        "key_empty_is_none": APIBasedCritic(api_key="").api_key is None,
        "key_blank_is_none": APIBasedCritic(api_key="   ").api_key is None,
        "key_redacted_is_none": APIBasedCritic(api_key="**********").api_key is None,
        "no_key_inference_error": no_key_inference(),
        "repr_hides_key": "sk-critic" not in repr(api),
        "dump_hides_key": "sk-critic" not in json.dumps(api.model_dump(mode="json")),
        "expose_shows_key": APIBasedCritic(api_key="sk-x").model_dump(
            mode="json", context={"expose_secrets": True}
        )["api_key"],
        # S12.chat-template
        # the transformers rendering of a one-message conversation
        "template_user_exact": renderer.apply_chat_template(
            [{"role": "user", "content": "Hello!"}]
        )
        == "<|im_start|>user\nHello!<|im_end|>\n",
        "template_system_first": renderer.apply_chat_template(
            [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": "Hi"},
            ]
        ).startswith("<|im_start|>system\nBe brief."),
        "template_tools": "<tools>"
        in renderer.apply_chat_template(
            [{"role": "user", "content": "Hi"}], tools=[tool]
        )
        and '"name": "terminal"'
        in renderer.apply_chat_template(
            [{"role": "user", "content": "Hi"}], tools=[tool]
        ),
        "template_generation_prompt": renderer.apply_chat_template(
            [{"role": "user", "content": "Hi"}], add_generation_prompt=True
        ).endswith("<|im_start|>assistant\n"),
    }
)
