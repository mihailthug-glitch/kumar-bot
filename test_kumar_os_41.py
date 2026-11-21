import unittest
from kumar_os_v4_state import ensure_v4_fields
from kumar_os_terminal import execute
from kumar_os_missions import snapshot, claim
from kumar_os_arena import start as arena_start, guess as arena_guess

class DummyApp:
    def __init__(self, econ): self.econ=econ
    def get_user_economy(self, uid): return self.econ
    def get_global_data(self): return {"economy": {}}

class KumarOS41Tests(unittest.TestCase):
    def setUp(self):
        self.econ={"balance":1000,"os_plan":"free"}
        ensure_v4_fields(self.econ)
        self.app=DummyApp(self.econ)

    def test_help_returns_command_catalog(self):
        result=execute(self.app,123,"help")
        self.assertIn("missions",result["output"])
        self.assertIn("decrypt",result["output"])

    def test_terminal_commands_return_output(self):
        for command, expected in (("about","игровая операционная система"),("whoami","User ID"),("sysinfo","Battery"),("missions","ЕЖЕДНЕВНЫЕ ЗАДАНИЯ")):
            self.assertIn(expected,execute(self.app,123,command)["output"])

    def test_decrypt_gives_logic_feedback(self):
        self.econ["os_terminal"]["decrypt_code"]="1234"
        self.econ["os_terminal"]["cooldowns"]["decrypt"]=0
        result=execute(self.app,123,"decrypt 1243")
        self.assertIn("На своих местах",result["output"])
        self.assertIn("не на своих местах",result["output"])

    def test_arena_daily_codebreaker(self):
        arena_start(self.econ, 2000000000)
        self.assertTrue(self.econ["os_arena"]["active"])
        self.econ["os_arena"]["code"]="1234"
        result=arena_guess(self.econ,"1234",2000000000)
        self.assertTrue(result["won"])
        self.assertEqual(self.econ["balance"],101000)
        with self.assertRaises(ValueError): arena_start(self.econ,2000000000)

    def test_daily_missions_are_claimed_once(self):
        import time
        now=time.time()
        self.econ["os_terminal"]["history"]=[{"cmd":"help","ts":now},{"cmd":"sysinfo","ts":now},{"cmd":"about","ts":now}]
        view=snapshot(self.econ,now)
        self.assertTrue(view["items"][0]["completed"])
        before=self.econ["balance"]
        reward=claim(self.econ,"terminal_3",now)
        self.assertEqual(self.econ["balance"],before+reward)
        with self.assertRaises(ValueError): claim(self.econ,"terminal_3",now)

if __name__=="__main__": unittest.main()
