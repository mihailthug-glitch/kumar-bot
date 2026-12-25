import asyncio
import unittest
import time
from unittest import mock

import jarviss_updates


class FakeB:
    def __init__(self):
        self.data = {"economy": {"1": {"fcm_tokens": ["a" * 120]}, "2": {"fcm_tokens": ["b" * 120, "a" * 120]}}}

    def get_global_data(self):
        return self.data


class UpdateWatchTest(unittest.TestCase):
    def test_initial_baseline_is_migrated_once(self):
        B = FakeB()
        saved = []

        async def save():
            saved.append(True)

        state = asyncio.run(jarviss_updates.ensure_initial_baseline(B, save))
        self.assertEqual(state["last_build"], 705)
        self.assertEqual(len(saved), 1)

        # A second startup does not overwrite the persisted baseline.
        state["last_build"] = 1708
        asyncio.run(jarviss_updates.ensure_initial_baseline(B, save))
        self.assertEqual(state["last_build"], 1708)
        self.assertEqual(len(saved), 1)

    def test_existing_release_state_is_preserved(self):
        B = FakeB()
        B.data["jarviss_update"] = {"last_build": 1600}
        saved = []

        async def save():
            saved.append(True)

        state = asyncio.run(jarviss_updates.ensure_initial_baseline(B, save))
        self.assertEqual(state["last_build"], 1600)
        self.assertEqual(saved, [])

    def run_check(self, B, build, now=None):
        async def save():
            pass
        sent = []
        clock = mock.patch("jarviss_updates.time.time", return_value=now) if now is not None else mock.patch.object(
            jarviss_updates.time, "time", wraps=time.time
        )
        with clock, \
             mock.patch.object(jarviss_updates, "_latest_build", mock.AsyncMock(return_value=(build, "apk", "page"))), \
             mock.patch("kumar_fcm.send_app_update", side_effect=lambda tokens, **kw: sent.append((tokens, kw)) or len(tokens)):
            asyncio.run(jarviss_updates.check_once(B, save))
        return sent

    def test_first_run_silent_then_announces_once(self):
        B = FakeB()
        self.assertEqual(self.run_check(B, 250), [])           # first run only records
        self.assertEqual(self.run_check(B, 250), [])           # nothing new
        queued = self.run_check(B, 251)                        # a new build starts the quiet window
        self.assertEqual(queued, [])
        sent = self.run_check(B, 251, now=time.time() + jarviss_updates.QUIET_PERIOD + 1)
        self.assertEqual(len(sent), 1)                          # after five hours: one push, deduped tokens
        self.assertEqual(len(sent[0][0]), 2)
        self.assertEqual(sent[0][1]["build"], 251)
        self.assertEqual(self.run_check(B, 251), [])             # not repeated


if __name__ == "__main__":
    unittest.main()
