"""Render the context block an ACP agent receives, the way a program inspects
what its `AgentContext` will send: a repo with an AGENTS.md baseline and Claude
and Gemini vendor files, a suffix, a secret and a fixed date, rendered for a
Claude and a GPT model; then the user-tier memory loader under
`OH_PERSISTENCE_DIR`. No model is called.
"""

from sdk_verify import emit, run_paths

from openhands.sdk.context.agent_context import AgentContext
from openhands.sdk.context.memory import load_memory
from openhands.sdk.context.prompts.presets import create_registry
from openhands.sdk.context.prompts.section import PromptContext, SecretInfo
from openhands.sdk.skills import load_project_skills


paths = run_paths()
repo = paths["workspace"] / "repo"
repo.mkdir(parents=True, exist_ok=True)
(repo / "AGENTS.md").write_text("# Project Guidelines\n\nRepo baseline\n")
(repo / "claude.md").write_text("Claude-Specific Instructions")
(repo / "gemini.md").write_text("Gemini-Specific Instructions")

context = AgentContext(
    skills=load_project_skills(repo),
    system_message_suffix="Follow conventions.",
    secrets={"DEPLOY_TOKEN": "dep-s06-value"},
    current_datetime="2025-01-01T00:00:00+00:00",
)
claude = context.get_system_message_suffix(llm_model="anthropic/claude-sonnet-4") or ""
gpt = context.get_system_message_suffix(llm_model="openai/gpt-4o") or ""

# Section order is fixed: the stable parts first, the date last.
order_text = (
    create_registry()
    .build(
        PromptContext(
            now="2025-01-01T00:00:00+00:00",
            custom_suffix="SUFFIX",
            secret_infos=(SecretInfo("DEPLOY_TOKEN"),),
        )
    )
    .dynamic
    or ""
)

user_memory = paths["openhands"] / "memory"
user_memory.mkdir(parents=True, exist_ok=True)
(user_memory / "MEMORY.md").write_text("- prefers ruff\n")
loaded = load_memory(paths["workspace"]) or ""
# The loaded memory rides on the context but must not be serialized with it.
with_memory = context.model_copy(update={"memory_context": loaded})

emit(
    {
        "ok": True,
        "baseline_in_prompt": "Repo baseline" in claude,
        "suffix_in_prompt": "Follow conventions." in claude,
        "secret_name_in_prompt": "DEPLOY_TOKEN" in claude,
        "secret_value_in_prompt": "dep-s06-value" in claude,
        "datetime_in_prompt": "2025-01-01" in claude,
        "claude_vendor_for_claude": "Claude-Specific" in claude,
        "gemini_vendor_for_claude": "Gemini-Specific" in claude,
        "claude_vendor_for_gpt": "Claude-Specific" in gpt,
        "datetime_last": order_text.rstrip().endswith("</CURRENT_DATETIME>"),
        "suffix_before_secrets": order_text.find("SUFFIX")
        < order_text.find("<CUSTOM_SECRETS>"),
        "memory_header_names_dir": loaded.startswith(
            f"# User memory ({user_memory / 'MEMORY.md'})"
        ),
        "memory_on_context": "prefers ruff" in (with_memory.memory_context or ""),
        "memory_in_context_dump": "prefers ruff" in with_memory.model_dump_json(),
    }
)
