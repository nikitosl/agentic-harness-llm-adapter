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

## CI Execution

`.github/workflows/tests.yml` runs every suite on `macos-latest` for each push
to `main` and each pull request. Live ACP tests (`-m acp_live`) are deselected
by default and run only on demand.
