from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Self

from openhands.sdk.agent.base import AgentBase
from openhands.sdk.conversation.types import (
    ConversationCallbackType,
    ConversationID,
    ConversationTokenCallbackType,
    StuckDetectionThresholds,
    TraceMetadataValue,
)
from openhands.sdk.conversation.visualizer import (
    ConversationVisualizerBase,
    DefaultConversationVisualizer,
)
from openhands.sdk.hooks import HookConfig
from openhands.sdk.logger import get_logger
from openhands.sdk.plugin import PluginSource
from openhands.sdk.secret import SecretValue
from openhands.sdk.tool.client_tool import ClientToolSpec
from openhands.sdk.workspace import LocalWorkspace


if TYPE_CHECKING:
    from openhands.sdk.conversation.impl.local_conversation import LocalConversation

logger = get_logger(__name__)


class Conversation:
    """Factory for a :class:`LocalConversation` that runs the agent in-process.

    Example:
        ```python
        from openhands.sdk import ACPAgentSettings, Conversation
        from openhands.sdk.plugin import PluginSource

        agent = ACPAgentSettings(acp_server="codex").create_agent()
        conversation = Conversation(
            agent=agent,
            workspace="./workspace",
            plugins=[PluginSource(source="github:org/security-plugin", ref="v1.0")],
        )
        conversation.send_message("Hello!")
        conversation.run()
        ```
    """

    def __new__(
        cls: type[Self],
        agent: AgentBase,
        *,
        workspace: str | Path | LocalWorkspace = "workspace/project",
        plugins: list[PluginSource] | None = None,
        persistence_dir: str | Path | None = None,
        conversation_id: ConversationID | None = None,
        callbacks: list[ConversationCallbackType] | None = None,
        token_callbacks: list[ConversationTokenCallbackType] | None = None,
        hook_config: HookConfig | None = None,
        max_iteration_per_run: int = 500,
        max_budget_per_run: float | None = None,
        stuck_detection: bool = True,
        stuck_detection_thresholds: (
            StuckDetectionThresholds | Mapping[str, int] | None
        ) = None,
        visualizer: (
            type[ConversationVisualizerBase] | ConversationVisualizerBase | None
        ) = DefaultConversationVisualizer,
        secrets: dict[str, SecretValue] | dict[str, str] | None = None,
        delete_on_close: bool = True,
        tags: dict[str, str] | None = None,
        user_id: str | None = None,
        client_tools: list[ClientToolSpec] | None = None,
        observability_metadata: dict[str, TraceMetadataValue] | None = None,
        observability_tags: list[str] | None = None,
        observability_span_name: str = "conversation",
        observability_parent_span_context: str | None = None,
    ) -> "LocalConversation":
        from openhands.sdk.conversation.impl.local_conversation import LocalConversation

        return LocalConversation(
            agent=agent,
            plugins=plugins,
            conversation_id=conversation_id,
            callbacks=callbacks,
            token_callbacks=token_callbacks,
            hook_config=hook_config,
            max_iteration_per_run=max_iteration_per_run,
            max_budget_per_run=max_budget_per_run,
            stuck_detection=stuck_detection,
            stuck_detection_thresholds=stuck_detection_thresholds,
            visualizer=visualizer,
            workspace=workspace,
            persistence_dir=persistence_dir,
            secrets=secrets,
            delete_on_close=delete_on_close,
            tags=tags,
            user_id=user_id,
            client_tools=client_tools,
            observability_metadata=observability_metadata,
            observability_tags=observability_tags,
            observability_span_name=observability_span_name,
            observability_parent_span_context=observability_parent_span_context,
        )
