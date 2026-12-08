# Local and remote workspaces

A workspace is where an agent's commands and files live, and the SDK object a program hands to `Conversation(workspace=...)`. `LocalWorkspace(working_dir=...)` (or a plain path, or `Workspace(working_dir=...)`) runs everything in-process on the host: `execute_command`, `file_upload` and `file_download` (local copies), `git_changes` and `git_diff`, with `pause()`/`resume()` as no-ops. `RemoteWorkspace(host=..., api_key=...)` (or `Workspace(host=...)`) talks to a running agent server over HTTP: it starts a bash command and polls its output events, moves files, reads git state, checks `alive`, and fetches LLM settings, secrets, MCP config and skills from the server; `AsyncRemoteWorkspace` is the async twin. This fork has no sandbox backends (the `openhands-workspace` package with its Docker, API-remote, Cloud, Apptainer and agent-sandbox workspaces was removed): a remote workspace points at an agent server that is already running. Every workspace can POST a completion callback on exit when `AUTOMATION_CALLBACK_URL` is set.

Source: `openhands-sdk/openhands/sdk/workspace/`

Needs: `llm` (examples), `git` (git_changes / git_diff)

Examples: `examples/02_remote_agent_server/01_convo_with_local_agent_server.py`, `examples/02_remote_agent_server/13_workspace_get_llm.py`

## Sub-features

- `S18.workspace-factory`: `Workspace(working_dir=...)` returns a `LocalWorkspace` and `Workspace(host=..., api_key=...)` a `RemoteWorkspace`; `working_dir` accepts `str` or `Path`. Unit: `tests/sdk/workspace/remote/test_working_dir_path.py` (remote, through the factory too). Example: none. Real-LLM: none.
- `S18.local-ops`: `LocalWorkspace.execute_command(cmd, cwd=None, timeout=...)` returns a `CommandResult` (`exit_code`, `stdout`, `stderr`, `timeout_occurred`), `file_upload`/`file_download` copy files (creating parent directories) and return a `FileOperationResult`, and `git_changes`/`git_diff` report the repository state. Unit: **none (untested)** for the workspace methods; the git helpers they call are covered by `tests/sdk/git/test_git_changes.py` and `tests/sdk/git/test_git_diff.py`. Example: none. Real-LLM: none.
- `S18.local-pause-resume`: `LocalWorkspace.pause()` and `resume()` do nothing and do not raise. Unit: **none (untested)**. Example: none. Real-LLM: none.
- `S18.conversation-binding`: `Conversation(workspace=<path or LocalWorkspace>)` builds a `LocalConversation`, `Conversation(workspace=<RemoteWorkspace>)` a `RemoteConversation`, with parameters forwarded to each. Unit: `tests/sdk/conversation/test_conversation_factory.py`. Example: `examples/02_remote_agent_server/01_convo_with_local_agent_server.py`. Real-LLM: none.
- `S18.completion-callback`: on context exit any workspace POSTs `{status, run_id, conversation_id, cost, error}` to `AUTOMATION_CALLBACK_URL` (Bearer `AUTOMATION_CALLBACK_API_KEY`, `AUTOMATION_RUN_ID`), with the cost registered through `register_cost` and the conversation id from `register_conversation`; it is skipped without the URL and swallows errors. Unit: `tests/sdk/workspace/test_local_workspace.py`, `tests/sdk/workspace/remote/test_remote_workspace.py` (`test_send_completion_callback_*`, `test_register_cost_stores_cost`). Example: none. Real-LLM: none.
- `S18.remote-client`: `RemoteWorkspace` normalizes `host`, creates its `httpx` client lazily with `base_url`, sends `X-Session-API-Key` when `api_key` is set plus observability headers, and can `reset_client()`. Unit: `tests/sdk/workspace/remote/test_remote_workspace.py`, `tests/sdk/workspace/remote/test_remote_workspace_mixin.py`, `tests/sdk/workspace/remote/test_client_base_url.py`. Example: `examples/02_remote_agent_server/01_convo_with_local_agent_server.py`. Real-LLM: none.
- `S18.remote-command-exec`: `execute_command` starts `start_bash_command`, polls `bash_events/search` filtered by its command id until an exit code or the timeout, decodes base64 output, and never repeats an output chunk across polls; concurrent commands do not mix output. Unit: `tests/sdk/workspace/remote/test_remote_workspace_mixin.py` (`test_execute_command_generator_*`), `tests/sdk/workspace/remote/test_polling_duplicates_output.py`, `tests/sdk/workspace/remote/test_multiple_commands_isolation.py`. Example: `examples/02_remote_agent_server/01_convo_with_local_agent_server.py` (`workspace.execute_command(...)`). Real-LLM: none.
- `S18.remote-files-git`: `file_upload`, `file_download`, `git_changes` and `git_diff` go through the server's file and git routes and accept `Path` arguments. Unit: `tests/sdk/workspace/remote/test_remote_workspace.py` (`test_file_upload`, `test_file_download`, `test_file_operations_with_path_objects`), `tests/sdk/workspace/remote/test_runtime_scope.py`. Example: none. Real-LLM: none.
- `S18.runtime-scope`: a workspace bound to a conversation sends command, file and git calls to `/api/conversations/{id}/...` with its runtime session key, can `release_runtime()`, closes its async client even when the body fails, and rejects a missing runtime credential. Unit: `tests/sdk/workspace/remote/test_runtime_scope.py`. Example: none. Real-LLM: none.
- `S18.remote-alive`: `alive` is true on a 2xx from the server's health route and false on server errors, client errors, connection errors and timeouts. Unit: `tests/sdk/workspace/remote/test_remote_workspace.py` (`test_alive_*`). Example: none. Real-LLM: none.
- `S18.async-remote`: `AsyncRemoteWorkspace` offers the same command, file and git operations as coroutines under `async with`. Unit: `tests/sdk/workspace/remote/test_async_remote_workspace.py`, `tests/sdk/workspace/remote/test_runtime_scope.py`. Example: none. Real-LLM: none.
- `S18.remote-settings`: `workspace.get_llm(profile_name=None, **overrides)` builds an `LLM` from the server's active profile (or a named one, or legacy settings), `get_secrets(names=None)` returns `LookupSecret` references, `get_mcp_config()` returns MCP servers, and `_get_secret_value` returns `None` on 404. Unit: `tests/sdk/workspace/remote/test_remote_workspace.py` (`test_get_llm_*`, `test_get_secrets_*`, `test_get_mcp_config_*`, `test_get_secret_value_*`). Example: `examples/02_remote_agent_server/13_workspace_get_llm.py`. Real-LLM: none.
- `S18.repos-and-skills`: `clone_repos(repos, target_dir=...)` accepts URLs, `owner/repo` with a provider, or dicts (`RepoSource`), clones with provider tokens and returns `RepoMapping`s; `get_repos_context()` renders them for the prompt; `load_skills_from_agent_server()` fetches skills and falls back to public skills. Unit: `tests/sdk/workspace/remote/test_remote_workspace.py` (`test_clone_repos_*`, `test_get_repos_context_*`, `test_load_skills_from_agent_server_*`). Example: none. Real-LLM: none.

