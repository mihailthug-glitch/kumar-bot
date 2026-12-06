import asyncio
import unittest

from kumar_core import (
    DecisionParseError,
    RiskLevel,
    ToolCall,
    ToolRegistry,
    ToolSpec,
    parse_decision,
)


class DecisionParserTests(unittest.TestCase):
    def test_parses_plain_and_fenced_json(self):
        decision = parse_decision(
            '```json\n{"say":"Готово","actions":[{"type":"open_app","name":"YouTube"}],"continue":false,"remember":[]}\n```'
        )
        self.assertEqual(decision.say, "Готово")
        self.assertEqual(decision.actions[0].name, "open_app")
        self.assertEqual(decision.actions[0].arguments, {"name": "YouTube"})

    def test_rejects_non_json(self):
        with self.assertRaises(DecisionParseError):
            parse_decision("Просто текст без JSON")

    def test_rejects_too_many_actions(self):
        raw = '{"say":"ok","actions":' + str([{"type": "x"}] * 9).replace("'", '"') + '}'
        with self.assertRaises(DecisionParseError):
            parse_decision(raw)

    def test_rejects_invalid_action_shape(self):
        with self.assertRaises(DecisionParseError):
            parse_decision('{"say":"ok","actions":[{"name":"open_app"}]}')


class ToolRegistryTests(unittest.IsolatedAsyncioTestCase):
    async def test_executes_registered_low_risk_tool(self):
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="open_app",
                description="Open an installed app",
                required_arguments=("name",),
                allowed_arguments=("name",),
            ),
            lambda name: {"opened": name},
        )
        result = await registry.execute(ToolCall("open_app", {"name": "YouTube"}))
        self.assertTrue(result.ok)
        self.assertEqual(result.result, {"opened": "YouTube"})

    async def test_high_risk_tool_requires_approval(self):
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="delete_local_file",
                description="Delete a user-selected file",
                required_arguments=("path",),
                allowed_arguments=("path",),
                risk=RiskLevel.HIGH,
            ),
            lambda path: path,
        )
        call = ToolCall("delete_local_file", {"path": "/tmp/example"})
        pending = await registry.execute(call)
        self.assertEqual(pending.status, "needs_confirmation")
        approved = await registry.execute(call, approved=True)
        self.assertTrue(approved.ok)

    async def test_unknown_tool_is_never_executed(self):
        registry = ToolRegistry()
        result = await registry.execute(ToolCall("run_shell", {"command": "id"}))
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.reason, "unknown_tool")

    async def test_message_and_call_actions_are_blocked(self):
        registry = ToolRegistry()
        with self.assertRaises(ValueError):
            registry.register(
                ToolSpec(
                    name="send_message",
                    description="Send a message",
                    allowed_arguments=("text",),
                ),
                lambda text: text,
            )
        with self.assertRaises(ValueError):
            registry.register(
                ToolSpec(
                    name="messenger_call",
                    description="Start a call",
                ),
                lambda: True,
            )

    async def test_rejects_unknown_arguments(self):
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="open_chat",
                description="Open a chat for user confirmation",
                required_arguments=("contact",),
                allowed_arguments=("contact",),
            ),
            lambda contact: contact,
        )
        result = await registry.execute(
            ToolCall("open_chat", {"contact": "Alex", "send": True})
        )
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.reason, "unknown_arguments")

    async def test_supports_async_handlers(self):
        registry = ToolRegistry()

        async def handler(value):
            await asyncio.sleep(0)
            return value.upper()

        registry.register(
            ToolSpec(
                name="echo",
                description="Test async handler",
                required_arguments=("value",),
                allowed_arguments=("value",),
            ),
            handler,
        )
        result = await registry.execute(ToolCall("echo", {"value": "kumar"}))
        self.assertEqual(result.result, "KUMAR")


if __name__ == "__main__":
    unittest.main()
