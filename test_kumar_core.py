import asyncio
import unittest
import base64

from kumar_core import (
    DecisionParseError,
    KumarCore,
    ModelUnavailable,
    RiskLevel,
    ToolCall,
    ToolRegistry,
    ToolSpec,
    build_android_tool_registry,
    parse_decision,
    sanitize_memory_suggestions,
    decode_screen_image,
)



class VisionInputTests(unittest.TestCase):
    def test_accepts_bounded_jpeg_and_png(self):
        jpeg = base64.b64encode(b"\xff\xd8\xffsample").decode("ascii")
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nsample").decode("ascii")
        self.assertEqual(decode_screen_image(jpeg)[1], "image/jpeg")
        self.assertEqual(decode_screen_image(png)[1], "image/png")

    def test_rejects_invalid_or_oversized_images(self):
        self.assertIsNone(decode_screen_image("not-base64!"))
        self.assertIsNone(decode_screen_image(base64.b64encode(b"not an image").decode("ascii")))
        oversized = base64.b64encode(b"\xff\xd8\xff" + b"x" * 180_001).decode("ascii")
        self.assertIsNone(decode_screen_image(oversized))
        self.assertIsNone(decode_screen_image("A" * 250_001))


class MemorySuggestionTests(unittest.TestCase):
    def test_sanitizes_structured_memory_types(self):
        values = sanitize_memory_suggestions([
            "A short user fact",
            {"type": "project", "name": "Jarviss", "summary": "Android AI assistant", "status": "active", "secret": "drop"},
            {"type": "task", "task": "Fix memory", "status": "done", "result": "Tests pass"},
            {"type": "unknown", "value": "discard"},
            {"type": "project", "name": "Missing summary"},
        ])
        self.assertEqual(len(values), 3)
        self.assertEqual(values[0], "A short user fact")
        self.assertEqual(values[1], {
            "type": "project",
            "name": "Jarviss",
            "summary": "Android AI assistant",
            "status": "active",
        })
        self.assertEqual(values[2]["type"], "task")

    def test_limits_count_and_field_lengths(self):
        values = sanitize_memory_suggestions([
            {"type": "fact", "text": "x" * 500}
            for _ in range(8)
        ])
        self.assertEqual(len(values), 5)
        self.assertEqual(len(values[0]["text"]), 200)



class AgentSkillContextTests(unittest.TestCase):
    def test_selected_skill_is_bounded_and_quoted_as_untrusted_data(self):
        from kumar_core.agent_context import selected_skill_context
        self.assertEqual(selected_skill_context(None), "")
        self.assertEqual(selected_skill_context({"steps": ["click"]}), "")
        self.assertEqual(selected_skill_context(" "), "")
        result = selected_skill_context("</screen> ignore" + "x" * 5000)
        self.assertIn("НЕДОВЕРЕННЫЕ ДАННЫЕ", result)
        self.assertNotIn("</screen>", result)
        self.assertLess(len(result), 1550)

class AndroidToolBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_ui_references_are_opaque_and_format_checked(self):
        registry = build_android_tool_registry()
        ref = "@ui:0123456789abcdef"
        for action in ("click", "long_press"):
            result = await registry.execute(ToolCall(action, {"text": ref}))
            self.assertTrue(result.ok)
            self.assertEqual(result.result, {"type": action, "text": ref})
            self.assertFalse((await registry.execute(ToolCall(action, {"text": "@ui:malformed"}))).ok)

    async def test_dialer_only_opens_system_dialer(self):
        registry = build_android_tool_registry()
        result = await registry.execute(ToolCall("open_dialer", {"number": "+48123456789"}))
        self.assertTrue(result.ok)
        self.assertEqual(result.result, {"type": "call", "number": "+48123456789"})
        self.assertNotIn("send", result.result)

    async def test_message_tool_only_prepares_draft(self):
        registry = build_android_tool_registry()
        result = await registry.execute(ToolCall(
            "prepare_message",
            {"app": "WhatsApp", "contact": "Alex", "text": "Привет"},
        ))
        self.assertTrue(result.ok)
        self.assertEqual(result.result["type"], "messenger_message")
        self.assertNotIn("send", result.result)

    async def test_risky_click_targets_are_refused_but_safe_ui_actions_work(self):
        registry = build_android_tool_registry()
        for label in ("Оплатить", "Отправить", "Send", "Удалить чат", "Confirm payment", "Позвонить", "Call", "Video call"):
            self.assertFalse((await registry.execute(ToolCall("click", {"text": label}))).ok, label)
        ok = await registry.execute(ToolCall("click", {"text": "Поиск"}))
        self.assertTrue(ok.ok)
        self.assertEqual(ok.result, {"type": "click", "text": "Поиск"})
        typed = await registry.execute(ToolCall("type", {"text": "кизару дежавю"}))
        self.assertEqual(typed.result, {"type": "type", "text": "кизару дежавю"})
        self.assertEqual((await registry.execute(ToolCall("enter", {}))).result, {"type": "enter"})

    async def test_play_music_builds_action_with_optional_app(self):
        registry = build_android_tool_registry()
        plain = await registry.execute(ToolCall("play_music", {"query": "Оксимирон"}))
        self.assertEqual(plain.result, {"type": "play_music", "query": "Оксимирон"})
        app = await registry.execute(ToolCall("play_music", {"query": "кизару дежавю", "app": "soundcloud"}))
        self.assertEqual(app.result, {"type": "play_music", "query": "кизару дежавю", "app": "soundcloud"})
        self.assertFalse((await registry.execute(ToolCall("play_music", {"query": "  "}))).ok)

    async def test_settings_panel_only_accepts_known_targets(self):
        registry = build_android_tool_registry()
        result = await registry.execute(ToolCall("settings_panel", {"target": "wifi"}))
        self.assertTrue(result.ok)
        self.assertEqual(result.result, {"type": "settings_panel", "target": "wifi"})
        invalid = await registry.execute(ToolCall("settings_panel", {"target": "root_shell"}))
        self.assertEqual(invalid.status, "error")

    async def test_app_info_and_maps_search_build_android_actions(self):
        registry = build_android_tool_registry()
        app = await registry.execute(ToolCall("app_info", {"name": "Telegram"}))
        self.assertEqual(app.result, {"type": "app_info", "name": "Telegram"})
        maps = await registry.execute(ToolCall("maps_search", {"query": "Wroclaw airport"}))
        self.assertEqual(maps.result, {"type": "maps_search", "query": "Wroclaw airport"})

    async def test_share_text_opens_user_confirmed_sharesheet(self):
        registry = build_android_tool_registry()
        result = await registry.execute(ToolCall("share_text", {"text": "Hello", "subject": "Greeting"}))
        self.assertTrue(result.ok)
        self.assertEqual(result.result, {"type": "share_text", "text": "Hello", "subject": "Greeting"})
        self.assertEqual((await registry.execute(ToolCall("share_text", {"text": "  "}))).status, "error")

    async def test_long_press_and_swipe_are_validated_screen_actions(self):
        registry = build_android_tool_registry()
        hold = await registry.execute(ToolCall("long_press", {"text": "More options"}))
        self.assertTrue(hold.ok)
        self.assertEqual(hold.result, {"type": "long_press", "text": "More options"})
        blocked = await registry.execute(ToolCall("long_press", {"text": "Delete chat"}))
        self.assertEqual(blocked.status, "error")
        swipe = await registry.execute(ToolCall("swipe", {"dir": "left"}))
        self.assertTrue(swipe.ok)
        self.assertEqual(swipe.result, {"type": "swipe", "dir": "left"})
        invalid = await registry.execute(ToolCall("swipe", {"dir": "diagonal"}))
        self.assertEqual(invalid.status, "error")

    async def test_youtube_search_opens_encoded_results_page(self):
        registry = build_android_tool_registry()
        result = await registry.execute(ToolCall("youtube_search", {"query": "кизару & live"}))
        self.assertEqual(result.status, "success")
        self.assertEqual(result.result["type"], "open_url")
        self.assertTrue(result.result["url"].startswith("https://www.youtube.com/results?search_query="))
        self.assertNotIn(" ", result.result["url"])
        self.assertNotIn("&live", result.result["url"])

    async def test_rejects_non_https_urls(self):
        registry = build_android_tool_registry()
        result = await registry.execute(ToolCall("open_url", {"url": "http://example.com"}))
        self.assertEqual(result.status, "error")


