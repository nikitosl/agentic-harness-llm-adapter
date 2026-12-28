# Hooks discovery

A read-only discovery route a client calls before it starts a conversation.
`POST /api/hooks` reads a workspace's `.openhands/hooks.json` and the
user's `~/.openhands/hooks.json` and returns them merged as a normalized
`HookConfig` (or `null`), which the client then
passes as `hook_config` when it creates a conversation. The route changes
no state.

Source: `openhands-agent-server/openhands/agent_server/hooks_router.py`, `openhands-agent-server/openhands/agent_server/hooks_service.py`, `openhands-sdk/openhands/sdk/hooks/`, `clients/typescript/src/client/hooks-client.ts`

Needs: `git`

Routes: `POST /api/hooks`

## Sub-features

- `F27.auth`: `POST /api/hooks` answers 401 without a session key or with a wrong one.
- `F27.validation`: a missing body or a wrongly typed field is 422 on `POST /api/hooks`.
- `F27.hooks-project`: the project fixture's `hooks.json` (legacy `{"hooks": {...}}` wrapper with PascalCase keys) comes back as snake_case `HookConfig` with defaults filled in.
- `F27.hooks-formats`: a snake_case `hooks.json` keeps its matcher, timeout and `async` flag, a PascalCase key next to it is normalized, a `prompt` hook keeps its prompt, and a matcher left out becomes `*`.
- `F27.hooks-absent`: no `project_dir`, a misspelled field (`projectDir`), a missing directory, a directory without `.openhands/hooks.json`, a `hooks.json` only under `.agents/`, and an empty `{}` file all return 200 with `hook_config: null`.
- `F27.hooks-invalid`: unparsable JSON, an unknown event (PascalCase or snake_case), both spellings of one event, and a command hook without a command return 200 with `hook_config: null` and log `Failed to load hooks`.

## How to get to it (agent POV)

- REST, hooks: `POST /api/hooks` with `{"project_dir": "<abs path>"}`
  (`HooksRequest`) returns `{"hook_config": HookConfig | null}`: the
  handlers of `<project_dir>/.openhands/hooks.json`, then those of the user
  hooks file (`$OH_PERSISTENCE_DIR/hooks.json`, else `~/.openhands/hooks.json`).
  `load_project_hooks` and `load_user_hooks` (both default `true`) pick the
  sources.
  Driven by the `F27.hooks-*` bullets, which run with no user hooks file.
- REST, conversations (second view, owned by the conversation family):
  `StartConversationRequest.hook_config` carries the returned config into
  `POST /api/conversations`; `GET /api/conversations/{id}` echoes
  `hook_config`. The server never loads a project's `hooks.json` into a
  conversation on its own.
- TypeScript client: `HooksClient.loadHooks()` and
  `RemoteConversation.loadHooks(projectDir)` (defaults to the workspace's
  working directory). The TypeScript consumer lane, with its build, runs in
  the TypeScript client family; `HooksClient` is driven there.
- Agent Canvas (context only): the conversation start flow loads hooks for the
  workspace.

## Driving it with control-agent-server

Preconditions:

- A run is live and exported, `doctor` is ok and `git` is installed. No
  launch flags are needed.
- The block below creates the `qa-f27-proj` project fixture (its
  `.openhands/hooks.json` with a `PreToolUse` hook `echo QA_PROJECT_HOOK`)
  and `hooks.json` variants under `fixtures/qa-f27/`.
  ```sh
  P=$(control-agent-server fixture project --name qa-f27-proj --print-path)
  F="$AGENT_SERVER_VERIFY_RUN/fixtures/qa-f27"
  mkdir -p "$F/snake/.openhands" "$F/empty/.openhands" "$F/badjson/.openhands" "$F/unknown/.openhands" \
    "$F/snakeunknown/.openhands" "$F/both/.openhands" "$F/nocmd/.openhands" "$F/agentsdir/.agents" "$F/nohooks"
  printf '%s\n' '{"pre_tool_use": [{"matcher": "terminal|file_editor", "hooks": [{"command": "echo QA_SNAKE", "timeout": 7, "async": true}]}], "Stop": [{"hooks": [{"type": "prompt", "prompt": "QA done?"}]}]}' > "$F/snake/.openhands/hooks.json"
  printf '%s\n' '{}' > "$F/empty/.openhands/hooks.json"
  printf '%s\n' '{bad' > "$F/badjson/.openhands/hooks.json"
  printf '%s\n' '{"PreToolUsage": [{"hooks": [{"command": "true"}]}]}' > "$F/unknown/.openhands/hooks.json"
  printf '%s\n' '{"pre_tool_usage": [{"hooks": [{"command": "true"}]}]}' > "$F/snakeunknown/.openhands/hooks.json"
  printf '%s\n' '{"PreToolUse": [{"hooks": [{"command": "true"}]}], "pre_tool_use": []}' > "$F/both/.openhands/hooks.json"
  printf '%s\n' '{"pre_tool_use": [{"hooks": [{"type": "command"}]}]}' > "$F/nocmd/.openhands/hooks.json"
  printf '%s\n' '{"pre_tool_use": [{"hooks": [{"command": "true"}]}]}' > "$F/agentsdir/.agents/hooks.json"
  ```

- **Session key required (`F27.auth`).** Call the route without a key and
  with a wrong one.
  ```sh
  control-agent-server api POST /api/hooks --auth none --json '{}' --expect 401 --save F27.auth/hooks-no-key
  control-agent-server api POST /api/hooks --auth bad --json '{}' --expect 401
  ```
  Both calls are `401`; `F27.hooks-absent` is the positive control with the
  run's key.
