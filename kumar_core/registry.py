"""Explicit allow-list registry for executable tools."""

import inspect
import re
from typing import Any, Callable

from .contracts import RiskLevel, ToolCall, ToolResult, ToolSpec
from .policy import BLOCKED_TOOL_NAMES, needs_confirmation, validate_tool_call

ToolHandler = Callable[..., Any]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, tuple[ToolSpec, ToolHandler]] = {}

    def register(self, spec: ToolSpec, handler: ToolHandler) -> None:
        if not isinstance(spec, ToolSpec) or not isinstance(spec.name, str):
            raise TypeError("tool_spec_is_invalid")
        name = spec.name.strip().lower()
        if name in BLOCKED_TOOL_NAMES:
            raise ValueError("tool_forbidden_by_safety_policy")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name) or name != spec.name or name in self._tools:
            raise ValueError("invalid_or_duplicate_tool")
        if not isinstance(spec.description, str) or not spec.description.strip():
            raise ValueError("tool_description_is_required")
        if len(set(spec.allowed_arguments)) != len(spec.allowed_arguments):
            raise ValueError("duplicate_tool_arguments")
        if not set(spec.required_arguments).issubset(set(spec.allowed_arguments)):
            raise ValueError("required_arguments_must_be_allowed")
        if any(not isinstance(arg, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", arg) for arg in spec.allowed_arguments):
            raise ValueError("invalid_tool_argument_name")
        if not isinstance(spec.risk, RiskLevel):
            raise ValueError("tool_risk_level_is_invalid")
        if spec.risk >= RiskLevel.CRITICAL:
            raise ValueError("critical_risk_tools_cannot_be_registered")
        if not callable(handler):
            raise TypeError("tool_handler_must_be_callable")
        self._tools[name] = (spec, handler)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "required_arguments": list(spec.required_arguments),
                "allowed_arguments": list(spec.allowed_arguments),
                "risk": spec.risk.name.lower(),
                "requires_confirmation": needs_confirmation(spec),
            }
            for spec, _ in self._tools.values()
        ]

    async def execute(self, call: ToolCall, *, approved: bool = False) -> ToolResult:
        if not isinstance(call, ToolCall) or not isinstance(call.name, str):
            return ToolResult("invalid", "blocked", reason="invalid_tool_call")
        name = call.name.strip().lower()
        registered = self._tools.get(name)
        if registered is None:
            return ToolResult(name, "blocked", reason="unknown_tool")

        spec, handler = registered
        rejection = validate_tool_call(call, spec)
        if rejection:
            return ToolResult(name, "blocked", reason=rejection)
        if needs_confirmation(spec) and not approved:
            return ToolResult(name, "needs_confirmation", reason="explicit_user_approval_required")

        try:
            result = handler(**dict(call.arguments))
            if inspect.isawaitable(result):
                result = await result
            return ToolResult(name, "success", result=result)
        except Exception:
            # Do not expose stack traces, secrets, or provider internals to the model.
            return ToolResult(name, "error", reason="tool_execution_failed")
