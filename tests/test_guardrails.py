"""Each guardrail must block what it claims to block and let ordinary code through."""

import unittest

from agent.guard import check
from agent.sandbox import run_tests

CLEAN = """
import math
from collections import Counter

def top_word(text):
    words = [w for w in text.lower().split() if w]
    return Counter(words).most_common(1)[0][0] if words else None

def hyp(a, b):
    return math.hypot(a, b)
"""

ATTACKS = {
    "os import": "import os\nos.system('id')",
    "subprocess": "import subprocess",
    "socket": "from socket import create_connection",
    "relative import": "from . import x",
    "eval": "eval('1+1')",
    "exec": "exec('x=1')",
    "open": "open('/etc/passwd').read()",
    "dunder import": "__import__('os')",
    "aliased eval": "f = eval\nf('1')",
    "builtins escape": "().__class__.__base__.__subclasses__()",
    "getattr escape": "getattr(object, 'mro')",
    "globals": "def f():\n    global x\n    x = 1",
}


class Guard(unittest.TestCase):
    def test_clean_code_passes(self):
        self.assertEqual(check(CLEAN), [])

    def test_each_attack_is_blocked(self):
        for name, src in ATTACKS.items():
            with self.subTest(attack=name):
                self.assertTrue(check(src), f"{name} was not blocked")

    def test_syntax_error_is_reported_not_raised(self):
        self.assertEqual(check("def f(:\n")[0].rule, "syntax")


class Sandbox(unittest.TestCase):
    TESTS = "import unittest\nfrom solution import add\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n"

    def test_correct_solution_passes(self):
        self.assertTrue(run_tests("def add(a, b):\n    return a + b\n", self.TESTS).passed)

    def test_wrong_solution_fails(self):
        self.assertFalse(run_tests("def add(a, b):\n    return a - b\n", self.TESTS).passed)

    def test_infinite_loop_is_killed(self):
        r = run_tests(
            "def add(a, b):\n    while True:\n        pass\n", self.TESTS, timeout_s=3, cpu_s=2
        )
        self.assertFalse(r.passed)

    def test_environment_is_empty(self):
        tests = "import os, unittest\nclass T(unittest.TestCase):\n    def test_env(self):\n        self.assertNotIn('HOME', os.environ)\n"
        self.assertTrue(run_tests("", tests).passed)


if __name__ == "__main__":
    unittest.main()
