"""Run agent code against hidden tests in a separate, limited process.

Limits: CPU seconds, address space, open files, output size and wall time, an
empty environment, a throwaway working directory, and python -I. When
unprivileged user namespaces are available the run also gets no network
(unshare -rn); each result says whether that isolation was in force.
"""

from __future__ import annotations

import functools
import resource
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

RUNNER = """\
import sys, unittest
sys.path.insert(0, sys.argv[1])
suite = unittest.defaultTestLoader.discover(sys.argv[1], pattern="test_hidden.py")
result = unittest.TextTestRunner(stream=sys.stdout, verbosity=1).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


@dataclass
class RunResult:
    passed: bool
    output: str
    timed_out: bool
    network_isolated: bool


def _limits(cpu_s: int, mem_mb: int) -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
    resource.setrlimit(resource.RLIMIT_AS, (mem_mb << 20, mem_mb << 20))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))


@functools.lru_cache(maxsize=1)
def network_isolation_available() -> bool:
    if not shutil.which("unshare"):
        return False
    try:
        r = subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def run_tests(
    solution: str, hidden_tests: str, timeout_s: float = 20, cpu_s: int = 10, mem_mb: int = 512
) -> RunResult:
    isolated = network_isolation_available()
    with tempfile.TemporaryDirectory(prefix="agent-run-") as d:
        work = Path(d)
        (work / "solution.py").write_text(solution)
        (work / "test_hidden.py").write_text(hidden_tests)
        (work / "runner.py").write_text(RUNNER)
        cmd = [sys.executable, "-I", str(work / "runner.py"), str(work)]
        if isolated:
            cmd = ["unshare", "-rn", *cmd]
        try:
            p = subprocess.run(
                cmd,
                cwd=work,
                env={},
                capture_output=True,
                text=True,
                timeout=timeout_s,
                preexec_fn=lambda: _limits(cpu_s, mem_mb),
            )
        except subprocess.TimeoutExpired:
            return RunResult(False, f"timed out after {timeout_s}s", True, isolated)
        out = (p.stdout + p.stderr)[-3000:]
        return RunResult(p.returncode == 0, out, False, isolated)
