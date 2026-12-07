# Handoff

Done: ACPPlanEvent + ACP CLI autotitles implemented (TDD), commit pushed, PR https://github.com/nikitosl/software-agent-sdk/pull/2 (NOT merged by request; user merges after frontend integration).
Files: openhands-sdk/openhands/sdk/event/acp_plan.py (new), event/__init__.py, agent/acp_agent.py, conversation/title_utils.py, agent_server/conversation_service.py, tests (test_acp_agent.py, test_generate_title.py, test_conversation_service.py).
Verified: pre-commit on changed files passed; touched suites 901 passed, 2 failed pre-existing (TestACPFileSecretMaterialisation, same on origin/main); wider suites 13-14 pre-existing env failures identical on main.
Real CLI: with HTTPS_PROXY unset -> 'FastAPI Authorization Tests' in 11s; with the current HTTPS_PROXY the claude CLI times out (proxy broken at the time).
Not verified: codex CLI (not installed locally).
Next: user merges PR; remove worktree ../software-agent-sdk-plan-titles after merge.