## How to get to it (agent POV)

- `from openhands.sdk.workspace import Workspace, LocalWorkspace, RemoteWorkspace, BaseWorkspace, CommandResult, FileOperationResult, RepoSource, RepoMapping`; `from openhands.sdk.workspace.remote.async_remote_workspace import AsyncRemoteWorkspace`.
- Pattern: `with Workspace(host=..., api_key=...) as workspace: conversation = Conversation(agent=agent, workspace=workspace); ...` gives a `RemoteConversation`; `workspace.execute_command(...)`, `file_upload`, `file_download`, `git_changes`, `git_diff`, `pause()`, `resume()`, `alive`, `get_llm()`, `get_secrets()`, `get_mcp_config()`, `clone_repos()` are the direct calls.
- Environment read by workspaces: `AUTOMATION_CALLBACK_URL`, `AUTOMATION_CALLBACK_API_KEY`, `AUTOMATION_RUN_ID`.
- Example environment: `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL`.
- The agent server side of these workspaces (routes, conversation runtime) is in the agent-server feature map.

## Driving it

Preconditions:
- `uv sync --dev` has run; `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.
- `tmux` and `git` on `PATH`. The remote bullets start the repo's own agent server (`python -m openhands.agent_server`) as a subprocess on a free `127.0.0.1` port inside the run, stop it at the end, and need nothing else.
- An agent running inside that server cannot use the scripted `TestLLM` (it does not survive serialization to the server), so those programs point `LLM(base_url=...)` at a local OpenAI-compatible stand-in (`programs/S18/servers.py`, `FakeLLMServer`) that answers with the same script steps. Callback URLs are local capture servers from the same file.
- Live bullets: `DEEPSEEK_API_KEY` exported.

- **Local workspace (`S18.workspace-factory`, `S18.local-ops`, `S18.local-pause-resume`, `S18.completion-callback`, `S18.conversation-binding`).** `Workspace(working_dir=str|Path)` builds a `LocalWorkspace`; commands, copies and git state come back as `CommandResult`, `FileOperationResult`, `GitChange`/`GitDiff`; a scripted agent runs in it under `AUTOMATION_CALLBACK_URL`, and the context exit POSTs the outcome.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S18/local_workspace \
    --check factory_type eq LocalWorkspace --check factory_path_type eq LocalWorkspace --check working_dir_is_str eq true \
    --check exit_code eq 0 --check stdout_lines.0 eq hi --check pwd_is_root eq true \
    --check failing_exit eq 3 --check failing_stderr eq oops --check cwd_override eq /tmp --check timeout_occurred eq true \
    --check upload_ok eq true --check upload_size eq 8 --check upload_created_parents eq true \
    --check download_ok eq true --check download_content eq payload \
    --check missing_download_success eq false --check missing_download_error eq true \
    --check git_changes contains ADDED:new.txt --check git_changes contains UPDATED:f.txt \
    --check git_diff_original eq one --check git_diff_modified matches 'one\ntwo' \
    --check pause_resume_error missing --check conversation_type eq LocalConversation --check agent_file eq from-agent \
    --check callback_posts eq 1 --check callback_status eq COMPLETED --check callback_run_id eq run-42 \
    --check callback_has_cost eq true --check callback_auth eq "Bearer cb-token" \
    --check failed_status eq FAILED --check failed_error_code eq RuntimeError \
    --check posts_after_unset eq 0 --check unreachable_error missing
  ```
  An exception inside the workspace context posts `FAILED` with a classified `error`; without the URL nothing is posted; an unreachable URL is logged, not raised.
