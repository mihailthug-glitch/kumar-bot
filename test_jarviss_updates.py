import asyncio
import unittest
from unittest import mock

import jarviss_updates


class FakeB:
    def __init__(self):
        self.data = {"economy": {"1": {"fcm_tokens": ["a" * 120]}, "2": {"fcm_tokens": ["b" * 120, "a" * 120]}}}

    def get_global_data(self):
        return self.data


class UpdateWatchTest(unittest.TestCase):
    def run_check(self, B, build):
        async def save():
            pass
        sent = []
        with mock.patch.object(jarviss_updates, "_latest_build", mock.AsyncMock(return_value=(build, "apk", "page"))), \
             mock.patch("kumar_fcm.send_app_update", side_effect=lambda tokens, **kw: sent.append((tokens, kw)) or len(tokens)):
            asyncio.run(jarviss_updates.check_once(B, save))
        return sent

    def test_first_run_silent_then_announces_once(self):
        B = FakeB()
        self.assertEqual(self.run_check(B, 250), [])           # first run only records
        self.assertEqual(self.run_check(B, 250), [])           # nothing new
        sent = self.run_check(B, 251)                          # new build -> one push, deduped tokens
        self.assertEqual(len(sent), 1)
        self.assertEqual(len(sent[0][0]), 2)
        self.assertEqual(sent[0][1]["build"], 251)
        self.assertEqual(self.run_check(B, 251), [])           # not repeated


if __name__ == "__main__":
    unittest.main()
