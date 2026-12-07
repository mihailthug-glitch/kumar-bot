import unittest

from kumar_core.chat_quality import RUSSIAN_ONLY_INSTRUCTION, append_russian_only_instruction, classify_chat_request, rank_gemini_models


class ChatQualityProfileTests(unittest.TestCase):
    def test_language_rule_is_appended_to_every_prompt_and_not_duplicated(self):
        base = "Базовая инструкция Кумара"
        enriched = append_russian_only_instruction(base)
        self.assertIn(RUSSIAN_ONLY_INSTRUCTION, enriched)
        self.assertEqual(append_russian_only_instruction(enriched), enriched)
        self.assertIn("\n\n", enriched)
        self.assertNotIn("\\n\\n", enriched)

    def test_language_rule_also_applies_to_custom_system_prompts(self):
        custom = append_russian_only_instruction("Пользовательский системный запрос")
        self.assertTrue(custom.startswith("Пользовательский системный запрос"))
        self.assertIn("только на русском языке", custom)

    def test_assistant_language_policy_is_russian_only(self):
        self.assertIn("только на русском языке", RUSSIAN_ONLY_INSTRUCTION)
        self.assertIn("\n- Всегда отвечай", RUSSIAN_ONLY_INSTRUCTION)
        self.assertNotIn("\\n-", RUSSIAN_ONLY_INSTRUCTION)
        self.assertIn("Не переключайся на английский или польский", RUSSIAN_ONLY_INSTRUCTION)
        self.assertIn("Если пользователь просит перевод", RUSSIAN_ONLY_INSTRUCTION)

    def test_short_social_messages_use_fast_profile(self):
        profile = classify_chat_request("Привет, Кумар")
        self.assertEqual(profile.mode, "quick")
        self.assertEqual(profile.thinking_level, "low")
        self.assertGreater(profile.max_output_tokens, 260)

    def test_short_questions_are_not_mistaken_for_greetings(self):
        profile = classify_chat_request("Что такое память?")
        self.assertEqual(profile.mode, "standard")

    def test_normal_questions_get_more_room_than_legacy_budget(self):
        profile = classify_chat_request("Расскажи, как устроена память компьютера")
        self.assertEqual(profile.mode, "standard")
        self.assertEqual(profile.thinking_level, "medium")
        self.assertGreaterEqual(profile.max_output_tokens, 4096)

    def test_complex_questions_get_high_reasoning_and_longer_timeout(self):
        profile = classify_chat_request("Подробно объясни, почему это происходит, сравни три варианта и составь план")
        self.assertEqual(profile.mode, "reasoning")
        self.assertEqual(profile.thinking_level, "high")
        self.assertGreater(profile.timeout_seconds, 25)

    def test_full_audit_gets_deep_profile(self):
        profile = classify_chat_request("Сделай полный аудит всей системы")
        self.assertEqual(profile.mode, "deep")
        self.assertEqual(profile.thinking_level, "xhigh")
        self.assertGreaterEqual(profile.max_output_tokens, 12000)

    def test_fast_group_chat_does_not_override_explicit_complex_request(self):
        profile = classify_chat_request("Подробно объясни, как работает память", fast_mode=True)
        self.assertEqual(profile.mode, "reasoning")

    def test_model_config_uses_thinking_only_for_supported_families(self):
        profile = classify_chat_request("Подробно объясни принцип")
        self.assertEqual(profile.for_model("gemini-4-hydrogen")["thinking_level"], "high")
        self.assertNotIn("thinking_level", profile.for_model("gemini-2.5-flash"))

    def test_xhigh_is_downgraded_for_carbon(self):
        profile = classify_chat_request("Сделай полный аудит")
        self.assertEqual(profile.for_model("gemini-4-carbon")["thinking_level"], "high")


class GeminiModelRankingTests(unittest.TestCase):
    def test_free_default_prefers_hydrogen_and_skips_paid_frontier_models(self):
        ranked = rank_gemini_models([
            "gemini-4-carbon", "gemini-3.5-flash", "gemini-4-hydrogen",
            "gemini-4-neon", "gemini-2.5-flash",
        ])
        self.assertEqual(ranked[0], "gemini-4-hydrogen")
        self.assertNotIn("gemini-4-carbon", ranked)
        self.assertNotIn("gemini-4-neon", ranked)

    def test_explicit_model_setting_allows_paid_model(self):
        ranked = rank_gemini_models(
            ["gemini-4-hydrogen", "gemini-4-neon"],
            preferred_model="gemini-4-neon",
        )
        self.assertEqual(ranked[0], "gemini-4-neon")

    def test_unknown_preferred_model_is_preserved_as_explicit_opt_in(self):
        ranked = rank_gemini_models(
            ["gemini-4-hydrogen"],
            preferred_model="gemini-4-carbon",
        )
        self.assertEqual(ranked[0], "gemini-4-carbon")
        self.assertEqual(ranked[1], "gemini-4-hydrogen")

    def test_stale_last_model_does_not_override_quality_order(self):
        ranked = rank_gemini_models(
            ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash"],
            last_working_model="gemini-3.5-flash",
        )
        self.assertEqual(ranked[0], "gemini-4-hydrogen")

    def test_last_working_tier_can_be_reused(self):
        ranked = rank_gemini_models(
            ["gemini-4-hydrogen", "gemini-3.8-flash"],
            last_working_model="gemini-3.8-flash",
        )
        self.assertEqual(ranked[0], "gemini-3.8-flash")


if __name__ == "__main__":
    unittest.main()
