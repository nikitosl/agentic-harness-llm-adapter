---
title: OpenHands Agent SDK Tests
description: Test suite structure and execution strategy for this macOS-only fork of the OpenHands Agent SDK.
---

# OpenHands Agent SDK Tests

This directory contains the test suite for the OpenHands Agent SDK.

## Test Structure

```
tests/
├── agent_server/  # Agent Server unit tests
├── cross/         # Cross-package tests
├── fixtures/      # Shared test data
├── sdk/           # SDK unit tests
└── tools/         # Tools unit tests
```

## Running

There is no CI: run the suites locally on macOS with
`uv run python -m pytest tests/sdk tests/tools tests/agent_server tests/cross`. Live ACP tests (`-m acp_live`) are deselected
by default and run only on demand.
