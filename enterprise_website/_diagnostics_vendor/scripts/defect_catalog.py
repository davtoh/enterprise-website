#!/usr/bin/env python3
"""Defect Catalog SSOT & JIT Scaffolder (system-diagnostics).

Manages authoritative defect persistence in <workspace>/.diagnostics/defect_catalog.json
and human-readable DEFECT_CATALOG.md, stateful lifecycle transitions, git safety, and JIT tests.
"""

import ast
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Optional

try:
    from scaffold_templates import (
        CLOSED_STATUSES, build_tactical_test_code, generate_architectural_brief, generate_catalog_markdown,
    )
except ImportError:
    from .scaffold_templates import (  # type: ignore[no-redef]
        CLOSED_STATUSES, build_tactical_test_code, generate_architectural_brief, generate_catalog_markdown,
    )

CATALOG_SCHEMA_VERSION = "1.0"
DIAGNOSTICS_DIRNAME = ".diagnostics"
CATALOG_JSON_FILENAME = "defect_catalog.json"
CATALOG_MD_FILENAME = "DEFECT_CATALOG.md"
GITIGNORE_FILENAME = ".gitignore"
QUARANTINE_DIR = Path("tests") / "quarantine"
ACTIVE_STATUSES = frozenset({"quarantined", "scaffolded", "elevated"})
try:
    from defect_reconcile import (  # noqa: F401
        IGNORED_RECONCILE_DIRS, IGNORED_WORKSPACE_DIRS, _find_symbol_lineno, check_git_dirty, checkout_micro_branch, reconcile_defect,
    )
except ImportError:
    from .defect_reconcile import (  # type: ignore[no-redef] # noqa: F401
        IGNORED_RECONCILE_DIRS, IGNORED_WORKSPACE_DIRS, _find_symbol_lineno, check_git_dirty, checkout_micro_branch, reconcile_defect,
    )



def ensure_diagnostics_dir(workspace: Path) -> Path:
    """Ensure .diagnostics directory and self-contained .gitignore exist."""
    diag_dir = workspace / DIAGNOSTICS_DIRNAME
    diag_dir.mkdir(parents=True, exist_ok=True)
    gitignore = diag_dir / GITIGNORE_FILENAME
    if not gitignore.exists():
        gitignore.write_text(
            "# Auto-generated SSOT defect catalog gitignore\n"
            "# Ignored by default so they never pollute git status; use `git add -f` if versioning is desired.\n*\n",
            encoding="utf-8",
        )
    return diag_dir


def _to_defect_dict(d: Any) -> dict[str, Any]:
    """Normalize a DefectFinding or dict into a standard catalog dictionary."""
    return dict(d) if isinstance(d, dict) else (d.to_dict() if hasattr(d, "to_dict") else asdict(d))


def _merge_scan_defects(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]], prune: bool = False
) -> list[dict[str, Any]]:
    """Reconcile incoming scan findings with prior catalog state by fingerprint."""
    prev_by_fp = {d.get("fingerprint", ""): d for d in existing if d.get("fingerprint")}
    incoming_fps = {d.get("fingerprint", "") for d in incoming if d.get("fingerprint")}
    now_iso = datetime.now(timezone.utc).isoformat()
    merged: list[dict[str, Any]] = []

    for inc in incoming:
        prev = prev_by_fp.get(inc.get("fingerprint", ""))
        if prev:
            prev_st = prev.get("status", "quarantined")
            if prev_st in ("dismissed", "scaffolded", "elevated") or (prev_st == "resolved" and prev.get("explicit_resolution")):
                inc["status"] = prev_st
                for key in ("resolution", "resolved_at", "explicit_resolution"):
                    if key in prev:
                        inc[key] = prev[key]
        merged.append(inc)

    if not prune:
        for fp, prev in prev_by_fp.items():
            if fp not in incoming_fps:
                prev_copy = dict(prev)
                if prev_copy.get("status", "quarantined") in ACTIVE_STATUSES:
                    prev_copy["status"] = "resolved"
                    prev_copy["resolved_at"] = now_iso
                    prev_copy["resolution"] = prev_copy.get("resolution") or "Auto-resolved: defect no longer detected in scan."
                merged.append(prev_copy)

    for idx, item in enumerate(merged, start=1):
        item["id"] = f"DEFECT-{idx:03d}"
    return merged


