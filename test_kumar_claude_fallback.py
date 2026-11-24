"""Claude как резервный текстовый API в ask_llm: порядок провайдеров и разбор ответа (без сети)."""
import asyncio
import json
import sys
import types
import unittest

try:
    import aiohttp  # noqa: F401
except ImportError:
    _aio = types.ModuleType("aiohttp")
    _aio.ClientSession = object
    _aio.ClientTimeout = lambda **kw: None
    sys.modules["aiohttp"] = _aio

import kumar_account_tools as KT


class FakeResp:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def text(self):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    calls: list = []
    responses: list = []

    def __init__(self, *a, **kw):
        pass

    def post(self, url, headers=None, json=None):
        FakeSession.calls.append({"url": url, "headers": headers, "json": json})
        status, body = FakeSession.responses.pop(0)
        return FakeResp(status, body)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeGemini:
    class aio:
        class models:
            @staticmethod
            async def generate_content(**kw):
                raise RuntimeError("gemini down")


class FakeApp:
    GROQ_API_KEY = ""
    OPENAI_API_KEY = ""
    OPENAI_TEXT_MODEL = "x"
    ACTIVE_MODELS = ["gemini-2.5-flash"]
    ai_client = FakeGemini()

    def __init__(self, anthropic_key="sk-ant-test", model="claude-haiku-5-5"):
        self.ANTHROPIC_API_KEY = anthropic_key
        self.ANTHROPIC_TEXT_MODEL = model


def claude_ok(text):
    return json.dumps({"content": [{"type": "text", "text": text}]})


class ClaudeFallbackTests(unittest.TestCase):
    def setUp(self):
        self._orig = KT.aiohttp.ClientSession
        KT.aiohttp.ClientSession = FakeSession
        FakeSession.calls, FakeSession.responses = [], []

    def tearDown(self):
        KT.aiohttp.ClientSession = self._orig

    def run_ask(self, app):
        return asyncio.run(KT.ask_llm(app, "system", "user"))

    def test_claude_answers_when_only_claude_has_key(self):
        FakeSession.responses = [(200, claude_ok("Привет из Claude"))]
        self.assertEqual(self.run_ask(FakeApp()), "Привет из Claude")
        call = FakeSession.calls[0]
        self.assertEqual(call["url"], KT.ANTHROPIC_URL)
        self.assertEqual(call["headers"]["x-api-key"], "sk-ant-test")
        self.assertEqual(call["headers"]["anthropic-version"], KT.ANTHROPIC_VERSION)
        self.assertEqual(call["json"]["model"], "claude-haiku-5-5")
        self.assertEqual(call["json"]["system"], "system")
        self.assertEqual(call["json"]["messages"], [{"role": "user", "content": "user"}])

    def test_model_comes_from_config(self):
        FakeSession.responses = [(200, claude_ok("ok"))]
        self.run_ask(FakeApp(model="claude-sonnet-5-5"))
        self.assertEqual(FakeSession.calls[0]["json"]["model"], "claude-sonnet-5-5")

    def test_no_key_means_no_claude_call(self):
        app = FakeApp(anthropic_key="")
        with self.assertRaises(RuntimeError) as ctx:
            self.run_ask(app)
        self.assertEqual(FakeSession.calls, [])
        self.assertNotIn("Claude", str(ctx.exception))

    def test_claude_error_falls_back_to_gemini_then_reports_reason(self):
        FakeSession.responses = [(529, "overloaded")]
        with self.assertRaises(RuntimeError) as ctx:
            self.run_ask(FakeApp())
        self.assertIn("Claude: HTTP 529", str(ctx.exception))
        self.assertIn("Gemini", str(ctx.exception))

    def test_empty_claude_answer_is_an_error_not_a_reply(self):
        FakeSession.responses = [(200, json.dumps({"content": []}))]
        with self.assertRaises(RuntimeError) as ctx:
            self.run_ask(FakeApp())
        self.assertIn("пустой ответ", str(ctx.exception))

    def test_claude_is_used_before_gemini(self):
        FakeSession.responses = [(200, claude_ok("из Claude"))]
        app = FakeApp()
        self.assertEqual(self.run_ask(app), "из Claude")
        self.assertEqual(len(FakeSession.calls), 1)


if __name__ == "__main__":
    unittest.main()