- **Bad bodies (`F27.validation`).** Send no body and wrong types.
  ```sh
  control-agent-server api POST /api/hooks --expect 422 --check detail.0.loc.0 eq body --save F27.validation/hooks-no-body
  control-agent-server api POST /api/hooks --json '{"project_dir": 123}' --expect 422 --check detail.0.loc.1 eq project_dir
  ```
  Each answer is `422` and names the offending location.
- **Project hooks (`F27.hooks-project`).** Load the fixture project's hooks.
  ```sh
  control-agent-server api POST /api/hooks --json '{"project_dir": "'"$P"'"}' --expect 200 \
    --check hook_config.pre_tool_use len-eq 1 --check hook_config.pre_tool_use.0.matcher eq '*' \
    --check hook_config.pre_tool_use.0.hooks.0.type eq command \
    --check hook_config.pre_tool_use.0.hooks.0.command eq 'echo QA_PROJECT_HOOK' \
    --check hook_config.pre_tool_use.0.hooks.0.timeout eq 60 --check hook_config.pre_tool_use.0.hooks.0.async eq false \
    --check hook_config.post_tool_use len-eq 0 --check hook_config.stop len-eq 0 --save F27.hooks-project/hooks
  jq -e '.hooks.PreToolUse[0].hooks[0].command == "echo QA_PROJECT_HOOK"' "$P/.openhands/hooks.json"
  ```
  The file on disk uses the legacy wrapper and `PreToolUse`; the answer uses
  `pre_tool_use`, the default timeout `60`, `async: false` and empty lists
  for the other five events.
- **Formats (`F27.hooks-formats`).** A snake_case file with a regex matcher
  and a PascalCase `Stop` next to it.
  ```sh
  control-agent-server api POST /api/hooks --json '{"project_dir": "'"$F/snake"'"}' --expect 200 \
    --check hook_config.pre_tool_use.0.matcher eq 'terminal|file_editor' \
    --check hook_config.pre_tool_use.0.hooks.0.type eq command \
    --check hook_config.pre_tool_use.0.hooks.0.command eq 'echo QA_SNAKE' \
    --check hook_config.pre_tool_use.0.hooks.0.timeout eq 7 --check hook_config.pre_tool_use.0.hooks.0.async eq true \
    --check hook_config.stop.0.matcher eq '*' --check hook_config.stop.0.hooks.0.type eq prompt \
    --check hook_config.stop.0.hooks.0.prompt eq 'QA done?' --check hook_config.stop.0.hooks.0.command eq '' \
    --save F27.hooks-formats/snake
  ```
  The matcher, timeout and `async` survive, the `type` defaults to `command`,
  `Stop` becomes `stop` with matcher `*`, and the prompt hook has an empty
  `command`.
- **No hooks (`F27.hooks-absent`).** Every way of having no project hooks.
  ```sh
  control-agent-server api POST /api/hooks --json '{}' --expect 200 --check hook_config missing --save F27.hooks-absent/no-project-dir
  control-agent-server api POST /api/hooks --json '{"project_dir": null}' --expect 200 --check hook_config missing
  control-agent-server api POST /api/hooks --json '{"projectDir": "'"$P"'"}' --expect 200 --check hook_config missing \
    --save F27.hooks-absent/misspelled-field
  control-agent-server api POST /api/hooks --json '{"project_dir": "'"$F/qa-missing-dir"'"}' --expect 200 --check hook_config missing
  control-agent-server api POST /api/hooks --json '{"project_dir": "'"$F/nohooks"'"}' --expect 200 --check hook_config missing
  control-agent-server api POST /api/hooks --json '{"project_dir": "'"$F/agentsdir"'"}' --expect 200 --check hook_config missing
  control-agent-server api POST /api/hooks --json '{"project_dir": "'"$F/empty"'"}' --expect 200 --check hook_config missing \
    --save F27.hooks-absent/empty-file
  test -s "$F/agentsdir/.agents/hooks.json"
  ```
  All seven answer `200 {"hook_config": null}`; a valid file under
  `.agents/hooks.json` is not read. `projectDir` names the same project that
  `F27.hooks-project` loads, but unknown fields are ignored, so the request
  reads as "no project".
- **Broken hooks.json (`F27.hooks-invalid`).** Errors are swallowed into
  `null`; only the log tells them apart from "no hooks".
  ```sh
  H0=$(control-agent-server logs --grep 'Failed to load hooks' | jq -r .total_matching)
  for d in badjson unknown snakeunknown both nocmd; do
    control-agent-server api POST /api/hooks --json '{"project_dir": "'"$F/$d"'"}' --expect 200 --check hook_config missing \
      --save "F27.hooks-invalid/$d"
  done
  control-agent-server logs --grep 'Failed to load hooks' --expect-min "$((H0 + 5))"
  ```
  Each answer is `200 {"hook_config": null}` and these five requests add a
  `Failed to load hooks from ...` warning each to the server log. The log is
  appended across restarts and replays, hence the count from `H0`.

## Gotchas

- `POST /api/hooks` never reports an error: a missing, empty or broken
  `hooks.json` is the same `{"hook_config": null}`. Check the server log
  (`logs --grep 'Failed to load hooks'`) to tell them apart.
- The route merges `<project_dir>/.openhands/hooks.json` and
  `$OH_PERSISTENCE_DIR/hooks.json` (`~/.openhands/hooks.json`), project
  handlers first; `load_project_hooks` / `load_user_hooks` pick the sources.
  The SDK's `HookConfig.load()` instead takes the first file it finds.
  Conversations load no hooks unless `hook_config` (or a plugin) brings them.
- Hook event keys are snake_case in responses (`pre_tool_use`, ...); PascalCase
  and the `{"hooks": {...}}` wrapper are accepted on disk. `HookExecutionEvent`
  reports the PascalCase name (`hook_event_type: PreToolUse`). The `async`
  flag is serialized as `async`.
