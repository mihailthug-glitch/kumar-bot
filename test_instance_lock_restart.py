"""Статическая проверка порядка рестарта в bot.py (AST). Не запускает бота."""
import ast
import unittest
from pathlib import Path

SRC = (Path(__file__).parent / "bot.py").read_text(encoding="utf-8")
TREE = ast.parse(SRC)


def restart_branch():
    for node in ast.walk(TREE):
        if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
            comp = node.test.comparators[0] if node.test.comparators else None
            if isinstance(comp, ast.Constant) and comp.value == "restart_do":
                return node.body
    raise AssertionError("ветка restart_do не найдена")


def calls_in(stmts):
    out = []
    for s in stmts:
        for n in ast.walk(s):
            if isinstance(n, ast.Call):
                out.append((n.lineno, ast.unparse(n.func)))
    return sorted(out)


class RestartOrderTests(unittest.TestCase):
    def test_gate_is_checked_before_any_work(self):
        calls = calls_in(restart_branch())
        names = [c for _, c in calls]
        gate = [ln for ln, c in calls if c == "RESTART_GATE.try_take"]
        self.assertTrue(gate, names)
        first_save = min(ln for ln, c in calls if c == "save_memory_to_storage")
        self.assertLess(gate[0], first_save)

    def test_memory_saved_before_exit(self):
        calls = calls_in(restart_branch())
        save = min(ln for ln, c in calls if c == "save_memory_to_storage")
        exit_ = max(ln for ln, c in calls if c == "os._exit")
        self.assertLess(save, exit_)

    def test_failure_path_resets_gate(self):
        calls = calls_in(restart_branch())
        self.assertIn("RESTART_GATE.reset", [c for _, c in calls])

    def test_no_restart_path_spawns_new_process_or_polling(self):
        names = [c for _, c in calls_in(restart_branch())]
        for bad in ("os.execv", "subprocess.Popen", "os.system", "dp.start_polling"):
            self.assertNotIn(bad, names)


class RestartHardeningTests(unittest.TestCase):
    def test_ui_calls_cannot_block_restart(self):
        """edit_text и callback.answer обёрнуты в try: их ошибка не оставляет защиту взведённой."""
        stmts = restart_branch()
        tries = [n for n in ast.walk(ast.Module(body=stmts, type_ignores=[])) if isinstance(n, ast.Try)]
        guarded = set()
        for t in tries:
            for n in ast.walk(ast.Module(body=t.body, type_ignores=[])):
                if isinstance(n, ast.Call):
                    guarded.add(ast.unparse(n.func))
        self.assertIn("callback.message.edit_text", guarded)
        self.assertIn("callback.answer", guarded)

    def test_final_save_happens_before_exit(self):
        calls = calls_in(restart_branch())
        names = [c for _, c in calls]
        self.assertIn("_graceful_stop", names)
        self.assertLess(min(ln for ln, c in calls if c == "_graceful_stop"),
                        max(ln for ln, c in calls if c == "os._exit"))


class LockWiringTests(unittest.TestCase):
    def test_lock_acquired_before_model_discovery_and_memory_load(self):
        main = next(n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "main")
        order = [ast.unparse(s)[:60] for s in main.body]
        acq = next(i for i, t in enumerate(order) if "_acquire_instance_lock" in t)
        for later in ("discover_working_models", "load_memory_from_storage", "restore_active", "start_web_server"):
            idx = next(i for i, t in enumerate(order) if later in t)
            self.assertLess(acq, idx, f"{later} идёт раньше блокировки")

    def test_polling_starts_only_inside_try_with_release(self):
        main = next(n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "main")
        tries = [n for n in main.body if isinstance(n, ast.Try)]
        self.assertTrue(tries)
        t = tries[-1]
        self.assertTrue(any("start_polling" in ast.unparse(s) for s in t.body))
        self.assertTrue(any("release" in ast.unparse(s) for s in t.finalbody))


if __name__ == "__main__":
    unittest.main()
