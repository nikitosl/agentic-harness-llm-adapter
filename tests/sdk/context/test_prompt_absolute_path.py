"""Tests for absolute path support in render_template."""

import os
import tempfile

import pytest

from openhands.sdk.context.prompts.prompt import render_template


def test_render_template_with_relative_path():
    """Test that render_template resolves a relative name against prompt_dir.

    The built-in .j2 templates were ported into the prompt registry, so this uses a
    throwaway template in a temp dir to exercise relative-path resolution.
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        template_name = "relative_template.j2"
        with open(os.path.join(tmp_dir, template_name), "w") as f:
            f.write("Relative render of {{ subject }}.")

        result = render_template(
            prompt_dir=tmp_dir,
            template_name=template_name,
            subject="a template",
        )

    assert result == "Relative render of a template."


def test_render_template_with_absolute_path():
    """Test that render_template works with absolute paths."""
    # Create a temporary template file
    with tempfile.NamedTemporaryFile(mode="w", suffix=".j2", delete=False) as tmp_file:
        tmp_file.write("Hello {{ name }}! This is a test template.")
        tmp_path = tmp_file.name

    try:
        # Render using absolute path
        result = render_template(
            prompt_dir="/unused/dir",  # This should be ignored for absolute paths
            template_name=tmp_path,
            name="World",
        )

        assert result == "Hello World! This is a test template."
    finally:
        # Clean up
        os.unlink(tmp_path)


def test_render_template_with_nonexistent_absolute_path():
    """Test render_template raises error for nonexistent absolute path."""  # noqa: E501
    nonexistent_path = "/nonexistent/directory/template.j2"

    with pytest.raises(FileNotFoundError, match="Prompt file"):
        render_template(
            prompt_dir="/unused/dir",
            template_name=nonexistent_path,
            name="Test",
        )


def test_render_template_with_nonexistent_relative_path():
    """Test render_template raises error for nonexistent relative path."""  # noqa: E501
    with tempfile.TemporaryDirectory() as tmp_dir:
        with pytest.raises(FileNotFoundError, match="Prompt file"):
            render_template(
                prompt_dir=tmp_dir,
                template_name="nonexistent_template.j2",
                name="Test",
            )