- **Remote workspace against a local agent server (`S18.remote-client`, `S18.remote-command-exec`, `S18.remote-files-git`, `S18.remote-alive`, `S18.async-remote`).** The server requires a session key; the program uses the workspace's direct calls, then `AsyncRemoteWorkspace`, then stops the server.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S18/remote_workspace --arg ops \
    --check type eq RemoteWorkspace --check host_normalized eq true --check client_lazy eq true \
    --check client_base_url eq true --check sends_session_key eq true --check reset_client_cleared eq true \
    --check wrong_key.exit eq -1 --check wrong_key.stderr contains 401 \
    --check exec.exit eq 0 --check exec.lines.0 eq hi --check exec_pwd_ok eq true \
    --check failing_exit eq 4 --check failing_output eq bad \
    --check long_lines eq 40 --check long_unique_in_order eq true --check concurrent_isolated eq true \
    --check timeout_occurred eq true \
    --check upload_ok eq true --check upload_bytes_ok eq true --check download_ok eq true \
    --check missing_download_success eq false \
    --check git_changes contains ADDED:new.txt --check git_changes contains UPDATED:f.txt \
    --check git_diff_modified matches 'one\ntwo' \
    --check alive eq true --check alive_wrong_port eq false --check alive_after_stop eq false \
    --check async.exec eq async-hi --check async.exit eq 0 --check async.upload eq true \
    --check async.download eq true --check async.git_changes eq 2 --check async.alive eq true
  ```
  A wrong session key does not raise: `execute_command` returns `exit_code` -1 with the HTTP 401 in `stderr` (errors of the command protocol are folded into the result). Forty lines printed over about two seconds arrive once and in order across polls; two commands run from two threads keep their own output.
- **Workspace factory with a `Path`, remote (`S18.workspace-factory`).** The same factory call with a `pathlib.Path` working directory and a host.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S18/remote_workspace --arg ops --check path_working_dir_error missing --check type eq RemoteWorkspace
  ```
  Expected: the `Path` is accepted and stored as a string, as for local workspaces: `Workspace(host=..., working_dir=Path(...))` builds a `RemoteWorkspace` without a `ValidationError` (agent-server map `F14.sdk-workspace` and `F33.workspace-exec` also check that `RemoteWorkspace(working_dir=Path(...))` stores the string).
