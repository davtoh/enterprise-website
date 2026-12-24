"""Git safety helpers and AST-based defect reconciliation for the defect catalog."""

import ast
import subprocess
from pathlib import Path
from typing import Any, Optional

IGNORED_WORKSPACE_DIRS: frozenset[str] = frozenset({
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules", "vendor", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build", "_build",
    "out", "target", ".idea", ".vscode", "scratch", "coverage", "htmlcov",
    "migrations", ".refactor", ".diagnostics",
})
IGNORED_RECONCILE_DIRS = IGNORED_WORKSPACE_DIRS


def check_git_dirty(workspace: Path) -> tuple[bool, list[str]]:
    """Check working tree for uncommitted changes, ignoring .diagnostics/ and .refactor/."""
    try:
        res = subprocess.run(["git", "status", "--porcelain"], cwd=workspace, capture_output=True, text=True, timeout=5.0, check=False)
        if res.returncode != 0:
            return False, []
    except Exception:
        return False, []
    dirty = [
        line[3:].strip().replace("\\", "/") for line in res.stdout.splitlines()
        if len(line.strip()) >= 3 and not line[3:].strip().replace("\\", "/").startswith((".diagnostics/", ".refactor/"))
    ]
    return len(dirty) > 0, dirty


def checkout_micro_branch(workspace: Path, branch_name: str) -> tuple[bool, str]:
    """Create and checkout micro-branch for defect isolation."""
    for flag in (["-b", branch_name], [branch_name]):
        try:
            res = subprocess.run(["git", "checkout", *flag], cwd=workspace, capture_output=True, text=True, timeout=5.0, check=False)
            if res.returncode == 0:
                return True, branch_name
        except Exception as exc:
            return False, str(exc)
    return False, f"Failed to checkout {branch_name}"


def _find_symbol_lineno(tree: ast.AST, symbol: str) -> Optional[int]:
    """Locate line number of `symbol` or `ClassName.method_name` in parsed AST."""
    if "." in symbol:
        cls_target, meth_target = symbol.split(".", 1)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == cls_target:
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == meth_target:
                        return child.lineno
    short = symbol.split(".")[-1]
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in (symbol, short):
            return node.lineno
    return None


def reconcile_defect(workspace: Path, defect: dict[str, Any]) -> dict[str, Any]:
    """Reconcile defect file and line number dynamically if code moved during refactoring."""
    target_path = workspace / defect.get("file", "")
    symbol = defect.get("symbol", "")
    if target_path.is_file() and target_path.suffix == ".py":
        try:
            lineno = _find_symbol_lineno(ast.parse(target_path.read_text(encoding="utf-8", errors="replace")), symbol)
            if lineno is not None:
                defect["line"] = lineno
        except Exception:
            pass
        return defect

    short = symbol.split(".")[-1] if symbol else ""
    if short:
        for p in workspace.rglob("*.py"):
            if any(part in IGNORED_RECONCILE_DIRS for part in p.parts):
                continue
            try:
                content = p.read_text(encoding="utf-8", errors="replace")
                if short in content:
                    lineno = _find_symbol_lineno(ast.parse(content), symbol)
                    if lineno is not None:
                        defect["file"] = str(p.relative_to(workspace)).replace("\\", "/")
                        defect["line"] = lineno
                        return defect
            except Exception:
                continue
    return defect