def _summarize_defect_counts(defect_dicts: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute active, resolved, dismissed, track, and severity summary counts."""
    by_track: dict[str, int] = {"tactical": 0, "architectural": 0}
    by_severity: dict[str, int] = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    active = resolved = dismissed = 0
    for d in defect_dicts:
        st = d.get("status", "quarantined")
        if st == "resolved":
            resolved += 1
        elif st == "dismissed":
            dismissed += 1
        else:
            active += 1
            by_track[d.get("track", "tactical")] = by_track.get(d.get("track", "tactical"), 0) + 1
            by_severity[d.get("severity", "MEDIUM")] = by_severity.get(d.get("severity", "MEDIUM"), 0) + 1
    return {
        "total": active, "active": active, "resolved": resolved,
        "dismissed": dismissed, "total_tracked": len(defect_dicts),
        "by_track": by_track, "by_severity": by_severity,
    }


def save_catalog(
    workspace: Path, defects: list[Any], reconcile_scan: bool = False, prune: bool = False
) -> tuple[Path, Path]:
    """Persist defect catalog to defect_catalog.json (SSOT) and DEFECT_CATALOG.md."""
    diag_dir = ensure_diagnostics_dir(workspace)
    json_path, md_path = diag_dir / CATALOG_JSON_FILENAME, diag_dir / CATALOG_MD_FILENAME
    defect_dicts = [_to_defect_dict(d) for d in defects]
    if reconcile_scan and json_path.is_file():
        defect_dicts = _merge_scan_defects(load_catalog(workspace).get("defects", []), defect_dicts, prune=prune)
    elif prune:
        defect_dicts = [d for d in defect_dicts if d.get("status", "quarantined") not in CLOSED_STATUSES]

    catalog_data = {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "workspace": str(workspace.resolve()).replace("\\", "/"),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "summary": _summarize_defect_counts(defect_dicts),
        "defects": defect_dicts,
    }
    json_path.write_text(json.dumps(catalog_data, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(generate_catalog_markdown(catalog_data), encoding="utf-8")
    return json_path, md_path


def load_catalog(workspace: Path) -> dict[str, Any]:
    """Load defect catalog JSON from workspace .diagnostics/ directory."""
    json_path = workspace / DIAGNOSTICS_DIRNAME / CATALOG_JSON_FILENAME
    empty = {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "workspace": str(workspace.resolve()).replace("\\", "/"),
        "updated_at": "",
        "summary": {
            "total": 0, "active": 0, "resolved": 0, "dismissed": 0, "total_tracked": 0,
            "by_track": {"tactical": 0, "architectural": 0}, "by_severity": {"HIGH": 0, "MEDIUM": 0, "LOW": 0},
        },
        "defects": [],
    }
    if not json_path.is_file():
        return empty
    try:
        return json.loads(json_path.read_text(encoding="utf-8"))
    except Exception:
        return empty


def update_defect_status(
    workspace: Path, defect_id_or_fp: str, new_status: str, note: str = "", include_resolved: bool = False
) -> list[dict[str, Any]]:
    """Mark one or more comma-separated defect IDs/fingerprints (or active rule_ids) as resolved or dismissed."""
    defects = load_catalog(workspace).get("defects", [])
    keys = {k.strip().upper() for k in defect_id_or_fp.split(",") if k.strip()}
    now_iso, updated = datetime.now(timezone.utc).isoformat(), []
    for d in defects:
        explicit = d.get("id", "").upper() in keys or d.get("fingerprint", "").upper() in keys
        if not (explicit or d.get("rule_id", "").upper() in keys):
            continue
        if not explicit and not include_resolved and d.get("status", "quarantined") not in ACTIVE_STATUSES:
            continue
        d.update({"status": new_status, "resolved_at": now_iso, "resolution": note or f"Marked {new_status} via CLI.", "explicit_resolution": True})
        updated.append(d)
    if not updated:
        raise ValueError(f"Defect '{defect_id_or_fp}' not found in catalog ({len(defects)} tracked).")
    save_catalog(workspace, defects, reconcile_scan=False)
    return updated


def scaffold_tactical_test(workspace: Path, defect: dict[str, Any]) -> Path:
    """Synthesize failing-first reproduction test in tests/quarantine/."""
    q_dir = workspace / QUARANTINE_DIR
    q_dir.mkdir(parents=True, exist_ok=True)
    init_file = q_dir / "__init__.py"
    if not init_file.exists():
        init_file.write_text("", encoding="utf-8")
    d_id = defect.get("id", "DEFECT-001")
    test_path = q_dir / f"test_{re.sub(r'[^a-zA-Z0-9_]', '_', d_id.lower())}.py"
    test_path.write_text(
        build_tactical_test_code(
            d_id=d_id, rule_id=defect.get("rule_id", "UNKNOWN_RULE"), rel_file=defect.get("file", ""),
            symbol=defect.get("symbol", ""), message=defect.get("message", ""), suggested_fix=defect.get("suggested_fix", ""),
        ),
        encoding="utf-8",
    )
    return test_path


def scaffold_defect(
    workspace: Path, defect_id_or_fp: str, branch: bool = False, elevate: bool = False, fix: bool = False
) -> dict[str, Any]:
    """Unlock and scaffold defect for remediation via /app-debugger or /frontier-architect."""
    defects = load_catalog(workspace).get("defects", [])
    target_key = defect_id_or_fp.strip().upper()
    found = next((d for d in defects if d.get("id", "").upper() == target_key or d.get("fingerprint", "").upper() == target_key), None)
    if not found:
        raise ValueError(f"Defect '{defect_id_or_fp}' not found in catalog ({len(defects)} defect(s) indexed).")
    found = reconcile_defect(workspace, found)
    branch_name: Optional[str] = None
    if branch:
        is_dirty, dirty_files = check_git_dirty(workspace)
        if is_dirty:
            print(f"[Safety Notice] Working tree contains uncommitted edits ({len(dirty_files)} file(s)); skipping branch checkout to protect unstaged work.", file=sys.stderr)
        else:
            b_target = f"fix/defect-{found.get('id', '001').lower().replace('defect-', '')}"
            ok, _ = checkout_micro_branch(workspace, b_target)
            branch_name = b_target if ok else None

    effective_track = "tactical" if fix else ("architectural" if elevate else found.get("track", "tactical"))
    if effective_track == "architectural":
        found["status"] = "elevated"
        save_catalog(workspace, defects)
        return {"status": "elevated", "track": "architectural", "defect": found, "brief": generate_architectural_brief(found), "branch": branch_name, "instructions": "Invoke /frontier-architect and /grill-me for a 3-tier redesign."}

    test_file = scaffold_tactical_test(workspace, found)
    found["status"] = "scaffolded"
    save_catalog(workspace, defects)
    rel_test = str(test_file.relative_to(workspace)).replace("\\", "/")
    return {
        "status": "scaffolded", "track": "tactical", "defect": found, "test_file": str(test_file), "test_file_rel": rel_test, "branch": branch_name,
        "commands": [f"python -m unittest {rel_test}", f"# Apply fix in {found.get('file', '')}, then re-verify:", f"python -m unittest {rel_test}"],
    }


def cmd_scaffold_defect(args: Any) -> int:
    """CLI handler for `diagnose.py scaffold-defect`."""
    workspace = Path(args.path).resolve() if getattr(args, "path", None) else Path.cwd()
    try:
        res = scaffold_defect(workspace, args.id, getattr(args, "branch", False), getattr(args, "elevate", False), getattr(args, "fix", False))
    except Exception as exc:
        print(f"[diagnose scaffold-defect] Error: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(res, indent=2))
        return 0
    d = res["defect"]
    print(f"\n=== Defect Remediation Dispatch: {d.get('id')} ({res['track'].upper()}) ===\nFile: {d.get('file')}:{d.get('line')} | Rule: {d.get('rule_id')}")
    print(res.get("brief", "") if res["track"] == "architectural" else f"Quarantine Test: {res.get('test_file_rel')}")
    return 0


def cmd_status_transition(args: Any, target_status: str) -> int:
    """CLI handler for `resolve-defect` and `dismiss-defect`."""
    workspace = Path(args.path).resolve() if getattr(args, "path", None) else Path.cwd()
    note = getattr(args, "note", None) or getattr(args, "reason", None) or ""
    try:
        updated = update_defect_status(
            workspace, args.id, target_status, note=note,
            include_resolved=getattr(args, "include_resolved", False),
        )
    except Exception as exc:
        print(f"[diagnose {target_status}-defect] Error: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps({"status": target_status, "updated_count": len(updated), "defects": updated}, indent=2))
        return 0
    print(f"[diagnose] Marked {len(updated)} defect(s) as '{target_status}': {', '.join(d.get('id', '') for d in updated)}")
    return 0
