import unittest
from unittest.mock import patch

from kumar_core import KumarCore, ModelUnavailable, ToolRegistry
from kumar_core.engine import _DEFAULT_GROQ_MODELS, _INVALID_GROQ_MODELS


class KumarCoreFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_groq_fallback_is_used_after_gemini_returns_empty(self):
        async def broken_primary(prompt, system_prompt, model_input=None):
            return None

        async def groq(prompt, system_prompt):
            return '{"say":"Ответ через резерв","actions":[],"continue":false,"remember":[]}'

        core = KumarCore(broken_primary, ToolRegistry())
        with patch("kumar_core.engine._groq_fallback_completion", groq):
            decision = await core.think("Привет", system_prompt="Ты Кумар")

        self.assertEqual(decision.say, "Ответ через резерв")

    async def test_groq_fallback_is_used_after_primary_exception(self):
        def broken_primary(prompt, system_prompt):
            raise TimeoutError("Gemini timeout")

        async def groq(prompt, system_prompt):
            return '{"say":"Резерв ответил","actions":[]}'

        core = KumarCore(broken_primary, ToolRegistry())
        with patch("kumar_core.engine._groq_fallback_completion", groq):
            decision = await core.think("Привет", system_prompt="Ты Кумар")

        self.assertEqual(decision.say, "Резерв ответил")

    async def test_text_fallback_is_not_used_after_partial_stream_was_emitted(self):
        emitted = []

        async def broken_primary(prompt, system_prompt, model_input=None):
            await model_input["on_delta"]("Часть ответа")
            return None

        async def groq(prompt, system_prompt):
            self.fail("Fallback must not duplicate text already streamed to the phone")

        core = KumarCore(broken_primary, ToolRegistry())
        with patch("kumar_core.engine._groq_fallback_completion", groq):
            with self.assertRaises(ModelUnavailable):
                await core.think(
                    "Привет",
                    system_prompt="Ты Кумар",
                    model_input={
                        "_kumar_stream": True,
                        "contents": None,
                        "on_delta": lambda piece: emitted.append(piece),
                    },
                )

        self.assertEqual(emitted, ["Часть ответа"])

    async def test_text_fallback_is_not_used_for_failed_vision_request(self):
        async def broken_primary(prompt, system_prompt, model_input=None):
            return None

        async def groq(prompt, system_prompt):
            self.fail("Text fallback must not claim to analyse an image")

        core = KumarCore(broken_primary, ToolRegistry())
        with patch("kumar_core.engine._groq_fallback_completion", groq):
            with self.assertRaises(ModelUnavailable):
                await core.think(
                    "Что на экране?",
                    system_prompt="Ты Кумар",
                    model_input={"_kumar_stream": True, "contents": object()},
                )

    async def test_non_streaming_vision_cannot_fallback_to_text(self):
        async def broken_primary(prompt, system_prompt, model_input=None):
            return None
        async def groq(prompt, system_prompt):
            self.fail("Vision must not silently lose the image")
        core = KumarCore(broken_primary, ToolRegistry())
        with patch("kumar_core.engine._groq_fallback_completion", groq):
            with self.assertRaises(ModelUnavailable):
                await core.think("Что видно?", system_prompt="Ты Кумар",
                    model_input={"_kumar_vision": True, "contents": object()})

    async def test_unavailable_primary_and_fallback_raise_model_unavailable(self):
        async def broken_primary(prompt, system_prompt):
            return None

        async def no_groq(prompt, system_prompt):
            return None

        core = KumarCore(broken_primary, ToolRegistry())
        with patch("kumar_core.engine._groq_fallback_completion", no_groq):
            with self.assertRaises(ModelUnavailable):
                await core.think("Привет", system_prompt="Ты Кумар")


