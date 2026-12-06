"""Strict parser for structured model decisions."""

import json
from typing import Any

from .contracts import AssistantDecision, ToolCall

MAX_ACTIONS = 8
MAX_MEMORY_ITEMS = 10
MAX_SAY_LENGTH = 2000


class DecisionParseError(ValueError):
    pass


def _extract_json(raw: str) -> dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip():
        raise DecisionParseError("empty_model_response")
    if len(raw) > 50000:
        raise DecisionParseError("model_response_too_large")
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3].strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise DecisionParseError("model_response_is_not_json")
    try:
        payload = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise DecisionParseError("model_response_contains_invalid_json") from exc
    if not isinstance(payload, dict):
        raise DecisionParseError("model_decision_must_be_an_object")
    return payload


def parse_decision(raw: str) -> AssistantDecision:
    payload = _extract_json(raw)
    say = payload.get("say", "")
    if not isinstance(say, str):
        raise DecisionParseError("say_must_be_text")
    say = say[:MAX_SAY_LENGTH]

    raw_actions = payload.get("actions", [])
    if not isinstance(raw_actions, list):
        raise DecisionParseError("actions_must_be_a_list")
    if len(raw_actions) > MAX_ACTIONS:
        raise DecisionParseError("too_many_actions")

    actions: list[ToolCall] = []
    for item in raw_actions:
        if not isinstance(item, dict):
            raise DecisionParseError("each_action_must_be_an_object")
        if "type" in item:
            name = item.get("type")
            arguments = {key: value for key, value in item.items() if key != "type"}
        else:
            name = item.get("name")
            arguments = {key: value for key, value in item.items() if key != "name"}
        if not isinstance(name, str) or not name.strip():
            raise DecisionParseError("action_type_is_required")
        actions.append(ToolCall(name=name.strip().lower(), arguments=arguments))

    raw_memory = payload.get("remember", [])
    if not isinstance(raw_memory, list):
        raise DecisionParseError("remember_must_be_a_list")
    remember_items = []
    for item in raw_memory[:MAX_MEMORY_ITEMS]:
        if isinstance(item, str):
            if item.strip():
                remember_items.append(item.strip()[:500])
        elif isinstance(item, dict):
            remember_items.append(dict(item))
        else:
            raise DecisionParseError("remember_items_must_be_text_or_objects")
    remember = tuple(remember_items)

    keep_going = payload.get("continue", False)
    if not isinstance(keep_going, bool):
        raise DecisionParseError("continue_must_be_boolean")

    return AssistantDecision(
        say=say,
        actions=tuple(actions),
        continue_conversation=keep_going,
        remember=remember,
    )
