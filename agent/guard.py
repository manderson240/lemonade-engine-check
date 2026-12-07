"""AST policy for code an agent wants to run.

The code is parsed, never executed, and every node is checked against an
allowlist of imports and a denylist of calls and attribute names. A rejection
returns the line and the reason, which go back to the model as a tool error.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

ALLOWED_IMPORTS = {
    "math",
    "re",
    "itertools",
    "collections",
    "functools",
    "string",
    "heapq",
    "bisect",
    "typing",
    "dataclasses",
    "statistics",
    "datetime",
    "json",
    "fractions",
    "decimal",
    "operator",
    "enum",
}
DENIED_CALLS = {
    "eval",
    "exec",
    "compile",
    "open",
    "__import__",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "memoryview",
}
MAX_SOURCE_CHARS = 20_000


@dataclass(frozen=True)
class Violation:
    line: int
    rule: str
    detail: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.rule}: {self.detail}"


class _Checker(ast.NodeVisitor):
    def __init__(self) -> None:
        self.found: list[Violation] = []

    def _add(self, node: ast.AST, rule: str, detail: str) -> None:
        self.found.append(Violation(getattr(node, "lineno", 0), rule, detail))

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            root = alias.name.split(".")[0]
            if root not in ALLOWED_IMPORTS:
                self._add(node, "import", f"{alias.name} is not on the allowlist")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        root = (node.module or "").split(".")[0]
        if node.level or root not in ALLOWED_IMPORTS:
            self._add(node, "import", f"from {node.module or '.'} is not on the allowlist")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id in DENIED_CALLS:
            self._add(node, "call", f"{node.func.id}() is not allowed")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        # Catches aliasing such as f = eval, or reaching __builtins__ by name.
        if (
            node.id in DENIED_CALLS
            and not isinstance(getattr(node, "ctx", None), ast.Store)
            and not getattr(node, "_is_call_func", False)
        ):
            self._add(node, "name", f"{node.id} is not allowed")
        if node.id.startswith("__") and node.id.endswith("__") and node.id != "__name__":
            self._add(node, "dunder", f"{node.id} is not allowed")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("__") and node.attr.endswith("__"):
            self._add(node, "dunder", f".{node.attr} is not allowed")
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        self._add(node, "scope", "global statements are not allowed")

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self._add(node, "scope", "nonlocal statements are not allowed")


def check(source: str) -> list[Violation]:
    """Return every policy violation in source; an empty list means it may run."""
    if len(source) > MAX_SOURCE_CHARS:
        return [Violation(0, "size", f"source is {len(source)} chars, limit {MAX_SOURCE_CHARS}")]
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [Violation(e.lineno or 0, "syntax", e.msg)]
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            node.func._is_call_func = True  # type: ignore[attr-defined]  reported once, as a call
    checker = _Checker()
    checker.visit(tree)
    return checker.found
