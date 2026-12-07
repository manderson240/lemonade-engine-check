"""Every check must pass on a correct engine and fail on its matching fault.

If a check stays green when its fault is injected, it is not testing anything.
Run: python3 -m unittest discover -s tests
"""

import unittest

from enginecheck.checks import CHECKS, FAIL, PASS, run_check
from enginecheck.client import LemonadeClient
from enginecheck.fake_server import FAULTS, FakeEngine


class ChecksCanFail(unittest.TestCase):
    def test_all_checks_pass_on_a_correct_engine(self):
        with FakeEngine() as eng:
            c = LemonadeClient(eng.url, timeout=10)
            for name in CHECKS:
                with self.subTest(check=name):
                    r = run_check(name, c, "fake")
                    self.assertEqual(r.status, PASS, r.detail)

    def test_each_fault_turns_its_check_red(self):
        for fault, check in FAULTS.items():
            with self.subTest(fault=fault), FakeEngine({fault}) as eng:
                r = run_check(check, LemonadeClient(eng.url, timeout=10), "fake")
                self.assertEqual(
                    r.status, FAIL, f"{check} stayed {r.status} with {fault}: {r.detail}"
                )

    def test_every_check_has_a_fault(self):
        covered = set(FAULTS.values())
        missing = set(CHECKS) - covered - {"long_context_24k"}  # same code path as long_context_8k
        self.assertFalse(missing, f"checks with no fault to prove they can fail: {sorted(missing)}")


if __name__ == "__main__":
    unittest.main()
