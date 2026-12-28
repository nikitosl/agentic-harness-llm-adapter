"""Regression tests for ACP tool call content truncation.

Covers:
- _serialize_tool_content truncates text blocks to MAX_ACP_CONTENT_CHARS
- _emit_tool_call_event (via _serialize_tool_content) preserves non-text blocks
"""

from __future__ import annotations

import unittest

from openhands.sdk.agent.acp_agent import MAX_ACP_CONTENT_CHARS, _serialize_tool_content


class TestSerializeToolContentTruncation(unittest.TestCase):
    def test_short_text_is_not_truncated(self) -> None:
        content = [{"type": "text", "text": "short"}]
        result = _serialize_tool_content(content)
        assert result is not None
        self.assertEqual(result[0]["text"], "short")

    def test_long_text_is_truncated_to_max(self) -> None:
        long_text = "x" * (MAX_ACP_CONTENT_CHARS + 5_000)
        content = [{"type": "text", "text": long_text}]
        result = _serialize_tool_content(content)
        assert result is not None
        self.assertLessEqual(len(result[0]["text"]), MAX_ACP_CONTENT_CHARS + 200)

    def test_non_text_blocks_are_not_modified(self) -> None:
        big_data = "y" * (MAX_ACP_CONTENT_CHARS + 1_000)
        content = [{"type": "image_url", "url": big_data}]
        result = _serialize_tool_content(content)
        assert result is not None
        self.assertEqual(result[0]["url"], big_data)

    def test_none_content_returns_none(self) -> None:
        self.assertIsNone(_serialize_tool_content(None))

    def test_empty_content_returns_none(self) -> None:
        self.assertIsNone(_serialize_tool_content([]))

    def test_mixed_blocks_only_truncates_text(self) -> None:
        long_text = "a" * (MAX_ACP_CONTENT_CHARS + 1_000)
        big_url = "b" * (MAX_ACP_CONTENT_CHARS + 1_000)
        content = [
            {"type": "text", "text": long_text},
            {"type": "image_url", "url": big_url},
        ]
        result = _serialize_tool_content(content)
        assert result is not None
        self.assertLessEqual(len(result[0]["text"]), MAX_ACP_CONTENT_CHARS + 200)
        self.assertEqual(len(result[1]["url"]), MAX_ACP_CONTENT_CHARS + 1_000)

    def test_pydantic_model_content_is_serialized(self) -> None:
        """Blocks with model_dump() are serialized before the truncation check."""

        class FakeBlock:
            def model_dump(self, **_kwargs: object) -> dict:
                return {"type": "text", "text": "hello"}

        result = _serialize_tool_content([FakeBlock()])
        assert result is not None
        self.assertEqual(result[0]["text"], "hello")


if __name__ == "__main__":
    unittest.main()
