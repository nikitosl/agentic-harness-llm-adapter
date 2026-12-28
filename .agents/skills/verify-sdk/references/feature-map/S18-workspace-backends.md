# Local workspace

A workspace is where an agent's commands and files live, and the SDK object a program hands to `Conversation(workspace=...)`. `LocalWorkspace(working_dir=...)` (or a plain path) runs everything in-process on the host: `execute_command`, `file_upload` and `file_download` (local copies), `git_changes` and `git_diff`, with `pause()`/`resume()` as no-ops. This fork has no remote or sandbox workspaces (the `openhands-workspace` package and the Python `RemoteWorkspace`, `AsyncRemoteWorkspace` and `Workspace` factory were removed). A workspace POSTs a completion callback on exit when `AUTOMATION_CALLBACK_URL` is set. `clone_repos` and `get_repos_context` in `openhands.sdk.workspace.repo` clone repositories and render them for a prompt.

Source: `openhands-sdk/openhands/sdk/workspace/`

Needs: `git` (git_changes / git_diff)

Examples: none

## Sub-features

- `S18.local-ops`: `LocalWorkspace.execute_command(cmd, cwd=None, timeout=...)` returns a `CommandResult` (`exit_code`, `stdout`, `stderr`, `timeout_occurred`), `file_upload`/`file_download` copy files (creating parent directories) and return a `FileOperationResult`, and `git_changes`/`git_diff` report the repository state. Unit: **none (untested)** for the workspace methods; the git helpers they call are covered by `tests/sdk/git/test_git_changes.py` and `tests/sdk/git/test_git_diff.py`. Example: none. Real-LLM: none.
- `S18.local-pause-resume`: `LocalWorkspace.pause()` and `resume()` do nothing and do not raise. Unit: **none (untested)**. Example: none. Real-LLM: none.
- `S18.conversation-binding`: `Conversation(workspace=<path or LocalWorkspace>)` builds a `LocalConversation` whose `state.workspace.working_dir` is that directory, with parameters forwarded. Unit: `tests/sdk/conversation/test_directories.py`. Example: none. Real-LLM: none.
- `S18.completion-callback`: on context exit a workspace POSTs `{status, run_id, conversation_id, cost, error}` to `AUTOMATION_CALLBACK_URL` (Bearer `AUTOMATION_CALLBACK_API_KEY`, `AUTOMATION_RUN_ID`), with the cost registered through `register_cost` and the conversation id from `register_conversation`; it is skipped without the URL and swallows errors. Unit: `tests/sdk/workspace/test_local_workspace.py`. Example: none. Real-LLM: none.
- `S18.repos`: `clone_repos(repos, target_dir, token_fetcher=None)` accepts `RepoSource`s (URLs, or `owner/repo` with a provider), clones with provider tokens and returns a `CloneResult` of `RepoMapping`s; `get_repos_context(mappings)` renders them for the prompt. Unit: **none (untested)**. Example: none. Real-LLM: none.

## How to get to it (agent POV)

- `from openhands.sdk.workspace import LocalWorkspace, BaseWorkspace, CommandResult, FileOperationResult, RepoSource, RepoMapping, CloneResult`; `from openhands.sdk.workspace.repo import clone_repos, get_repos_context`.
- Pattern: `with LocalWorkspace(working_dir=...) as workspace: conversation = Conversation(agent=agent, workspace=workspace); ...`; `workspace.execute_command(...)`, `file_upload`, `file_download`, `git_changes`, `git_diff`, `pause()`, `resume()` are the direct calls.
- Environment read by workspaces: `AUTOMATION_CALLBACK_URL`, `AUTOMATION_CALLBACK_API_KEY`, `AUTOMATION_RUN_ID`.

## Driving it

Preconditions:
- `uv sync --dev` has run; `control-sdk` is on `PATH` (`export PATH="$PWD/.agents/skills/verify-sdk/scripts:$PATH"`). `sdk-map run` does both.
- `git` on `PATH`.
- `programs/S18/local_workspace.py` still uses the retired `Workspace` factory, the scripted `TestLLM` and the terminal tool, and must be rewritten around `LocalWorkspace` and `ACPAgent` before this bullet can pass.

- **Local workspace (`S18.local-ops`, `S18.local-pause-resume`, `S18.completion-callback`, `S18.conversation-binding`).** Commands, copies and git state come back as `CommandResult`, `FileOperationResult`, `GitChange`/`GitDiff`; a scripted agent runs in it under `AUTOMATION_CALLBACK_URL`, and the context exit POSTs the outcome.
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
- **Repository helpers (`S18.repos`), blocked.** No program drives `clone_repos` or `get_repos_context` since the remote-workspace program that reached them through `RemoteWorkspace.clone_repos` was retired with that class.

## Gotchas

- The automation completion callback is a single POST with no retry, and a non-2xx answer counts as sent: a transient 502 loses it, and only `Completion callback sent (COMPLETED): 502` is logged at INFO ([#7099](https://github.com/OpenHands/software-agent-sdk/issues/7099), `S18.completion-callback`).
