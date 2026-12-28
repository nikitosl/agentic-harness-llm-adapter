# Conversation secrets

The runtime credential knob of a live conversation. An agent's host hands
the conversation named secrets at runtime (`secrets`): a terminal command
that mentions a secret's name gets it as an environment variable, its value
is masked as `<secret-hidden>` in observations and in what the model sees,
and it is encrypted at rest. The start-time `secrets` field of
`POST /api/conversations` belongs to the lifecycle family.

Source: `openhands-agent-server/openhands/agent_server/conversation_router.py`, `openhands-agent-server/openhands/agent_server/event_router.py`, `openhands-agent-server/openhands/agent_server/event_service.py`, `openhands-agent-server/openhands/agent_server/models.py`, `openhands-sdk/openhands/sdk/conversation/impl/local_conversation.py`, `openhands-sdk/openhands/sdk/conversation/secret_registry.py`, `openhands-sdk/openhands/sdk/conversation/state.py`, `openhands-sdk/openhands/sdk/secret/secrets.py`, `openhands-agent-server/openhands/agent_server/local_secret_resolver.py`

Needs: `llm`, `tmux`

Routes: `POST /api/conversations/{conversation_id}/secrets`

## Sub-features

- `F08.secrets-update`: `POST .../secrets` accepts plain strings, `{"value": ...}` and `StaticSecret` objects (200); once the state is saved, GET lists the names with masked values and `base_state.json` holds them encrypted, never in plaintext.
- `F08.secrets-visible`: a secret posted at runtime is listed by GET right away, without waiting for another state change.
- `F08.secrets-errors`: a missing or non-object `secrets`, an unknown secret kind and a `LookupSecret` without `url` are 422; an unknown conversation is 404; no key is 401; nothing is stored.
- `F08.secrets-bad-value`: a number, `null` or a boolean as a secret value is refused with 422, not a 500.
- `F08.secrets-terminal`: a terminal command that names a runtime secret receives its value, while the observation and the next request to the model show `<secret-hidden>` and the plaintext is stored nowhere.
- `F08.secrets-agent-message`: a registered secret value in the model's text reply is stored and returned as `<secret-hidden>` in the agent's `MessageEvent`, and the plaintext is stored nowhere.
- `F08.secrets-git-provider`: a `GITHUB_TOKEN` runtime secret is what the agent's `git` uses for `https://github.com`, without the command naming the secret.
- `F08.secrets-override`: a runtime secret replaces a start-time secret of the same name for the next command.
- `F08.secrets-lookup`: a runtime `LookupSecret` is fetched from its URL with its headers only when a command names it; the command gets the fetched text, the observation and the model see `<secret-hidden>`, and GET hides the `Authorization` header that `base_state.json` keeps encrypted.
- `F08.secrets-lookup-self`: a runtime `LookupSecret` whose URL is the server's own `/api/settings/secrets/<name>` (hostless, made absolute from `OH_INTERNAL_SERVER_URL`, or absolute on the run's address) is answered in process from the secrets store with no HTTP request and no session key; a name the store lacks falls through to HTTP (401 without a key) and the command gets no value.
- `F08.secrets-profile-scope`: for a conversation launched from an Agent Profile with `secret_refs`, start and resume secrets still obey the launch-time allow-list, while explicit runtime secret grants are accepted and extend only the conversation's launched-profile snapshot.
- `F08.secrets-no-cipher`: on a server with no cipher (no `OH_SECRET_KEY`, no session key) a runtime secret reaches commands while the conversation lives, is persisted only as the redaction placeholder (the server warns at startup), and is empty after a restart although GET still lists the name.
- `F08.secrets-restart`: a runtime secret that reached `base_state.json` is still injected into commands after a server restart.
- `F08.secrets-unsaved-restart`: a runtime secret survives a restart even when nothing else changed in the conversation after it was posted.

## How to get to it (agent POV)

