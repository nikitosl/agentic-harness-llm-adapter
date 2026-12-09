from importlib import import_module
from typing import Any


_EXPORT_MODULES = {
    "SecurityAnalysis": "openhands.sdk.security.analyzer",
    "SecurityAnalyzerBase": "openhands.sdk.security.analyzer",
    "SecurityRisk": "openhands.sdk.security.risk",
    "AlwaysConfirm": "openhands.sdk.security.confirmation_policy",
    "ConfirmationPolicyBase": "openhands.sdk.security.confirmation_policy",
    "ConfirmRisky": "openhands.sdk.security.confirmation_policy",
    "NeverConfirm": "openhands.sdk.security.confirmation_policy",
    "PatternSecurityAnalyzer": "openhands.sdk.security.defense_in_depth",
    "PolicyRailSecurityAnalyzer": "openhands.sdk.security.defense_in_depth",
    "EnsembleSecurityAnalyzer": "openhands.sdk.security.ensemble",
    "GraySwanAnalyzer": "openhands.sdk.security.grayswan",
    "LLMSecurityAnalyzer": "openhands.sdk.security.llm_analyzer",
    "ToolShieldLLMSecurityAnalyzer": ("openhands.sdk.security.toolshield_llm_analyzer"),
    "auto_detect_safety_experiences": "openhands.sdk.security.toolshield_helpers",
    "default_safety_experiences": "openhands.sdk.security.toolshield_helpers",
    "detect_active_mcp_tools": "openhands.sdk.security.toolshield_helpers",
    "load_safety_experiences": "openhands.sdk.security.toolshield_helpers",
    "mcp_tools_from_config": "openhands.sdk.security.toolshield_helpers",
    "safety_experiences_for_mcp_config": ("openhands.sdk.security.toolshield_helpers"),
}


def register_builtin_analyzers() -> None:
    """Load discriminated analyzer variants after the SDK's tool and event types."""
    for module in (
        "defense_in_depth",
        "ensemble",
        "grayswan",
        "llm_analyzer",
        "toolshield_llm_analyzer",
    ):
        import_module(f"openhands.sdk.security.{module}")


def __getattr__(name: str) -> Any:
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = vars(import_module(module_name))[name]
    globals()[name] = value
    return value


__all__ = [
    "SecurityRisk",
    "SecurityAnalysis",
    "SecurityAnalyzerBase",
    "LLMSecurityAnalyzer",
    "ToolShieldLLMSecurityAnalyzer",
    "auto_detect_safety_experiences",
    "default_safety_experiences",
    "detect_active_mcp_tools",
    "load_safety_experiences",
    "mcp_tools_from_config",
    "safety_experiences_for_mcp_config",
    "GraySwanAnalyzer",
    "PatternSecurityAnalyzer",
    "PolicyRailSecurityAnalyzer",
    "EnsembleSecurityAnalyzer",
    "ConfirmationPolicyBase",
    "AlwaysConfirm",
    "NeverConfirm",
    "ConfirmRisky",
]
