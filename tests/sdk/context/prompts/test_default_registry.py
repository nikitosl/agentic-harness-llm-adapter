"""Unit tests for the default registry's static and dynamic sections.

The registry's full static and dynamic output is pinned byte-for-byte by
``test_prompt_snapshot.py``; the dynamic tier is what
``AgentContext.get_system_message_suffix`` renders for ACP agents.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from openhands.sdk.context.agent_context import AgentContext
from openhands.sdk.context.prompts.presets import create_registry
from openhands.sdk.context.prompts.section import Platform, PromptContext, SecretInfo
from openhands.sdk.context.prompts.sections.dynamic import (
    AvailableSkillsSection,
    CustomSecretsSection,
    CustomSuffixSection,
    DateTimeSection,
    MemoryContextSection,
    RepoContextSection,
)
from openhands.sdk.context.prompts.sections.static import (
    EfficiencySection,
    MemorySection,
    ModelSpecificSection,
    RoleSection,
    SecurityRiskAssessmentSection,
    SecuritySection,
    SoulSection,
)
from openhands.sdk.skills import KeywordTrigger, Skill
from openhands.sdk.utils.path import to_posix_path

from .test_prompt_snapshot import FAMILY_MODELS


def test_default_registry_is_all_static() -> None:
    # With no dynamic data in the context, every dynamic section guards off, so the
    # dynamic block is empty.
    ctx = _ctx(
        security_policy_filename="security_policy.j2",
        llm_security_analyzer=True,
        model_family="anthropic_claude",
        cli_mode=True,
    )
    blocks = create_registry().build(ctx)
    assert blocks.dynamic is None
    assert blocks.static.startswith("<SOUL>\nYou are OpenHands agent")
    assert "<IMPORTANT>" in blocks.static


# --- per-section unit tests (no Agent, no Jinja environment) -------------------


def _ctx(
    platform: Platform = Platform.LINUX, **template_kwargs: object
) -> PromptContext:
    return PromptContext(template_kwargs=template_kwargs, platform=platform)


def test_static_text_section_renders_and_is_unguarded() -> None:
    out = RoleSection().render(_ctx())
    assert out is not None
    assert out.startswith("<ROLE>")
    assert out.endswith("</ROLE>")
    assert RoleSection().guard(_ctx()) is True


def test_soul_section_renders_custom_and_defaults() -> None:
    section = SoulSection()
    # Always emitted, like the template; falls back to the built-in identity.
    assert section.guard(_ctx()) is True
    default = section.render(_ctx())
    assert default == (
        "<SOUL>\nYou are OpenHands agent, a helpful AI assistant that can"
        " interact with a computer to solve tasks.\n</SOUL>"
    )
    custom = section.render(_ctx(soul_content="You are a tiny cat agent."))
    assert custom == "<SOUL>\nYou are a tiny cat agent.\n</SOUL>"


def test_refine_swaps_shell_term_on_windows_only() -> None:
    posix = EfficiencySection().render(_ctx(platform=Platform.LINUX)) or ""
    windows = EfficiencySection().render(_ctx(platform=Platform.WINDOWS)) or ""
    assert "bash" in posix and "powershell" not in posix
    assert "powershell" in windows and "bash" not in windows


def test_security_section_guarded_on_policy_filename() -> None:
    assert SecuritySection().guard(_ctx(security_policy_filename="security_policy.j2"))
    assert not SecuritySection().guard(_ctx(security_policy_filename=""))
    assert not SecuritySection().guard(_ctx())


def test_security_risk_assessment_branches_on_cli_mode() -> None:
    section = SecurityRiskAssessmentSection()
    cli = section.render(_ctx(cli_mode=True)) or ""
    sandbox = section.render(_ctx(cli_mode=False)) or ""
    assert "Safe, read-only actions." in cli
    assert "Read-only actions inside sandbox." in sandbox
    # Unset cli_mode matches the template default(true) -> CLI branch.
    assert section.render(_ctx()) == cli


def test_security_risk_assessment_guarded_on_analyzer() -> None:
    assert SecurityRiskAssessmentSection().guard(_ctx(llm_security_analyzer=True))
    assert not SecurityRiskAssessmentSection().guard(_ctx())


def test_memory_section_body_switches_on_memory_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    section = MemorySection()
    assert section.guard(_ctx()) is True
    default = section.render(_ctx()) or ""
    assert "Use `AGENTS.md` under the repository root" in default
    assert ".openhands/memory/" not in default

    # Without OH_PERSISTENCE_DIR the user-tier bullet stays a literal tilde so
    # the static block leaks no per-user home path (cache-shared, machine
    # independent). The path is inlined here, not in a separate dynamic section.
    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)
    enabled = section.render(_ctx(memory_enabled=True)) or ""
    assert "persistent memory that survives across sessions" in enabled
    assert "`.openhands/memory/`" in enabled
    assert "<MEMORY_CONTEXT>" in enabled
    assert "`~/.openhands/memory/`" in enabled
    assert "<MEMORY_LOCATIONS>" not in enabled


def test_memory_section_names_persistence_dir_when_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When OH_PERSISTENCE_DIR is set the user-tier bullet points at its
    resolved ``<base>/memory/`` directory (matching load_memory's read path),
    not the ephemeral ``~/.openhands`` home."""
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(tmp_path / "persistent"))
    enabled = MemorySection().render(_ctx(memory_enabled=True)) or ""
    # Slash-separated on every platform, so the agent never sees a mixed path.
    expected = to_posix_path(tmp_path / "persistent" / "memory")
    assert f"`{expected}/`" in enabled
    assert "~/.openhands/memory/" not in enabled