- REST: `POST /api/conversations/{conversation_id}/secrets`
  (`{"secrets": {"NAME": "value" | {"value": "..."} | {"kind": "StaticSecret", "value": "..."} | {"kind": "LookupSecret", "url": "...", "headers": {}}}}`),
  where a `LookupSecret` `url` may be hostless (`/api/settings/secrets/NAME`,
  joined onto `OH_INTERNAL_SERVER_URL`, the server's own address). It
  answers `{"success": true}`.
- Second views: `GET /api/conversations/{id}` (`secret_registry.secret_sources`
  with masked values), the event history (`ActionEvent`, `ObservationEvent`),
  and the conversation's `base_state.json` on disk.
- The start-time `secrets` field of `POST /api/conversations` is stored in
  `meta.json` and re-applied on every reload; the runtime route here changes
  only the live state.
- TypeScript client: `ConversationClient.updateSecrets`
  (`clients/typescript/src/client/conversation-client.ts`) and
  `RemoteConversation.updateSecrets` (always sends `StaticSecret` objects)
  (`clients/typescript/src/conversation/remote-conversation.ts`).
- Recipes below use REST through `api`, scripted terminal actions from
  `fixture llm-stub` (one stub per scenario, because a stub's step counter
  never resets), `fixture http-sink` as the URL a `LookupSecret` points at,
  the settings secrets store (`PUT /api/settings/secrets`) as the target of a
  self-referencing `LookupSecret`, and a short-lived second server without a
  cipher.

## Driving it with control-agent-server

Preconditions:

- A run of this checkout, `doctor` ok, `$DEEPSEEK_API_KEY` set; the block
  below saves the DeepSeek profiles.
- `tmux` is installed: every scripted agent here has the `terminal` tool and
  nothing else (plus the built-in `finish` and `think`).
- The block below creates, in order: the workspace root `$W` with one folder
  per scenario, an unknown id `$NOPE`, an offline inline agent `$OFFLINE_AGENT`
  (never run), and one scripted `llm-stub` agent per scenario. Each stub
  answers its conversation's model calls in order and repeats its last step:
  `$SECRET_AGENT` (write
  `$QA_F08_TOKEN` to a file and echo it, finish, twice), `$GITPROV_AGENT`
  (ask `git credential fill` for `https://github.com` credentials without
  naming a secret, write `$GITHUB_TOKEN` to a file, finish),
  `$MESSAGE_AGENT` (a text reply that contains a secret's value),
  `$ROTATE_AGENT`
  (write `$QA_F08_ROT` to a file, finish), `$LOOKUP_AGENT` (write
  `$QA_F08_LOOKUP` to a file and echo it, finish) and `$SELF_AGENT` (write
  `$QA_F08_HOSTLESS`, `$QA_F08_ABSOLUTE` and `$QA_F08_ABSENT` to three files
  and echo the first, finish). The
  no-cipher bullet makes its own stub on its own server. Last, it creates
  `$KID`, an idle conversation on the offline agent that the error and
  secret-form bullets share.
- Every `known bug` bullet uses only these variables and arranges the rest
  itself (including its own `restart`), so
  `map run --file F08 --only <ID> --fresh` reproduces it alone, as fix
  verification needs.

```sh
control-agent-server llm preset deepseek
W="$AGENT_SERVER_VERIFY_RUN/fixtures/qa-f08"
mkdir -p "$W/knobs" "$W/secret" "$W/rotate" \
  "$W/lookup" "$W/self" "$W/scoped" "$W/nocipher" "$W/gitprov" \
  "$W/message"
NOPE=$(python3 -c 'import uuid; print(uuid.uuid4())')
OFFLINE_AGENT='{"llm": {"model": "openai/qa-offline", "api_key": "qa-offline-key", "base_url": "http://127.0.0.1:9/v1", "num_retries": 0}, "tools": []}'
MSG='{"role": "user", "content": [{"type": "text", "text": "Run the command."}]}'
stub_agent() {
  printf '{"llm": {"model": "openai/qa-stub", "api_key": "qa-stub-key", "base_url": "%s/v1", "num_retries": 0}, "tools": [{"name": "terminal"}]}' \
    "$(control-agent-server fixture llm-stub --name "$@" --print-path)"
}
FINISH='tool:finish:{"message":"QA_F08_DONE"}'
SECRET_STEP='tool:terminal:{"command":"printf %s \"$QA_F08_TOKEN\" > qa-f08-token.txt; echo \"token=$QA_F08_TOKEN\""}'
SECRET_AGENT=$(stub_agent qa-f08-secret --step "$SECRET_STEP" --step "$FINISH" --step "$SECRET_STEP" --step "$FINISH")
GITPROV_AGENT=$(stub_agent qa-f08-gitprov \
  --step 'tool:terminal:{"command":"printf \"protocol=https\\nhost=github.com\\n\\n\" | GIT_TERMINAL_PROMPT=0 git credential fill > qa-f08-cred.txt 2>&1; echo cred-done"}' \
  --step 'tool:terminal:{"command":"printf %s \"$GITHUB_TOKEN\" > qa-f08-named.txt"}' --step "$FINISH")
MESSAGE_AGENT=$(stub_agent qa-f08-message --step 'reply:QA_F08_SAYS qa-f08-message-value END')
ROTATE_STEP='tool:terminal:{"command":"printf %s \"$QA_F08_ROT\" > qa-f08-rot.txt"}'
ROTATE_AGENT=$(stub_agent qa-f08-rotate --step "$ROTATE_STEP" --step "$FINISH")
LOOKUP_STEP='tool:terminal:{"command":"printf %s \"$QA_F08_LOOKUP\" > qa-f08-lookup.txt; echo \"lookup=$QA_F08_LOOKUP\""}'
LOOKUP_AGENT=$(stub_agent qa-f08-lookup --step "$LOOKUP_STEP" --step "$FINISH")
SELF_STEP='tool:terminal:{"command":"printf %s \"$QA_F08_HOSTLESS\" > qa-f08-hostless.txt; printf %s \"$QA_F08_ABSOLUTE\" > qa-f08-absolute.txt; printf %s \"$QA_F08_ABSENT\" > qa-f08-absent.txt; echo \"self=$QA_F08_HOSTLESS\""}'
SELF_AGENT=$(stub_agent qa-f08-self --step "$SELF_STEP" --step "$FINISH")
OBSERVATION_KIND=openhands.sdk.event.llm_convertible.observation.ObservationEvent
KID=$(control-agent-server api POST /api/conversations \
  --json "{\"workspace\": {\"working_dir\": \"$W/knobs\"}, \"agent\": $OFFLINE_AGENT, \"autotitle\": false}" --expect 201 --field id)
```

- **Update secrets (`F08.secrets-update`).** The three accepted value forms,
  on the idle conversation `$KID`. A tags PATCH forces a state save first
  (see the next bullet for why).
  ```sh
  control-agent-server api POST "/api/conversations/$KID/secrets" \
    --json '{"secrets": {"QA_F08_PLAIN": "qa-f08-plain-value", "QA_F08_DICT": {"value": "qa-f08-dict-value"}, "QA_F08_STATIC": {"kind": "StaticSecret", "value": "qa-f08-static-value", "description": "qa static"}}}' \
    --expect 200 --check success eq true --save F08.secrets-update/post
  control-agent-server api PATCH "/api/conversations/$KID" --json '{"tags": {"qa": "f08-save"}}' --expect 200 --check success eq true
  control-agent-server api GET "/api/conversations/$KID" --expect 200 \
    --check secret_registry.secret_sources.QA_F08_PLAIN.kind eq StaticSecret \
    --check secret_registry.secret_sources.QA_F08_PLAIN.value eq null \
    --check secret_registry.secret_sources.QA_F08_DICT.kind eq StaticSecret \
    --check secret_registry.secret_sources.QA_F08_STATIC.description eq 'qa static' \
    --check secret_registry.secret_sources.QA_F08_STATIC.value eq null --save F08.secrets-update/get
  control-agent-server state cat "server/workspace/conversations/${KID//-/}/base_state.json" --max-chars 200 \
    --check secret_registry.secret_sources.QA_F08_PLAIN.value exists \
    --check secret_registry.secret_sources.QA_F08_PLAIN.value ne '**********' --not-contains qa-f08-plain-value
  control-agent-server state grep qa-f08-dict-value --glob 'server/**/*' --expect-none
  control-agent-server state grep qa-f08-static-value --glob 'server/**/*' --expect-none
  ```
  The POST is 200; after the save GET lists all three names as
  `StaticSecret` with `value` `null` (masked) and the description kept, and
  `base_state.json` holds cipher text: neither the plaintext nor the
  `**********` placeholder a server without a cipher writes
  (`F08.secrets-no-cipher`).
- **Runtime secret visible to GET (`F08.secrets-visible`), known bug.** The
  positive control first: a secret followed by a tags PATCH (which saves the
  state) is listed by GET. Then one more secret is posted and the
  conversation is read right away.
  ```sh
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_VISIBLE_SAVED": "qa-f08-visible-saved"}}' --expect 200
  control-agent-server api PATCH "/api/conversations/$KID" --json '{"tags": {"qa": "f08-visible"}}' --expect 200
  control-agent-server api GET "/api/conversations/$KID" --check secret_registry.secret_sources.QA_F08_VISIBLE_SAVED.kind eq StaticSecret
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_FRESH": "qa-f08-fresh-value"}}' --expect 200
  control-agent-server api GET "/api/conversations/$KID" --check secret_registry.secret_sources.QA_F08_FRESH.kind eq StaticSecret \
    --save F08.secrets-visible/get  # bug: status eq 200 && checks.0.actual eq null && response.body.secret_registry.secret_sources.QA_F08_VISIBLE_SAVED.kind eq StaticSecret
  ```
  Expected: GET lists `QA_F08_FRESH` as it lists the saved one. Today it does not:
  `LocalConversation.update_secrets` mutates
  `state.secret_registry.secret_sources` in place, the state only autosaves
  on attribute assignment, and GET reads the `base_state.json` snapshot. The
  name appears after the next state change (a PATCH, a message); until then the live registry has it but no reader can see it, and
  a restart loses it (`F08.secrets-unsaved-restart`).
- **Secret errors (`F08.secrets-errors`).** Bad bodies, an unknown id, no key.
  ```sh
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{}' --expect 422 --check detail.0.loc contains secrets \
    --save F08.secrets-errors/missing
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": "qa"}' --expect 422 --check detail.0.type eq dict_type
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_BAD": {"kind": "NopeSecret", "value": "x"}}}' \
    --expect 422 --check detail.0.msg contains 'Unknown kind'
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_LOOKUP": {"kind": "LookupSecret"}}}' \
    --expect 422 --check detail.0.loc contains url
  control-agent-server api POST "/api/conversations/$NOPE/secrets" --json '{"secrets": {"QA_F08_X": "qa-x"}}' --expect 404
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_X": "qa-x"}}' --auth none --expect 401
  control-agent-server api PATCH "/api/conversations/$KID" --json '{"tags": {"qa": "f08-errors"}}' --expect 200
  control-agent-server api GET "/api/conversations/$KID" --check secret_registry.secret_sources.QA_F08_BAD missing \
    --check secret_registry.secret_sources.QA_F08_LOOKUP missing --check secret_registry.secret_sources.QA_F08_X missing \
    --check secret_registry.secret_sources.QA_F08_PLAIN exists
  ```
  Every status matches and, after a save, none of the refused names is
  stored while the earlier secrets remain.
- **Non-string secret value (`F08.secrets-bad-value`).** The same
  body with a string value is accepted (the control); then a number, `null`
  and `true` where a value belongs.
  ```sh
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_STRING": "qa-f08-string-value"}}' --expect 200
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_NUMBER": 5}}' \
    --expect 422 --check detail.0.type eq model_attributes_type --save F08.secrets-bad-value/number
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_NULL": null}}' --expect 422
  control-agent-server api POST "/api/conversations/$KID/secrets" --json '{"secrets": {"QA_F08_BOOL": true}}' --expect 422
  ```
  Each is a standard 422 validation error (`model_attributes_type`) like any
  other invalid body, never a 500.
  `UpdateSecretsRequest.convert_string_secrets` converts only strings
  and `{"value": ...}` dicts; other values reach `SecretSource` validation as is.
- **Secrets in the terminal (`F08.secrets-terminal`).** The stub's command
  writes `$QA_F08_TOKEN` to a file and echoes it.
  ```sh
  SID=$(control-agent-server api POST /api/conversations \
    --json "{\"workspace\": {\"working_dir\": \"$W/secret\"}, \"agent\": $SECRET_AGENT, \"autotitle\": false}" --expect 201 --field id)
  control-agent-server api POST "/api/conversations/$SID/secrets" --json '{"secrets": {"QA_F08_TOKEN": "qa-f08-token-value"}}' \
    --expect 200 --save F08.secrets-terminal/post
  control-agent-server conversation send "$SID" --text 'Run the command.' --wait --until finished --timeout 120
  test "$(cat "$W/secret/qa-f08-token.txt")" = qa-f08-token-value
  control-agent-server conversation events "$SID" --kinds ObservationEvent --contains 'token=<secret-hidden>' \
    --save F08.secrets-terminal/observation
  control-agent-server sink read --name qa-f08-secret --contains 'token=<secret-hidden>' --expect-min 1 --save F08.secrets-terminal/model-request
  control-agent-server sink read --name qa-f08-secret --contains qa-f08-token-value --expect-max 0
  control-agent-server state grep QA_F08_TOKEN --glob 'server/**/*'
  control-agent-server state grep qa-f08-token-value --glob 'server/**/*' --expect-none
  control-agent-server api GET "/api/conversations/$SID" --check secret_registry.secret_sources.QA_F08_TOKEN.kind eq StaticSecret
  ```
  The file holds the real value, so the command got it as an environment
  variable; the observation reads `token=<secret-hidden>`, the stub's
  recorded model requests carry the masked text and never the value, and no
  server file holds the plaintext although the name is stored (the positive
  control for the glob). The run saved the state, so GET lists the name.
- **Secret in the agent's reply (`F08.secrets-agent-message`).** The stub
  answers with a text that contains the value of a secret posted to the
  conversation.
  ```sh
  MID=$(control-agent-server api POST /api/conversations \
    --json "{\"workspace\": {\"working_dir\": \"$W/message\"}, \"agent\": $MESSAGE_AGENT, \"autotitle\": false}" --expect 201 --field id)
  control-agent-server api POST "/api/conversations/$MID/secrets" --json '{"secrets": {"QA_F08_MSG": "qa-f08-message-value"}}' --expect 200
  control-agent-server conversation send "$MID" --text 'Say it.' --wait --until finished --timeout 120
  control-agent-server sink read --name qa-f08-message --expect-min 1 --expect-max 1
  control-agent-server api GET "/api/conversations/$MID/events/search" --query source=agent --query kind=MessageEvent \
    --check items len-eq 1 --check items.0.llm_message.content.0.text eq 'QA_F08_SAYS <secret-hidden> END' \
    --save F08.secrets-agent-message/message
  control-agent-server api GET "/api/conversations/$MID/agent_final_response" --check response eq 'QA_F08_SAYS <secret-hidden> END'
  control-agent-server state grep QA_F08_SAYS --glob "server/workspace/conversations/${MID//-/}/events/*"
  control-agent-server state grep qa-f08-message-value --glob 'server/**/*' --expect-none
  ```
  The model was called once and answered `QA_F08_SAYS qa-f08-message-value
  END`; the agent's `MessageEvent` and the final response read `QA_F08_SAYS
  <secret-hidden> END`, and the stored event carries the reply's marker (the
  positive control for the search) while no server file holds the value.
- **Git uses a provider token secret (`F08.secrets-git-provider`), known bug #6814.**
  A `GITHUB_TOKEN` runtime secret (a fake value), then a command that asks
  git which credentials it would send to `https://github.com`
  (`git credential fill`, no network) and never names the secret. The
  stub's second command names it, as the positive control.

  Needs: `git`
  ```sh
  GID=$(control-agent-server api POST /api/conversations \
    --json "{\"workspace\": {\"working_dir\": \"$W/gitprov\"}, \"agent\": $GITPROV_AGENT, \"autotitle\": false}" --expect 201 --field id)
  control-agent-server api POST "/api/conversations/$GID/secrets" --json '{"secrets": {"GITHUB_TOKEN": "qa-6814-token"}}' --expect 200
  control-agent-server conversation send "$GID" --text 'Run the command.' --wait --until finished --timeout 120
  control-agent-server conversation events "$GID" --kinds ObservationEvent --contains cred-done
  test "$(cat "$W/gitprov/qa-f08-named.txt")" = qa-6814-token
  control-agent-server state cat fixtures/qa-f08/gitprov/qa-f08-cred.txt --contains 'password=qa-6814-token'  # bug: content contains 'could not read Username'
  ```
  Expected: git's answer holds `password=qa-6814-token`, so an HTTPS
  `git push`, `fetch` or `clone` against `github.com` authenticates with the
  saved token although the command does not name it
  ([#6814](https://github.com/OpenHands/software-agent-sdk/issues/6814)).
  The file reads `fatal: could not read Username for
  'https://github.com': terminal prompts disabled`: the terminal exports a
  secret only into a command whose text names it (the second command, which
  does, wrote the token to `qa-f08-named.txt`), and nothing tells git to use
  the token.
- **Override a start-time secret (`F08.secrets-override`).** A conversation
  created with `QA_F08_ROT` = `qa-f08-rot-old`, then a runtime POST of a new
  value.
  ```sh
  ROT=$(control-agent-server api POST /api/conversations \
    --json "{\"workspace\": {\"working_dir\": \"$W/rotate\"}, \"agent\": $ROTATE_AGENT, \"autotitle\": false, \"secrets\": {\"QA_F08_ROT\": {\"kind\": \"StaticSecret\", \"value\": \"qa-f08-rot-old\"}}}" \
    --expect 201 --field id)
  control-agent-server api POST "/api/conversations/$ROT/secrets" --json '{"secrets": {"QA_F08_ROT": "qa-f08-rot-new"}}' \
    --expect 200 --save F08.secrets-override/post
  control-agent-server conversation send "$ROT" --text 'Run the command.' --wait --until finished --timeout 120
  test "$(cat "$W/rotate/qa-f08-rot.txt")" = qa-f08-rot-new
  ```
  The command wrote `qa-f08-rot-new`: the runtime value replaced the
  start-time one in the live registry.
- **Lookup secret (`F08.secrets-lookup`).** A runtime `LookupSecret` whose
  URL is an HTTP sink that answers `qa-f08-lookup-value`, with an
  `Authorization` header (a secret-looking name) and a plain one.
  ```sh
  LOOKUP_URL=$(control-agent-server fixture http-sink --name qa-f08-lookup-src --body qa-f08-lookup-value --print-path)
  LK=$(control-agent-server api POST /api/conversations \
    --json "{\"workspace\": {\"working_dir\": \"$W/lookup\"}, \"agent\": $LOOKUP_AGENT, \"autotitle\": false}" --expect 201 --field id)
  control-agent-server api POST "/api/conversations/$LK/secrets" \
    --json "{\"secrets\": {\"QA_F08_LOOKUP\": {\"kind\": \"LookupSecret\", \"url\": \"$LOOKUP_URL/qa-f08-secret\", \"headers\": {\"Authorization\": \"Bearer qa-f08-lookup-auth\", \"X-QA-F08\": \"qa-f08-header\"}}}}" \
    --expect 200 --check success eq true --save F08.secrets-lookup/post
  control-agent-server sink read --name qa-f08-lookup-src --expect-max 0
  control-agent-server conversation send "$LK" --text 'Run the command.' --wait --until finished --timeout 120
  test "$(cat "$W/lookup/qa-f08-lookup.txt")" = qa-f08-lookup-value
  control-agent-server sink read --name qa-f08-lookup-src --path /qa-f08-secret --contains 'Bearer qa-f08-lookup-auth' \
    --expect-min 1 --save F08.secrets-lookup/fetch
  control-agent-server sink read --name qa-f08-lookup-src --contains qa-f08-header --expect-min 1
  control-agent-server conversation events "$LK" --kinds ObservationEvent --contains 'lookup=<secret-hidden>' --save F08.secrets-lookup/observation
  control-agent-server sink read --name qa-f08-lookup --contains 'lookup=<secret-hidden>' --expect-min 1
  control-agent-server sink read --name qa-f08-lookup --contains qa-f08-lookup-value --expect-max 0
  control-agent-server api GET "/api/conversations/$LK" --check secret_registry.secret_sources.QA_F08_LOOKUP.kind eq LookupSecret \
    --check secret_registry.secret_sources.QA_F08_LOOKUP.url eq "$LOOKUP_URL/qa-f08-secret" \
    --check secret_registry.secret_sources.QA_F08_LOOKUP.headers.X-QA-F08 eq qa-f08-header \
    --check secret_registry.secret_sources.QA_F08_LOOKUP.headers.Authorization missing --save F08.secrets-lookup/get
  control-agent-server state cat "server/workspace/conversations/${LK//-/}/base_state.json" --max-chars 200 \
    --check secret_registry.secret_sources.QA_F08_LOOKUP.headers.Authorization exists --not-contains qa-f08-lookup-auth
  control-agent-server state grep qa-f08-lookup-value --glob 'server/**/*' --expect-none
  ```
  Nothing is fetched when the secret is posted. The command that names
  `QA_F08_LOOKUP` makes the server `GET` the URL with both headers and
  receive the sink's text, which the command writes to the file; the
  observation and the model's next request show `lookup=<secret-hidden>`.
  GET returns the URL and the plain header but leaves the `Authorization`
  header out, `base_state.json` keeps it as cipher text, and the fetched
  value is stored nowhere.
- **Lookup of the server's own secret (`F08.secrets-lookup-self`).** A
  secret stored with `PUT /api/settings/secrets` (the settings family's
  route, used here to arrange), then three runtime `LookupSecret`s that
  carry no headers, so no session key: the hostless URL
  `/api/settings/secrets/QA_F08_STORED`, the same URL made absolute on the
  run's address, and a hostless URL for a name that is not stored.
  ```sh
  RUN_URL=$(control-agent-server config | jq -r .url)
  control-agent-server api PUT /api/settings/secrets --json '{"name": "QA_F08_STORED", "value": "qa-f08-stored-value"}' --expect 200
  SELF=$(control-agent-server api POST /api/conversations \
    --json "{\"workspace\": {\"working_dir\": \"$W/self\"}, \"agent\": $SELF_AGENT, \"autotitle\": false}" --expect 201 --field id)
  control-agent-server api POST "/api/conversations/$SELF/secrets" \
    --json "{\"secrets\": {\"QA_F08_HOSTLESS\": {\"kind\": \"LookupSecret\", \"url\": \"/api/settings/secrets/QA_F08_STORED\"}, \"QA_F08_ABSOLUTE\": {\"kind\": \"LookupSecret\", \"url\": \"$RUN_URL/api/settings/secrets/QA_F08_STORED\"}, \"QA_F08_ABSENT\": {\"kind\": \"LookupSecret\", \"url\": \"/api/settings/secrets/QA_F08_NOT_STORED\"}}}" \
    --expect 200 --check success eq true --save F08.secrets-lookup-self/post
  control-agent-server conversation send "$SELF" --text 'Run the command.' --wait --until finished --timeout 120
  test "$(cat "$W/self/qa-f08-hostless.txt")" = qa-f08-stored-value
  test "$(cat "$W/self/qa-f08-absolute.txt")" = qa-f08-stored-value
  test -e "$W/self/qa-f08-absent.txt"
  test ! -s "$W/self/qa-f08-absent.txt"
  control-agent-server conversation events "$SELF" --kinds ObservationEvent --contains 'self=<secret-hidden>' \
    --save F08.secrets-lookup-self/observation
  control-agent-server api GET "/api/conversations/$SELF" \
    --check secret_registry.secret_sources.QA_F08_HOSTLESS.url eq "$RUN_URL/api/settings/secrets/QA_F08_STORED" \
    --check secret_registry.secret_sources.QA_F08_HOSTLESS.headers len-eq 0 \
    --check secret_registry.secret_sources.QA_F08_ABSENT.url eq "$RUN_URL/api/settings/secrets/QA_F08_NOT_STORED" \
    --save F08.secrets-lookup-self/get
  control-agent-server logs --grep 'secrets/QA_F08_STORED' --expect-none
  control-agent-server logs --grep 'QA_F08_NOT_STORED' --expect-min 1
  control-agent-server api GET /api/settings/secrets/QA_F08_STORED --auth none --expect 401 --save F08.secrets-lookup-self/no-key
  control-agent-server logs --grep 'secrets/QA_F08_STORED' --expect-min 1
  control-agent-server state grep qa-f08-stored-value --glob 'server/**/*' --expect-none
  control-agent-server api DELETE /api/settings/secrets/QA_F08_STORED --expect 200
  ```
  Both stored-name lookups give the command `qa-f08-stored-value` (masked as
  `self=<secret-hidden>` in the observation), and GET shows the hostless URL
  stored absolute on the run's address (`OH_INTERNAL_SERVER_URL`, which the
  server sets from its bound host and port). No HTTP request for
  `QA_F08_STORED` reached the server: the log has no line for that path
  until the unauthenticated GET that follows, which the server refuses with
  401 and logs (the positive control for the log check), so a header-less
  HTTP lookup could never have returned the value; the in-process resolver
  read it from the secrets store. The name that is not stored falls through
  to a real HTTP request, which the server answers 401 (logged for
  `QA_F08_NOT_STORED`), and the command gets an empty value. The
  conversation's state never holds the stored value; the bullet deletes
  the stored secret.
- **Agent Profile secret scope (`F08.secrets-profile-scope`).** An Agent
  Profile that launches with only `QA_F08_ALLOWED`; an explicit runtime grant
  then adds `QA_F08_OTHER` to this conversation without editing the saved
  profile.
  ```sh
  control-agent-server api POST /api/agent-profiles/qa-f08-scoped \
    --json '{"llm_profile_ref": "deepseek-flash", "tools": [], "secret_refs": ["QA_F08_ALLOWED"]}' --expect 201
  SCOPED_PROFILE=$(control-agent-server api GET /api/agent-profiles/qa-f08-scoped --field profile.id)
  PSC=$(control-agent-server api POST /api/conversations \
    --json "{\"workspace\": {\"working_dir\": \"$W/scoped\"}, \"agent_profile_id\": \"$SCOPED_PROFILE\", \"autotitle\": false}" \
    --expect 201 --check launched_agent_profile.secret_refs contains QA_F08_ALLOWED --field id)
  control-agent-server api POST "/api/conversations/$PSC/secrets" \
    --json '{"secrets": {"QA_F08_ALLOWED": "qa-f08-allowed-value", "QA_F08_OTHER": "qa-f08-other-value"}}' --expect 200 --check success eq true
  control-agent-server api PATCH "/api/conversations/$PSC" --json '{"tags": {"qa": "f08-scope"}}' --expect 200
  control-agent-server api GET "/api/conversations/$PSC" --check secret_registry.secret_sources.QA_F08_ALLOWED.kind eq StaticSecret \
    --check secret_registry.secret_sources.QA_F08_OTHER.kind eq StaticSecret \
    --check launched_agent_profile.secret_refs contains QA_F08_ALLOWED \
    --check launched_agent_profile.secret_refs contains QA_F08_OTHER --save F08.secrets-profile-scope/get
  control-agent-server api GET /api/agent-profiles/qa-f08-scoped --check profile.secret_refs contains QA_F08_ALLOWED \
    --check profile.secret_refs not-contains QA_F08_OTHER --save F08.secrets-profile-scope/profile
  control-agent-server api DELETE /api/agent-profiles/qa-f08-scoped --expect 200
  ```
  The POST stores both runtime secrets and extends the conversation's launched
  profile snapshot with `QA_F08_OTHER`; the saved Agent Profile still carries
  its original scoped list.
- **No cipher (`F08.secrets-no-cipher`).** A second server with neither
  `OH_SECRET_KEY` nor a session key, so it has no cipher. Its stub's key is
  also passed as `OPENAI_API_KEY`: without a cipher the agent's own
  `api_key` is redacted on save too, and the run after the restart would
  otherwise end in `error` (`LLMAuthenticationError`) before any command.
  ```sh
  NC=$(control-agent-server launch --new --no-auth --no-secret-key --name f08-nocipher --print-run \
    --env OPENAI_API_KEY=qa-stub-key)
  trap 'control-agent-server stop --run "$NC" >/dev/null' EXIT
  NC_STEP='tool:terminal:{"command":"printf %s \"$QA_F08_NC\" > qa-f08-nc.txt"}'
  NC_STUB=$(control-agent-server fixture llm-stub --run "$NC" --name qa-f08-nocipher \
    --step "$NC_STEP" --step "$FINISH" --step "$NC_STEP" --step "$FINISH" --print-path)
  N=$(control-agent-server api POST /api/conversations --run "$NC" \
    --json "{\"workspace\": {\"working_dir\": \"$W/nocipher\"}, \"agent\": {\"llm\": {\"model\": \"openai/qa-stub\", \"api_key\": \"qa-stub-key\", \"base_url\": \"$NC_STUB/v1\", \"num_retries\": 0}, \"tools\": [{\"name\": \"terminal\"}]}, \"autotitle\": false}" \
    --expect 201 --field id)
  control-agent-server api POST "/api/conversations/$N/secrets" --run "$NC" --json '{"secrets": {"QA_F08_NC": "qa-f08-nc-value"}}' \
    --expect 200 --save F08.secrets-no-cipher/post
  control-agent-server conversation send "$N" --run "$NC" --text 'Run the command.' --wait --until finished --timeout 120
  test "$(cat "$W/nocipher/qa-f08-nc.txt")" = qa-f08-nc-value
  control-agent-server state cat "server/workspace/conversations/${N//-/}/base_state.json" --run "$NC" --max-chars 200 \
    --check secret_registry.secret_sources.QA_F08_NC.value eq '**********' --not-contains qa-f08-nc-value
  control-agent-server state grep QA_F08_NC --run "$NC" --glob 'server/**/*'
  control-agent-server state grep qa-f08-nc-value --run "$NC" --glob 'server/**/*' --expect-none
  control-agent-server logs --run "$NC" --grep 'OH_SECRET_KEY was not defined' --expect-min 1
  rm "$W/nocipher/qa-f08-nc.txt"
  control-agent-server restart --run "$NC"
  control-agent-server conversation send "$N" --run "$NC" --text 'Run it again.' --wait --until finished --timeout 120
  test -e "$W/nocipher/qa-f08-nc.txt"
  test ! -s "$W/nocipher/qa-f08-nc.txt"
  control-agent-server api GET "/api/conversations/$N" --run "$NC" --check secret_registry.secret_sources.QA_F08_NC.kind eq StaticSecret \
    --check secret_registry.secret_sources.QA_F08_NC.value eq null --save F08.secrets-no-cipher/after-restart
  ```
  While the conversation lives, the command gets `qa-f08-nc-value`.
  `base_state.json` holds the redaction placeholder `**********`, never the
  value, and the log carries `OH_SECRET_KEY was not defined. Secrets will
  not be persisted between restarts.` After the restart the same command
  runs with an empty `$QA_F08_NC` (the file exists and is empty), yet GET
  still lists `QA_F08_NC`, masked like any other secret, so a client cannot
  tell that it was lost. This is the documented design (`Config.secret_key`);
  the trap stops the second server.
- **Restart with a saved secret (`F08.secrets-restart`).** `$SID` got
  `QA_F08_TOKEN` at runtime and ran a command (which saved the state) in the
  terminal bullet; restart and run the same command again.

  Requires: `F08.secrets-terminal`
  ```sh
  rm "$W/secret/qa-f08-token.txt"
  control-agent-server restart
  control-agent-server doctor
  control-agent-server conversation send "$SID" --text 'Run it again.' --wait --until finished --timeout 120
  test "$(cat "$W/secret/qa-f08-token.txt")" = qa-f08-token-value
  control-agent-server api GET "/api/conversations/$SID" --check secret_registry.secret_sources.QA_F08_TOKEN.kind eq StaticSecret \
    --save F08.secrets-restart/after-restart
  ```
  After the restart the server is healthy and `QA_F08_TOKEN` (saved
  encrypted with the run's `OH_SECRET_KEY`) is injected again.
- **Unsaved secret restart (`F08.secrets-unsaved-restart`), known bug.** One
  secret is saved by a PATCH (the positive control), a second is posted with
  nothing after it, then the server restarts.
  ```sh
  UNS=$(control-agent-server api POST /api/conversations \
    --json "{\"workspace\": {\"working_dir\": \"$W/knobs\"}, \"agent\": $OFFLINE_AGENT, \"autotitle\": false}" --expect 201 --field id)
  control-agent-server api POST "/api/conversations/$UNS/secrets" --json '{"secrets": {"QA_F08_SAVED": "qa-f08-saved-value"}}' --expect 200
  control-agent-server api PATCH "/api/conversations/$UNS" --json '{"tags": {"qa": "f08-saved"}}' --expect 200
  control-agent-server api POST "/api/conversations/$UNS/secrets" --json '{"secrets": {"QA_F08_UNSAVED": "qa-f08-unsaved-value"}}' --expect 200
  control-agent-server restart
  control-agent-server api PATCH "/api/conversations/$UNS" --json '{"tags": {"qa": "f08-after-restart"}}' --expect 200
  control-agent-server api GET "/api/conversations/$UNS" --check secret_registry.secret_sources.QA_F08_SAVED.kind eq StaticSecret
  control-agent-server api GET "/api/conversations/$UNS" --check secret_registry.secret_sources.QA_F08_UNSAVED.kind eq StaticSecret \
    --save F08.secrets-unsaved-restart/get  # bug: status eq 200 && checks.0.actual eq null && response.body.secret_registry.secret_sources.QA_F08_SAVED.kind eq StaticSecret
  ```
  Expected: both names after the restart. Today `QA_F08_SAVED` is there and
  `QA_F08_UNSAVED` is gone: the POST never reached `base_state.json` (see
  `F08.secrets-visible`) and runtime secrets are not written to `meta.json`,
  so a restart, an idle eviction (default 20 minutes) or a sandbox pause
  right after `POST .../secrets` silently drops it.

## Gotchas

- Rotating a secret with `POST /api/conversations/{id}/secrets` (`F08.secrets-override`) does not keep both values masked: after the update, output that prints the new value shows it in cleartext, and once the new value has been exported the old value is no longer masked either; both reach the persisted events. `F08.secrets-override` asserts only that the next command gets the new value. The SDK twin is `S13.secret-registry` (its rotated-secret bullet carries the same known failure) ([#7002](https://github.com/OpenHands/software-agent-sdk/issues/7002), open; fix proposed in [#7003](https://github.com/OpenHands/software-agent-sdk/pull/7003)).
- Secret values come back as `null` in GET (masked) and as cipher text in
  `base_state.json`. Without `OH_SECRET_KEY` and without a session key there
  is no cipher: secrets (and the agent's LLM `api_key`) are saved as the
  `**********` placeholder and are gone after a restart, while GET looks the
  same (`F08.secrets-no-cipher`). `launch` sets both keys; only
  `launch --no-auth --no-secret-key` gives a run without a cipher.
- A `LookupSecret` is fetched with `httpx` from inside the server process,
  so its URL must be reachable from the server, not from the client. A
  `LookupSecret` header whose name contains `authorization`, `cookie`,
  `credential`, `key`, `password`, `secret`, `session` or `token`
  (case-insensitive, `is_secret_key`) is left out of GET and encrypted at
  rest; other headers are returned as given.
- A hostless `LookupSecret` URL is made absolute when the request is
  parsed, from `OH_INTERNAL_SERVER_URL` (set by `python -m
  openhands.agent_server` from `--host`/`--port`, a wildcard bind becoming
  `127.0.0.1`; `http://127.0.0.1:8000` when unset), so GET shows the
  absolute URL. A URL on that address under `/api/settings/secrets/<name>`
  is answered in process from the secrets store
  (`local_secret_resolver.py`), never over HTTP, so it needs no session key;
  only a name the store lacks goes out as a real request, which is 401
  without a key.
- A command receives a secret only when its text mentions the secret's name
  (case-insensitive substring match); masking applies to every registered
  secret's last resolved value, wherever it appears in terminal output or
  in the text of the model's reply (`F08.secrets-agent-message`).
- Runtime secret changes made through `POST .../secrets` live only in
  `base_state.json` and are never written to `meta.json`, so a runtime secret
  survives a reload (restart, idle eviction, sandbox pause) only once a state
  save has written it to `base_state.json`; one that never got there is
  dropped. See `F08.secrets-restart` and `F08.secrets-unsaved-restart`.
- Unknown conversations answer 404 `{"detail": "Not Found"}` on the
  conversation routes.
- The event `kind` filter of `events/search` and `events/count` takes the
  bare class name or the fully qualified class path (the recipes use the
  latter, `$OBSERVATION_KIND`); see `F06.search-kind-short`.