- **Settings from the server (`S18.remote-settings`).** LLM settings, an LLM profile, two secrets and an MCP server are stored through the server's settings API; the workspace reads them back.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S18/remote_workspace --arg settings \
    --check patch_status eq 200 --check patch_mcp_status eq 200 \
    --check get_llm.model eq openai/settings-model --check get_llm.base_url eq "http://127.0.0.1:9/v1" --check get_llm.key_ok eq true \
    --check get_llm_override.model eq openai/override --check get_llm_override.temperature eq 0.3 \
    --check get_llm_profile.model eq openai/fast-model --check get_llm_profile.usage_id eq profile:fast \
    --check get_llm_active_profile eq openai/fast-model --check missing_profile_error eq FileNotFoundError \
    --check secrets contains PROJECT_TOKEN --check secret_type eq LookupSecret --check secret_url_ok eq true \
    --check secret_has_session_header eq true --check secret_resolves eq true --check secrets_filtered len-eq 1 \
    --check mcp_servers contains fetch --check mcp_fetch_command eq uvx \
    --check secret_value_missing missing --check secret_value_present eq tok-1
  ```
  Without an active profile `get_llm()` returns the legacy `agent_settings.llm`; after activating `fast` it returns that profile. A `LookupSecret` carries the session header and resolves against the server.
- **A conversation in the remote workspace, runtime scope and callback (`S18.conversation-binding`, `S18.runtime-scope`, `S18.completion-callback`).** `Conversation(workspace=RemoteWorkspace)` runs a scripted agent inside the server (its LLM is the local scripted endpoint); a second workspace scoped to that conversation runs commands and file calls in its runtime; the workspace context posts the callback with the conversation id.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S18/remote_workspace --arg conversation \
    --check conversation_type eq RemoteConversation --check status eq finished \
    --check actions eq 2 --check observations eq 2 --check callback_events gt 0 \
    --check agent_file eq remote-agent --check registered_conversation eq true \
    --check scoped_prefix eq true --check scoped_exec.0 eq remote-agent \
    --check scoped_upload eq true --check scoped_outside_upload eq false \
    --check unscoped_release_error contains "conversation scope" \
    --check unknown_scope.exit eq -1 --check unknown_scope.stderr contains 404 \
    --check runtime_key_error eq HTTPStatusError \
    --check callback.posts eq 1 --check callback.status eq COMPLETED \
    --check callback.conversation_id_ok eq true --check callback.run_id eq remote-run-1 --check callback.has_cost eq true
  ```
  A scoped upload outside the conversation's workspace is refused (422). The plain local server has no `/runtime/credentials` route (that is the Docker-runtime server's), so `get_runtime_session_key()` raises `HTTPStatusError` here; issuing and releasing a runtime credential needs the server in Docker-runtime mode, which this fork does not run.
- **Repositories and skills (`S18.repos-and-skills`).** Three local `file://` repositories (a string, a dict with `ref`, a `RepoSource`) are cloned, rendered for the prompt, and their `.openhands/skills` are loaded through the server's `/api/skills`.
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --field run)
  control-sdk program S18/remote_workspace --arg repos \
    --check clone.success_count eq 3 --check clone.failed len-eq 0 \
    --check clone.dirs contains alpha --check clone.dirs contains beta --check clone.dirs contains gamma \
    --check cloned_files_exist eq true --check short_url_without_provider eq rejected \
    --check short_url_with_provider eq github --check context_mentions len-eq 3 --check empty_context eq "" \
    --check skills contains alpha-notes --check skills contains beta-notes \
    --check skills len-eq 3 --check context_skills len-eq 3 --check context_load_public eq false \
    --check fallback_skills eq 0 --check fallback_load_public eq true
  ```
  Cloning provider repositories with tokens (`owner/repo` plus a provider) needs network and a provider token; the token lookup itself (`_get_secret_value`) is proven in the settings bullet.
- **Live: a real model in a local agent server (`S18.conversation-binding`, `S18.remote-command-exec`, `S18.remote-settings`).** Examples 01 (remote conversation with hooks and a direct `execute_command`) and 13 (`get_llm()` from the server's settings, then a conversation).
  ```sh
  export SDK_VERIFY_RUN=$(control-sdk new --llm deepseek-flash --field run)
  control-sdk exec --model-env --expect-output EXAMPLE_COST -- python examples/02_remote_agent_server/01_convo_with_local_agent_server.py
  control-sdk exec --model-env --expect-output EXAMPLE_COST -- python examples/02_remote_agent_server/13_workspace_get_llm.py
  ```

## Gotchas

- The automation completion callback is a single POST with no retry, and a non-2xx answer counts as sent: a transient 502 loses it, and only `Completion callback sent (COMPLETED): 502` is logged at INFO ([#7099](https://github.com/OpenHands/software-agent-sdk/issues/7099), `S18.completion-callback`).