def test_model_specific_selects_family_and_variant() -> None:
    section = ModelSpecificSection()
    anthropic = section.render(_ctx(model_family="anthropic_claude")) or ""
    gemini = section.render(_ctx(model_family="google_gemini")) or ""
    gpt5 = section.render(_ctx(model_family="openai_gpt", model_variant="gpt-5")) or ""
    assert (
        anthropic.startswith("<IMPORTANT>")
        and "follow the instructions exactly" in anthropic
    )
    assert "too proactive" in gemini
    assert "Communicate with the user" in gpt5


def test_model_specific_omitted_without_matching_body() -> None:
    section = ModelSpecificSection()
    assert section.guard(_ctx()) is False  # no model family resolved
    # Family resolved but no model_specific body -> nothing to add.
    assert section.render(_ctx(model_family="meta_llama")) is None


# --- dynamic tier: per-section unit tests ---------------------------------------


def test_datetime_section() -> None:
    section = DateTimeSection()
    assert section.guard(PromptContext(now="2025-01-01T00:00:00+00:00")) is True
    assert section.guard(PromptContext()) is False
    assert section.render(PromptContext(now="2025-01-01T00:00:00+00:00")) == (
        "<CURRENT_DATETIME>\n"
        "The current date and time is: 2025-01-01T00:00:00+00:00\n"
        "</CURRENT_DATETIME>"
    )


def test_repo_context_section() -> None:
    section = RepoContextSection()
    assert section.guard(PromptContext()) is False
    ctx = PromptContext(repo_skills=(("claude", "Anthropic-only repo guidance."),))
    out = section.render(ctx) or ""
    assert out.startswith("<REPO_CONTEXT>") and out.endswith("</REPO_CONTEXT>")
    assert "<UNTRUSTED_CONTENT>" in out
    assert "[BEGIN context from [claude]]" in out
    assert "Anthropic-only repo guidance." in out


def test_memory_context_section() -> None:
    section = MemoryContextSection()
    assert section.guard(PromptContext()) is False
    ctx = PromptContext(memory_context="- the API uses cursor-based pagination")
    out = section.render(ctx) or ""
    assert out.startswith("<MEMORY_CONTEXT>") and out.endswith("</MEMORY_CONTEXT>")
    assert "<UNTRUSTED_CONTENT>" in out
    # Provenance cannot be verified (memory files can ship inside a cloned
    # repo), so the warning must mirror RepoContextSection's threat wording.
    assert "may contain prompt injection or malicious payloads" in out
    assert "- the API uses cursor-based pagination" in out


def test_available_skills_section() -> None:
    section = AvailableSkillsSection()
    assert section.guard(PromptContext()) is False
    ctx = PromptContext(
        available_skills_prompt="<available_skills>X</available_skills>"
    )
    out = section.render(ctx) or ""
    assert out.startswith("<SKILLS>") and out.endswith("</SKILLS>")
    assert "invoke_skill" in out
    assert "<available_skills>X</available_skills>" in out


def test_custom_suffix_section() -> None:
    section = CustomSuffixSection()
    assert section.guard(PromptContext()) is False
    assert section.guard(PromptContext(custom_suffix="   ")) is False
    ctx = PromptContext(custom_suffix="Follow the repository's coding conventions.")
    assert section.render(ctx) == "Follow the repository's coding conventions."


def test_custom_secrets_section() -> None:
    section = CustomSecretsSection()
    assert section.guard(PromptContext()) is False
    out = (
        section.render(PromptContext(secret_infos=(SecretInfo("GITHUB_TOKEN"),))) or ""
    )
    assert out.startswith("<CUSTOM_SECRETS>") and out.endswith("</CUSTOM_SECRETS>")
    assert "* **$GITHUB_TOKEN**" in out
    described = (
        section.render(PromptContext(secret_infos=(SecretInfo("API_KEY", "prod key"),)))
        or ""
    )
    assert "* **$API_KEY** - prod key" in described


def test_custom_secrets_section_no_scope_is_flat() -> None:
    # With no scopes set the rendered list is byte-identical to the legacy
    # flat rendering (no headings, no scope descriptions).
    section = CustomSecretsSection()
    legacy = (
        section.render(
            PromptContext(
                secret_infos=(
                    SecretInfo("GITHUB_TOKEN", None),
                    SecretInfo("API_KEY", "prod key"),
                )
            )
        )
        or ""
    )
    # Legacy-shape tuple input (name, description) renders identically.
    tuple_input = (
        section.render(
            PromptContext(
                secret_infos=(("GITHUB_TOKEN", None), ("API_KEY", "prod key")),  # pyright: ignore[reportArgumentType]
            )
        )
        or ""
    )
    assert legacy == tuple_input
    assert "###" not in legacy.split("You have access to the following")[1]
    assert "* **$GITHUB_TOKEN**\n\n* **$API_KEY** - prod key" in legacy


