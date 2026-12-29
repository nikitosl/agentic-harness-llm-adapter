from pydantic import Field, computed_field
from rich.text import Text

from openhands.sdk.event.base import N_CHAR_PREVIEW, LLMConvertibleEvent
from openhands.sdk.event.types import SourceType
from openhands.sdk.llm import Message, TextContent


class SystemPromptEvent(LLMConvertibleEvent):
    """System prompt added by the agent.

    The system prompt can optionally include dynamic context that varies between
    conversations. When ``dynamic_context`` is provided, it is included as a
    second content block in the same system message. Cache markers are NOT
    applied here - they are applied by ``LLM._apply_prompt_caching()`` when
    caching is enabled, ensuring provider-specific cache control is only added
    when appropriate.

    Attributes:
        system_prompt: The static system prompt text (cacheable across conversations)
        dynamic_context: Optional per-conversation context (hosts, repo info, etc.)
            Sent as a second TextContent block inside the system message.
    """

    _retired_fields = frozenset({"tools"})

    source: SourceType = "agent"
    system_prompt: TextContent = Field(..., description="The system prompt text")
    dynamic_context: TextContent | None = Field(
        default=None,
        description=(
            "Optional dynamic per-conversation context (runtime info, repo context, "
            "secrets). When provided, this is included as a second content block in "
            "the system message (not cached)."
        ),
    )

    # Not `deprecated=`: pydantic would then warn on every serialization.
    # The schema declares an array that cannot hold anything, not untyped items.
    @computed_field(
        description="Always empty. Sent only because released SDKs, such as "
        "the one Canvas automation runs use, require it when reading the event.",
        json_schema_extra={
            "items": {"type": "object", "additionalProperties": False},
            "maxItems": 0,
        },
    )
    @property
    def tools(self) -> list:
        return []

    @property
    def visualize(self) -> Text:
        """Return Rich Text representation of this system prompt event."""
        content = Text()
        content.append("System Prompt:\n", style="bold")
        content.append(self.system_prompt.text)
        if self.dynamic_context:
            content.append("\n\nDynamic Context:\n", style="bold italic")
            content.append(self.dynamic_context.text)
        return content

    def to_llm_message(self) -> Message:
        """Convert to a single system LLM message.

        When ``dynamic_context`` is present the message contains two content
        blocks: the static prompt followed by the dynamic context. Cache markers
        are NOT applied here - they are applied by ``LLM._apply_prompt_caching()``
        when caching is enabled, which marks the static block (index 0) and leaves
        the dynamic block (index 1) unmarked for cross-conversation cache sharing.
        """
        if self.dynamic_context:
            return Message(
                role="system", content=[self.system_prompt, self.dynamic_context]
            )
        return Message(role="system", content=[self.system_prompt])

    def __str__(self) -> str:
        """Plain text string representation for SystemPromptEvent."""
        base_str = f"{self.__class__.__name__} ({self.source})"
        prompt_preview = (
            self.system_prompt.text[:N_CHAR_PREVIEW] + "..."
            if len(self.system_prompt.text) > N_CHAR_PREVIEW
            else self.system_prompt.text
        )
        context_info = ""
        if self.dynamic_context:
            context_info = (
                f"\n  Dynamic Context: {len(self.dynamic_context.text)} chars"
            )
        return f"{base_str}\n  System: {prompt_preview}{context_info}"
