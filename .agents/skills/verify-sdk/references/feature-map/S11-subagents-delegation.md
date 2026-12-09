# Sub-agent discovery and stored delegation events

Local clients discover Markdown agent definitions at project and user scope. Saved delegation events remain readable after the built-in task executor was removed.

Source: `openhands-sdk/openhands/sdk/subagent/load.py`, `openhands-sdk/openhands/sdk/subagent/schema.py`, `openhands-tools/openhands/tools/delegate/definition.py`

Examples: none.

## Sub-features

- `S11.markdown-schema`: parses the name, description and prompt from Markdown with YAML frontmatter. Unit: `tests/sdk/subagent/test_subagent_schema.py`. Example: none. Real-LLM: none.
- `S11.file-discovery`: project and user definitions report their source and level. Unit: `tests/sdk/subagent/test_subagent_loader.py`, `tests/sdk/subagent/test_discover_agents.py`. Example: none. Real-LLM: none.
- `S11.file-precedence`: project definitions shadow user definitions with the same name. Unit: `tests/sdk/subagent/test_discover_agents.py::test_discover_agents_project_wins_over_user`. Example: none. Real-LLM: none.
- `S11.stored-delegation`: the SDK can deserialize actions and observations from historical delegate calls. Unit: `tests/tools/delegate/test_delegation.py`. Example: none. Real-LLM: none.

## How to get to it (agent POV)

Use `discover_agents(project_dir)` to read project and user definitions, or pass `include_user=False` for an isolated project listing.

## Driving it

- **Inspect a project definition (`S11.markdown-schema`, `S11.file-discovery`, `S11.file-precedence`).** Define a reviewer under the workspace and inspect its parsed prompt and source. For precedence, add a same-name definition under the isolated user's agent directory and enable user discovery.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S11/workspace_agents --check level eq project --check name eq reviewer
  ```
- **Read a historical event (`S11.stored-delegation`).** Load a serialized delegate action or observation from an existing conversation and inspect the original type and fields.

## Gotchas

Project and user scans support both `.agents/agents` and `.openhands/agents`. Discovery reads definitions without executing their prompts.