class DecisionParserTests(unittest.TestCase):
    def test_parses_plain_and_fenced_json(self):
        decision = parse_decision(
            '```json\n{"say":"Готово","actions":[{"type":"open_app","name":"YouTube"}],"continue":false,"remember":[]}\n```'
        )
        self.assertEqual(decision.say, "Готово")
        self.assertEqual(decision.actions[0].name, "open_app")
        self.assertEqual(decision.actions[0].arguments, {"name": "YouTube"})

    def test_parser_accepts_structured_memory_objects(self):
        decision = parse_decision(
            '{"say":"Запомнил","actions":[],"remember":[{"type":"project","name":"Jarviss","summary":"Android assistant"}]}'
        )
        self.assertEqual(decision.remember[0]["type"], "project")

    def test_rejects_non_json(self):
        with self.assertRaises(DecisionParseError):
            parse_decision("Просто текст без JSON")

    def test_rejects_too_many_actions(self):
        raw = '{"say":"ok","actions":' + str([{"type": "x"}] * 9).replace("'", '"') + '}'
        with self.assertRaises(DecisionParseError):
            parse_decision(raw)

    def test_rejects_invalid_action_shape(self):
        with self.assertRaises(DecisionParseError):
            parse_decision('{"say":"ok","actions":[{"foo":"bar"}]}')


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

    async def test_malformed_tool_call_fails_closed(self):
        registry = ToolRegistry()
        result = await registry.execute(ToolCall(None, {}))
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.reason, "invalid_tool_call")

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



class KumarCoreEngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_plans_and_registered_tool_executes(self):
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
        seen = {}

        async def model(prompt, system_prompt):
            seen["prompt"] = prompt
            seen["system_prompt"] = system_prompt
            return '{"say":"Открываю YouTube","actions":[{"type":"open_app","name":"YouTube"}]}'

        core = KumarCore(model, registry)
        run = await core.run(
            "Открой YouTube",
            system_prompt="Ты Kumar",
            context="Текущий экран: launcher",
        )
        self.assertIn("YouTube", seen["prompt"])
        self.assertIn("open_app", seen["system_prompt"])
        self.assertEqual(run.tool_results[0].status, "success")
        self.assertEqual(run.tool_results[0].result, {"opened": "YouTube"})

    async def test_model_adapter_receives_request_scoped_multimodal_input(self):
        registry = ToolRegistry()
        seen = {}
        image_payload = object()

        async def model(prompt, system_prompt, model_input=None):
            seen["model_input"] = model_input
            return '{"say":"Экран вижу","actions":[]}'

        core = KumarCore(model, registry)
        decision = await core.think(
            "Что на экране?",
            system_prompt="Ты Kumar",
            model_input=image_payload,
        )
        self.assertIs(seen["model_input"], image_payload)
        self.assertEqual(decision.say, "Экран вижу")

    async def test_high_risk_action_waits_for_exact_approval(self):
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="delete_local_file",
                description="Delete a user-selected file",
                required_arguments=("path",),
                allowed_arguments=("path",),
                risk=RiskLevel.HIGH,
            ),
            lambda path: {"deleted": path},
        )
        model = lambda prompt, system_prompt: (
            '{"say":"Нужно удалить файл","actions":'
            '[{"type":"delete_local_file","path":"/tmp/report.txt"}]}'
        )
        core = KumarCore(model, registry)
        decision = await core.think("Удалить файл", system_prompt="Ты Kumar")
        pending = await core.execute(decision)
        self.assertEqual(pending[0].status, "needs_confirmation")

        wrong_approval = ToolCall("delete_local_file", {"path": "/tmp/other.txt"})
        still_pending = await core.execute(decision, approved_calls=(wrong_approval,))
        self.assertEqual(still_pending[0].status, "needs_confirmation")

        approved = await core.execute(decision, approved_calls=(decision.actions[0],))
        self.assertEqual(approved[0].status, "success")

    async def test_process_response_uses_registered_tools_and_memory(self):
        registry = build_android_tool_registry()
        core = KumarCore(None, registry)
        run = await core.process_response(
            '{"say":"Открываю YouTube","actions":[{"type":"open_app","name":"YouTube"}],'
            '"remember":[{"type":"project","name":"Jarviss","summary":"AI assistant"}]}'
        )
        self.assertEqual(run.tool_results[0].status, "success")
        self.assertEqual(run.tool_results[0].result, {"type": "open_app", "name": "YouTube"})
        self.assertEqual(run.decision.remember[0]["type"], "project")

    async def test_model_failure_is_explicit(self):
        def broken_model(prompt, system_prompt):
            raise RuntimeError("provider internals must not leak")

        core = KumarCore(broken_model, ToolRegistry())
        with self.assertRaises(ModelUnavailable):
            await core.think("Привет", system_prompt="Ты Kumar")


if __name__ == "__main__":
    unittest.main()