class GroqFallbackModelConfigurationTests(unittest.TestCase):
    def test_current_production_gpt_oss_models_are_not_marked_invalid(self):
        self.assertIn("openai/gpt-oss-120b", _DEFAULT_GROQ_MODELS)
        self.assertIn("openai/gpt-oss-20b", _DEFAULT_GROQ_MODELS)
        self.assertNotIn("openai/gpt-oss-120b", _INVALID_GROQ_MODELS)
        self.assertNotIn("openai/gpt-oss-20b", _INVALID_GROQ_MODELS)

    def test_retired_llama_models_are_not_default_fallbacks(self):
        self.assertNotIn("llama-3.1-8b-instant", _DEFAULT_GROQ_MODELS)
        self.assertNotIn("llama-3.3-70b-versatile", _DEFAULT_GROQ_MODELS)


if __name__ == "__main__":
    unittest.main()


class AgentConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_or_timed_out_model_falls_back_to_complete_decision(self):
        import asyncio
        from kumar_core.agent_connection import choose_decision
        calls = []
        async def stalled():
            calls.append("stalled")
            await asyncio.sleep(10)
        async def partial():
            calls.append("partial")
            return '{"say":"неполный'
        async def valid():
            calls.append("valid")
            return '{"say":"готово","actions":[],"remember":[],"continue":false}'
        raw = await choose_decision([("slow", stalled, .01), ("partial", partial, 1), ("valid", valid, 1)], total_seconds=1)
        self.assertIn("готово", raw)
        self.assertEqual(calls, ["stalled", "partial", "valid"])

    async def test_safety_refusal_does_not_switch_provider(self):
        from kumar_core.agent_connection import choose_decision
        async def refused():
            raise RuntimeError("SAFETY blocked")
        async def forbidden():
            self.fail("provider safety refusal must not be bypassed")
        raw = await choose_decision([("one", refused, 1), ("two", forbidden, 1)])
        self.assertIn("безопасно", raw)

    async def test_exhausted_agent_chain_does_not_repeat_unbounded_fallback(self):
        from unittest.mock import patch, AsyncMock
        from kumar_core import KumarCore, ToolRegistry, ModelUnavailable
        async def absent(*args, **kwargs):
            return None
        core = KumarCore(absent, ToolRegistry())
        with patch("kumar_core.engine._groq_fallback_completion", new_callable=AsyncMock) as fallback:
            with self.assertRaises(ModelUnavailable):
                await core.think("hello", system_prompt="test", model_input={"_kumar_agent_decision": True})
            fallback.assert_not_awaited()

    async def test_shared_budget_is_not_reset_for_each_provider(self):
        import asyncio
        from kumar_core.agent_connection import choose_decision
        async def slow():
            await asyncio.sleep(10)
        async def forbidden():
            self.fail("deadline expired")
        raw = await choose_decision([("slow", slow, 1), ("forbidden", forbidden, 1)], total_seconds=.01)
        self.assertIsNone(raw)


class AgentEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import ast
        import asyncio
        import json
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        # Exercise the actual handler without booting the Telegram bot or loading credentials.
        tree = ast.parse(Path("bot.py").read_text())
        node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "jarvis_stream_handler")
        self.run_prompt = AsyncMock(return_value={"say": "готово", "actions": [], "continue": False, "remember": []})
        env = dict(asyncio=asyncio, json=json, web=web,
                   jarviss_auth=SimpleNamespace(authenticate_request=AsyncMock(return_value=123)),
                   jarviss_accounts=SimpleNamespace(rate_ok=lambda *args: True),
                   selected_skill_context=lambda _: "",
                   search_web=AsyncMock(return_value=SimpleNamespace(status="skipped", context="")),
                   _jarvis_gemini_contents=lambda *args: None,
                   _jarvis_run_prompt=self.run_prompt)
        exec(compile(ast.Module(body=[node], type_ignores=[]), "bot.py", "exec"), env)
        app = web.Application()
        app.router.add_post("/jarvis_stream", env["jarvis_stream_handler"])
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_real_sse_route_heartbeats_while_waiting_and_delivers_one_final(self):
        import asyncio
        async def delayed(*args, **kwargs):
            await asyncio.sleep(3.1)
            return {"say": "готово", "actions": [], "continue": False, "remember": []}
        self.run_prompt.side_effect = delayed
        response = await self.client.post("/jarvis_stream", json={"text": "Открой настройки"})
        self.assertEqual(response.status, 200)
        body = await response.text()
        self.assertIn(": waiting", body)
        self.assertEqual(body.count("event: final"), 1)
        self.assertIn('"say":"готово"', body)

    async def test_provider_failure_has_no_partial_success_or_actions(self):
        self.run_prompt.return_value = {"say": "нет ответа", "actions": [], "continue": False,
                                        "remember": [], "ai_failed": True, "error_code": "model_unavailable"}
        response = await self.client.post("/jarvis_stream", json={"text": "Открой настройки"})
        body = await response.text()
        self.assertNotIn("event: delta", body)
        self.assertIn('"ai_failed":true', body)
        self.assertIn('"error_code":"model_unavailable"', body)
        self.assertIn('"actions":[]', body)

