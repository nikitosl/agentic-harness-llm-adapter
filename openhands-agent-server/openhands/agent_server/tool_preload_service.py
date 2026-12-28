"""Service which warms up what the first conversation start loads."""

from __future__ import annotations

import os
import threading

from openhands.agent_server.skills_service import (
    discover_profile_skills,
    discover_public_skill_names,
)
from openhands.sdk.logger import get_logger
from openhands.sdk.skills.skill import PUBLIC_SKILLS_PATH_ENV


_logger = get_logger(__name__)


def _warm_first_conversation() -> None:
    """Load what the first conversation start would otherwise load inline."""
    try:
        # litellm imports this lazily on the first completion through an
        # OpenAI-compatible client.
        import openai.resources.chat  # noqa: F401

        # Only a local extensions copy: never add a clone to every startup.
        if os.environ.get(PUBLIC_SKILLS_PATH_ENV):
            discover_profile_skills()
            discover_public_skill_names()
    except Exception:
        _logger.debug("First-conversation warm-up failed", exc_info=True)


class ToolPreloadService:
    """Service which warms up imports, reducing time to start the first
    conversation"""

    running: bool = False

    async def start(self) -> bool:
        """Start the warm-up in the background."""

        # Skip if already running
        if self.running:
            return True

        self.running = True
        threading.Thread(
            target=_warm_first_conversation,
            name="first-conversation-warmup",
            daemon=True,
        ).start()
        return True

    async def stop(self) -> None:
        """Stop the warm-up service."""
        self.running = False

    def is_running(self) -> bool:
        """Check if the warm-up service is running."""
        return self.running
