"""Unit tests for the prompt-registry typed core (``section.py``).

These exercise the pure data types only -- no agent, no I/O.
"""

import pytest
from pydantic import ValidationError

from openhands.sdk.context.prompts.section import (
    CacheTier,
    PromptContext,
    PromptSection,
)

from ._fakes import FakeSection


def test_cache_tier_values() -> None:
    assert CacheTier.STATIC.value == "static"
    assert CacheTier.DYNAMIC.value == "dynamic"
    assert set(CacheTier) == {CacheTier.STATIC, CacheTier.DYNAMIC}


def test_prompt_context_defaults() -> None:
    ctx = PromptContext()
    assert ctx.now is None
    assert ctx.repo_skills == ()
    assert ctx.available_skills_prompt is None
    assert ctx.custom_suffix is None
    assert ctx.memory_context is None
    assert ctx.secret_infos == ()


def test_prompt_context_is_frozen() -> None:
    ctx = PromptContext(custom_suffix="a")
    with pytest.raises(ValidationError):
        ctx.custom_suffix = "b"  # type: ignore[misc]


def test_fake_section_satisfies_protocol() -> None:
    section = FakeSection(name="stub", cache_tier=CacheTier.STATIC, text="hello")
    assert isinstance(section, PromptSection)
    ctx = PromptContext()
    assert section.guard(ctx) is True
    assert section.render(ctx) == "hello"
