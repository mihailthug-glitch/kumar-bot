"""Regression guards for Kumar's provider failover orchestration.

These tests intentionally inspect the orchestration AST without importing bot.py:
the bot module initializes Telegram, database, and provider clients at import time.
"""
import ast
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent
BOT_PATH = ROOT / "bot.py"


def load_generate_function():
    tree = ast.parse(BOT_PATH.read_text(encoding="utf-8"), filename=str(BOT_PATH))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "generate_kumar_reply":
            return node
    raise AssertionError("generate_kumar_reply() not found in bot.py")


def walk_calls(node, function_name):
    return [
        item for item in ast.walk(node)
        if isinstance(item, ast.Call)
        and (
            (isinstance(item.func, ast.Name) and item.func.id == function_name)
            or (isinstance(item.func, ast.Attribute) and item.func.attr == function_name)
        )
    ]


class ProviderFailoverRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.function = load_generate_function()
        cls.source = ast.unparse(cls.function)

    def test_gemini_chain_has_four_model_limit(self):
        loops = [
            node for node in ast.walk(self.function)
            if isinstance(node, ast.For)
            and isinstance(node.iter, ast.Subscript)
            and isinstance(node.iter.value, ast.Name)
            and node.iter.value.id == "ordered_models"
        ]
        self.assertTrue(loops, "Gemini model loop must remain explicitly bounded")
        self.assertTrue(
            any(isinstance(loop.iter.slice, ast.Constant) and loop.iter.slice.value == 4 for loop in loops),
            "Gemini should try up to four ranked models",
        )

    def test_gemini_chain_has_one_total_deadline(self):
        self.assertIn("gemini_deadline = time.monotonic() + min(profile.timeout_seconds, 36.0)", self.source)
        self.assertIn("remaining_gemini_time = gemini_deadline - time.monotonic()", self.source)
        self.assertIn("timeout=min(remaining_gemini_time, 12.0)", self.source)

    def test_fallback_tasks_are_tracked_and_cleaned_up(self):
        assignments = [
            node for node in ast.walk(self.function)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "tasks" for target in node.targets)
        ]
        self.assertTrue(assignments, "Fallback tasks must be stored for cleanup")
        self.assertTrue(
            any(isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id == "list"
                for node in assignments),
            "tasks must be materialized from task_providers",
        )
        self.assertIn("pending = set(tasks)", self.source)
        self.assertIn("for task in tasks", self.source)
        self.assertIn("await asyncio.gather(*tasks, return_exceptions=True)", self.source)

    def test_fallback_timeout_matches_provider_adapter_budget(self):
        self.assertIn("timeout=42.0", self.source)
        self.assertIn("timeout=42.5", self.source)

    def test_fallback_result_errors_are_handled(self):
        self.assertIn("answer_text = task.result()", self.source)
        self.assertIn('print(f"[AI fallback {provider_name}]', self.source)
        self.assertIn("asyncio.CancelledError", self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
