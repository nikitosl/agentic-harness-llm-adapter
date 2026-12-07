# ACP plan event + CLI auto titles

Outcome: (1) ACP AgentPlanUpdate (main session) -> persisted `ACPPlanEvent` {kind, source=agent, entries[{content,status,priority}]}, masked. (2) Autotitle for ACPAgent without title_llm_profile -> one-shot CLI (`claude -p --model haiku` / `codex exec -m gpt-5.4-mini`) using stored `prompt`, 60s timeout, cleaned, <=3 words; failure -> title unset.
Non-goals: frontend, codex/claude data-dir isolation or secret-registry env for the CLI call, PR merge.
Steps / verification:
1. Tests for ACPPlanEvent emission/serialization (tests/sdk/agent/test_acp_agent.py) -> fail, implement, pass.
2. Tests for title CLI helpers (tests/sdk/conversation/test_generate_title.py) and AutoTitleSubscriber ACP branch (tests/agent_server/test_conversation_service.py) -> fail, implement, pass.
3. pre-commit on changed files; pytest suites touched.
4. Commit, push, PR (no merge).
Done when: tests + pre-commit green, PR open.
