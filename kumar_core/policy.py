"""Fail-closed policy checks for model-proposed tool calls."""

import json
import re
from typing import Any

from .contracts import RiskLevel, ToolCall, ToolSpec


# These actions are intentionally unavailable to autonomous tools.
# Android may open a chat or dialer, but the user performs the final action.
BLOCKED_TOOL_NAMES = frozenset({
    "send", "send_message", "send_sms", "messenger_message",
    "start_call", "place_call", "messenger_call", "auto_dial",
    "payment", "make_payment", "bank_transfer", "transfer_money",
    "delete_data", "wipe_data", "type_into_secure_app",
    "read_password", "enter_password", "enter_pin", "enter_cvv",
    "read_otp", "enter_otp", "export_secrets",
})

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def validate_tool_call(call: ToolCall, spec: ToolSpec) -> str | None:
    """Return a rejection reason, or None when the call matches its schema."""
    if not isinstance(call.name, str):
        return "invalid_tool_name"
    name = call.name.strip().lower()
    if not _NAME_RE.fullmatch(name):
        return "invalid_tool_name"
    if name in BLOCKED_TOOL_NAMES:
        return "tool_forbidden_by_safety_policy"
    if name != spec.name:
        return "tool_schema_mismatch"
    if spec.risk >= RiskLevel.CRITICAL:
        return "critical_risk_tools_are_not_executable"
    if not isinstance(call.arguments, dict):
        return "arguments_must_be_an_object"

    supplied = set(call.arguments)
    allowed = set(spec.allowed_arguments)
    required = set(spec.required_arguments)
    if supplied - allowed:
        return "unknown_arguments"
    if required - supplied:
        return "missing_required_arguments"

    try:
        json.dumps(call.arguments, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return "arguments_must_be_json_serializable"

    for key, value in call.arguments.items():
        if not isinstance(key, str) or not key:
            return "invalid_argument_name"
        if isinstance(value, str) and len(value) > 4000:
            return "argument_too_long"
        if isinstance(value, (dict, list)) and len(value) > 100:
            return "argument_too_large"
        if isinstance(value, float) and (value != value or abs(value) == float("inf")):
            return "invalid_numeric_argument"
    return None


def needs_confirmation(spec: ToolSpec) -> bool:
    return spec.requires_confirmation or spec.risk >= RiskLevel.HIGH
