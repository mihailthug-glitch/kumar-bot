import time
import unittest
from unittest.mock import patch

import kumar_webapp as W


class RateLimiterMemoryTests(unittest.TestCase):
    def test_expired_keys_are_removed_during_cleanup(self):
        limiter = W.RateLimiter(limit=2, window=1.0)
        with patch.object(W.time, "monotonic", side_effect=[10.0, 12.0, 72.0]):
            self.assertTrue(limiter.allow("old-user"))
            self.assertTrue(limiter.allow("new-user"))
            # Cleanup interval elapsed and both old windows are expired.
            self.assertTrue(limiter.allow("third-user"))
        self.assertNotIn("old-user", limiter.hits)
        self.assertNotIn("new-user", limiter.hits)


class InitDataValidationTests(unittest.TestCase):
    def test_duplicate_query_fields_are_rejected(self):
        self.assertIsNone(W.validate_init_data("auth_date=1&auth_date=2&hash=abc", "token"))

    def test_unexpected_api_exception_returns_http_500(self):
        import asyncio

        class B:
            BOT_TOKEN = "test"
            def accrue_kebab_shops(self): return False

        class BrokenApi:
            def __init__(self): self.B = B()
            async def act_feed(self, tg, body): raise RuntimeError("test failure")
            def snapshot(self, tg): return {}

        original = W.validate_init_data
        W.validate_init_data = lambda raw, token: {"id": 7}
        try:
            status, payload = asyncio.run(W.dispatch(BrokenApi(), W.RateLimiter(), "POST", "feed", "tma ok", {}))
        finally:
            W.validate_init_data = original
        self.assertEqual(status, 500)
        self.assertFalse(payload["ok"])


if __name__ == "__main__":
    unittest.main()
