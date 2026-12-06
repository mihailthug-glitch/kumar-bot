import unittest
from unittest.mock import patch

from kumar_core import KumarCore, ModelUnavailable, ToolRegistry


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

    async def test_unavailable_primary_and_fallback_raise_model_unavailable(self):
        async def broken_primary(prompt, system_prompt):
            return None

        async def no_groq(prompt, system_prompt):
            return None

        core = KumarCore(broken_primary, ToolRegistry())
        with patch("kumar_core.engine._groq_fallback_completion", no_groq):
            with self.assertRaises(ModelUnavailable):
                await core.think("Привет", system_prompt="Ты Кумар")


if __name__ == "__main__":
    unittest.main()
