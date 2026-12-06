"""Typed contracts shared by Kumar Core modules."""

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Mapping


class RiskLevel(IntEnum):
    LOW = 0
    MEDIUM = 1
    HIGH = 2
    CRITICAL = 3


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    required_arguments: tuple[str, ...] = ()
    allowed_arguments: tuple[str, ...] = ()
    risk: RiskLevel = RiskLevel.LOW
    requires_confirmation: bool = False


@dataclass(frozen=True)
class ToolResult:
    tool_name: str
    status: str
    result: Any = None
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "success"


@dataclass(frozen=True)
class AssistantDecision:
    say: str
    actions: tuple[ToolCall, ...] = ()
    continue_conversation: bool = False
    remember: tuple[Any, ...] = ()