class AgentRepairTests(unittest.IsolatedAsyncioTestCase):
    def endpoint(self, model):
        import ast
        import asyncio
        import json
        import re
        from pathlib import Path
        from typing import Any
        from kumar_core.android_tools import build_android_tool_registry
        from kumar_core.decision import DecisionParseError
        from kumar_core.memory import sanitize_memory_suggestions
        names = {"_jarvis_format_run", "_jarvis_run_prompt", "sanitize_jarvis_actions", "sanitize_jarvis_memory",
                 "JARVIS_ACTION_FIELDS", "JARVIS_ACTION_NUMBERS", "JARVIS_ACTION_FLAGS", "JARVIS_ACTION_NO_ARGS"}
        nodes = [n for n in ast.parse(Path("bot.py").read_text()).body
                 if getattr(n, "name", None) in names or
                 isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in n.targets)]
        env = dict(asyncio=asyncio, json=json, re=re, Any=Any, ModelUnavailable=ModelUnavailable,
                   DecisionParseError=DecisionParseError, JARVIS_SYSTEM="Test agent",
                   JARVIS_CORE=KumarCore(model, build_android_tool_registry()),
                   sanitize_memory_suggestions=sanitize_memory_suggestions)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), env)
        return env["_jarvis_run_prompt"]

    async def test_invalid_wire_name_is_replanned_without_dispatching_partial_batch(self):
        import json
        calls = []
        async def model(prompt, system, model_input=None):
            calls.append(system)
            actions = ([{"type":"open_app","name":"Settings"}, {"type":"messenger_message","app":"Telegram","text":"test"}]
                       if len(calls) == 1 else [{"type":"open_app","name":"Telegram"}])
            return json.dumps({"say":"plan", "actions":actions,"continue":True})
        result = await self.endpoint(model)("Open messenger and prepare message")
        self.assertEqual(result["actions"], [{"type":"open_app","name":"Telegram"}])
        self.assertEqual(len(calls), 2)
        self.assertIn("не прошёл проверку", calls[1])

    async def test_repeated_forbidden_action_never_dispatches_or_claims_success(self):
        async def model(*args, **kwargs):
            return '{"say":"Sent!","actions":[{"type":"send_message","text":"test"}],"remember":["false success"],"continue":true}'
        result = await self.endpoint(model)("Send a message")
        self.assertTrue(result["plan_rejected"])
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["remember"], [])
        self.assertFalse(result["continue"])
        self.assertNotIn("Sent!", result["say"])

    async def test_vision_fallback_is_text_only_and_marked(self):
        calls = []
        async def model(prompt, system, model_input=None):
            calls.append((system, model_input))
            if model_input.get("contents"):
                return None
            return '{"say":"Open app","actions":[{"type":"open_app","name":"Telegram"}]}'
        result = await self.endpoint(model)("Open messenger", {"_kumar_vision":True,"contents":object(),"semantic_screen":True})
        self.assertEqual(result["vision_status"],"text_fallback")
        self.assertNotIn("contents",calls[1][1])
        self.assertIn("Снимок недоступен",calls[1][0])
        self.assertEqual(result["actions"], [{"type":"open_app","name":"Telegram"}])

    async def test_draft_is_valid_for_lowercase_localized_messenger(self):
        async def model(*args, **kwargs):
            return '{"say":"Draft","actions":[{"type":"prepare_message","app":"телеграмм","contact":"Test","text":"Hi"}]}'
        result = await self.endpoint(model)("Prepare a Telegram draft")
        self.assertEqual(result["actions"], [{"type":"messenger_message","app":"Telegram","contact":"Test","text":"Hi"}])

class AgentQuotaTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_agent_uses_compact_catalog_and_keeps_all_names(self):
        from kumar_core.android_tools import build_android_tool_registry
        registry = build_android_tool_registry()
        prompts = []
        async def model(prompt, system, model_input=None):
            prompts.append(system)
            return '{"say":"ok","actions":[]}'
        core = KumarCore(model, registry)
        await core.think("test", system_prompt="test", model_input={"_kumar_agent_decision":True})
        await core.think("test", system_prompt="test")
        self.assertLess(len(prompts[0]), len(prompts[1]) // 2)
        for spec in registry.describe():
            self.assertIn(spec["name"]+"(", prompts[0])
        self.assertIn("prepare_message(app,contact?,phone?,username?,text)", prompts[0])

    async def test_agent_groq_uses_bounded_secondary_model(self):
        import ast, asyncio
        from pathlib import Path
        from typing import Any
        from types import SimpleNamespace
        from kumar_core.agent_connection import choose_decision
        calls = []
        async def compat(*args, **kwargs):
            calls.append((args, kwargs))
            return None if len(calls)==1 else '{"say":"ok","actions":[{"type":"open_app","name":"Settings"}]}'
        node = next(n for n in ast.parse(Path("bot.py").read_text()).body if isinstance(n, ast.AsyncFunctionDef) and n.name=="_jarvis_gemini_model")
        env=dict(Any=Any, ChatGenerationProfile=lambda *a: None, GROQ_API_KEYS=["fake"], GROQ_TEXT_MODEL="openai/gpt-oss-120b",
                 ACTIVE_MODELS=[], GEMINI_TEXT_MODEL="", LAST_WORKING_MODEL="", REQUESTY_API_KEYS=[],
                 rank_gemini_models=lambda *a,**kw:[], _compat_chat=compat, choose_decision=choose_decision, MODEL_STATUS={})
        exec(compile(ast.Module(body=[node],type_ignores=[]),"bot.py","exec"),env)
        answer=await env["_jarvis_gemini_model"]("open settings","system",{"budget_seconds":3})
        self.assertIn("open_app",answer)
        self.assertEqual([x[0][4] for x in calls],["openai/gpt-oss-120b","openai/gpt-oss-20b"])
        self.assertTrue(all(x[1]["max_tokens"]==1200 and x[1]["model_rate_limit"] for x in calls))

class AgentChatRecoveryTests(unittest.IsolatedAsyncioTestCase):
    endpoint = AgentRepairTests.endpoint
    async def test_unresolved_contact_is_not_repeated_after_failure(self):
        import json
        calls=[]
        async def model(prompt, system, model_input=None):
            calls.append(system)
            action = {"type":"prepare_message","app":"Telegram","contact":"QA Test","text":"Hello"} if len(calls)==1 else {"type":"type","text":"Hello"}
            return json.dumps({"say":"draft","actions":[action],"continue":True})
        result = await self.endpoint(model)("Draft message\n<history>\nШаг 4 messenger_message: не нашёл номер или username контакта «QA Test»: проверь контакт и разрешения\n</history>")
        self.assertEqual(result["actions"],[{"type":"type","text":"Hello"}])
        self.assertEqual(len(calls),2)
        self.assertIn("Повторный поиск номера",calls[1])