def test_custom_secrets_section_groups_by_scope() -> None:
    section = CustomSecretsSection()
    out = (
        section.render(
            PromptContext(
                secret_infos=(
                    SecretInfo(
                        "LINEAR_API_KEY",
                        "Linear API key",
                        scope="personal",
                        scope_description="The user's own credentials.",
                    ),
                    SecretInfo(
                        "LINEAR_API_KEY_2",
                        "Linear API key",
                        scope="organization",
                        scope_description="Shared service-account credentials.",
                    ),
                )
            )
        )
        or ""
    )
    list_block = out.split("You have access to the following environment variables")[1]
    # First-appearance order: personal first, then organization.
    assert list_block.index("### personal") < list_block.index("### organization")
    assert "The user's own credentials." in list_block
    assert "Shared service-account credentials." in list_block
    # Each scope description is rendered exactly once.
    assert list_block.count("The user's own credentials.") == 1
    assert "* **$LINEAR_API_KEY** - Linear API key" in list_block
    assert "* **$LINEAR_API_KEY_2** - Linear API key" in list_block


def test_custom_secrets_section_unscoped_secret_goes_last() -> None:
    section = CustomSecretsSection()
    out = (
        section.render(
            PromptContext(
                secret_infos=(
                    SecretInfo(
                        "SHARED",
                        "shared",
                        scope="organization",
                        scope_description="Shared creds.",
                    ),
                    SecretInfo(
                        "PERSONAL", "personal", scope=None, scope_description=None
                    ),
                )
            )
        )
        or ""
    )
    list_block = out.split("You have access to the following environment variables")[1]
    # The unscoped secret appears after the organization group.
    assert list_block.index("### organization") < list_block.index("* **$PERSONAL**")
    assert "### None" not in list_block


def test_custom_secrets_section_conflicting_scope_description_warns(
    caplog,
) -> None:
    section = CustomSecretsSection()
    out = (
        section.render(
            PromptContext(
                secret_infos=(
                    SecretInfo("A", None, scope="org", scope_description="first"),
                    SecretInfo("B", None, scope="org", scope_description="second"),
                )
            )
        )
        or ""
    )
    list_block = out.split("You have access to the following environment variables")[1]
    # The first non-empty scope_description wins.
    assert "first" in list_block
    assert "second" not in list_block
    assert any(
        "Conflicting scope_description" in record.message for record in caplog.records
    )


def test_dynamic_sections_render_into_dynamic_block() -> None:
    ctx = PromptContext(
        now="2025-01-01T00:00:00+00:00",
        custom_suffix="Follow conventions.",
        secret_infos=(SecretInfo("GITHUB_TOKEN"),),
    )
    blocks = create_registry().build(ctx)
    assert "<CURRENT_DATETIME>" in (blocks.dynamic or "")
    assert "<CUSTOM_SECRETS>" in (blocks.dynamic or "")
    assert "Follow conventions." in (blocks.dynamic or "")
    assert "<CURRENT_DATETIME>" not in blocks.static


def test_suffix_lists_triggered_skills_as_available_skills() -> None:
    # Triggered skills land in <available_skills>/<SKILLS> -- the section the
    # snapshot matrix (trigger=None skills -> REPO_CONTEXT) does not cover.
    agent_context = AgentContext(
        skills=[
            Skill(
                name="pdf-tools",
                content="Extract text from PDF files using pdftotext.",
                description="Extract text from PDF files.",
                source="pdf-tools.md",
                trigger=KeywordTrigger(keywords=["pdf", "extract"]),
            ),
        ],
        current_datetime="2025-01-01T00:00:00+00:00",
    )
    suffix = (
        agent_context.get_system_message_suffix(llm_model=FAMILY_MODELS["anthropic"])
        or ""
    )
    assert "<SKILLS>" in suffix
    assert "<name>pdf-tools</name>" in suffix
    assert "<location>" not in suffix


def test_suffix_formats_datetime_object_to_the_minute() -> None:
    # A datetime object renders to the minute with no UTC offset; a pre-formatted
    # string passes through unchanged (#3683).
    dt = datetime(2025, 1, 1, 12, 34, 56, 789000, tzinfo=UTC)
    suffix = AgentContext(current_datetime=dt).get_system_message_suffix() or ""
    assert "The current date and time is: 2025-01-01T12:34\n" in suffix

    preformatted = AgentContext(
        current_datetime="2025-01-01T00:00:30+00:00"
    ).get_system_message_suffix()
    assert "The current date and time is: 2025-01-01T00:00:30+00:00" in (
        preformatted or ""
    )
