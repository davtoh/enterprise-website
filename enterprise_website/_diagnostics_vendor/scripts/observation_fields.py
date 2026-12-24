#!/usr/bin/env python3
"""Field normalization and patch helpers for observation records.

Keeps multi-element attachment (`elements[]`) and observation relation (`related_ids[]`)
validation isolated from `observation_store.py` so both modules stay well under 350 lines.
"""

import re
from typing import Any

import observation_identity
import observation_perf
import observation_revisions
from observation_traces import (  # noqa: F401
    MAX_TRACES, _sync_traces_from_legacy, apply_trace_ops, hydrate_traces, normalize_traces, sync_primary_trace,
)

MAX_ELEMENTS = 20
MAX_RELATED = 30
MAX_FOLLOWUPS = 50
MAX_IMPORT_ITEMS = 200
OBS_ID_RE = re.compile(r"^OBS-\d+$")
TRIAGE_FIELDS = ("root_cause", "linked_plan", "resolution", "linked_commit", "proposed_guard")
PROVENANCE_FIELDS = (
    "resolved_plan", "resolved_milestone", "resolved_task", "base_commit", "confirmed_at", "confirmed_note",
    "created_source", "created_cid",
)
META_FIELDS = TRIAGE_FIELDS + PROVENANCE_FIELDS
MUTABLE_IMPORT_FIELDS = (
    "kind", "message", "page_path", "selector", "rect", "attrs", "elements",
    "related_ids", "recording_id", "window", "timeline", "traces", "status", "missed_by", "perf_snapshot",
) + META_FIELDS


def hydrate_record_extras(rec: dict[str, Any], max_timeline: int) -> None:
    """Hydrate `traces[]` and validate optional `perf_snapshot` on incoming records."""
    hydrate_traces(rec, max_timeline)
    if "perf_snapshot" in rec:
        rec["perf_snapshot"] = observation_perf.normalize_perf_snapshot(rec["perf_snapshot"])


def has_prior_resolution(entry: dict[str, Any]) -> bool:
    """Return True when *entry* carries resolution provenance or resolved/confirmed history."""
    if any(entry.get(k) for k in ("resolution", "linked_commit", "resolved_plan", "resolved_milestone", "resolved_task", "base_commit", "confirmed_at")):
        return True
    return any(isinstance(h, dict) and h.get("to") in ("resolved", "confirmed") for h in (entry.get("history") or []))


def can_undo_transition(entry: dict[str, Any], old_status: str, new_status: str, clean: dict[str, Any]) -> bool:
    """Validate optional `undo_reopen` flag and return True if an explicit Undo transition is allowed."""
    if "undo_reopen" not in clean:
        return False
    flag = clean["undo_reopen"]
    if not isinstance(flag, bool):
        raise ValueError("undo_reopen must be a boolean")
    if not flag or not has_prior_resolution(entry):
        return False
    return (old_status == "open" and new_status in ("resolved", "confirmed")) or (
        old_status == "confirmed" and new_status == "resolved"
    )


def apply_followup_patch(
    entry: dict[str, Any], clean: dict[str, Any], old_status: str, before_msg: str, max_message: int, now: str
) -> None:
    """Preserve immutable `original_message` on reopen/follow-up and append structured `followups[]`."""
    reopened = old_status in ("resolved", "confirmed") and entry["status"] == "open"
    raw_fu = clean["followup"] if "followup" in clean else clean.get("add_followup")
    if raw_fu is not None:
        if isinstance(raw_fu, str):
            note, author = raw_fu.strip(), ""
        elif isinstance(raw_fu, dict):
            if not isinstance(raw_fu.get("note"), str):
                raise ValueError("followup.note must be a string")
            note = raw_fu["note"].strip()
            author = str(raw_fu.get("author") or "").strip()[:80]
        else:
            raise ValueError("followup must be a string or object with a 'note' field")
        if not note:
            raise ValueError("followup note cannot be empty")
        if not entry.get("original_message"):
            entry["original_message"] = before_msg
        fups = [f for f in (entry.get("followups") or []) if isinstance(f, dict)]
        fups.append({"ts": now, "note": note[:max_message], "author": author, "status_from": old_status, "status_to": entry["status"]})
        entry["followups"] = fups[-MAX_FOLLOWUPS:]
    elif reopened:
        if not entry.get("original_message"):
            entry["original_message"] = before_msg
        entry.setdefault("followups", [])
    elif "message" in clean and entry["message"] != before_msg and (has_prior_resolution(entry) or entry.get("followups")):
        if not entry.get("original_message"):
            entry["original_message"] = before_msg


def merge_dedup_record(entry: dict[str, Any], rec: dict[str, Any]) -> None:
    """On a deduplicated POST: adopt the first trace and merge `related_ids` without losing existing links."""
    if entry.get("recording_id") is None and rec.get("traces"):
        entry["traces"] = list(rec["traces"])
        sync_primary_trace(entry)
    if rec.get("related_ids"):
        entry["related_ids"] = normalize_related_ids(
            list(entry.get("related_ids") or []) + list(rec["related_ids"]), self_id=str(entry.get("id") or "")
        )


def _normalize_one_element(item: Any) -> dict[str, Any]:
    """Validate and normalize a single `{selector, rect, attrs}` reference."""
    if not isinstance(item, dict):
        raise ValueError("each element must be an object")
    sel = str(item.get("selector") or "").strip()
    if not sel:
        raise ValueError("each element requires a non-empty selector")
    rect = item.get("rect")
    if rect is not None and not isinstance(rect, dict):
        raise ValueError("element rect must be an object or null")
    attrs = item.get("attrs", {})
    if not isinstance(attrs, dict):
        raise ValueError("element attrs must be an object")
    return {"selector": sel, "rect": rect, "attrs": attrs}


def normalize_elements(
    elements: Any, selector: str = "", rect: Any = None, attrs: Any = None
) -> list[dict[str, Any]]:
    """Normalize `elements[]`, hydrating from legacy `selector`/`rect`/`attrs` when omitted."""
    if elements is None:
        sel = str(selector or "").strip()
        if not sel:
            return []
        r = rect if isinstance(rect, dict) else None
        a = attrs if isinstance(attrs, dict) else {}
        return [{"selector": sel, "rect": r, "attrs": a}]
    if not isinstance(elements, list):
        raise ValueError("elements must be an array")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in elements:
        el = _normalize_one_element(raw)
        if el["selector"] in seen:
            continue
        seen.add(el["selector"])
        out.append(el)
        if len(out) >= MAX_ELEMENTS:
            break
    return out


def sync_primary_element(target: dict[str, Any]) -> None:
    """Mirror `elements[0]` into legacy `selector`, `rect`, and `attrs` fields."""
    els = target.get("elements") or []
    if els:
        first = els[0]
        target["selector"] = first["selector"]
        target["rect"] = first.get("rect")
        target["attrs"] = first.get("attrs") or {}
    else:
        target["selector"] = ""
        target["rect"] = None
        target["attrs"] = {}


def normalize_related_ids(value: Any, self_id: str = "") -> list[str]:
    """Validate, uppercase, deduplicate, and self-exclude `OBS-NNN` relation IDs."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("related_ids must be an array")
    self_key = (self_id or "").strip().upper()
    out: list[str] = []
    seen: set[str] = set()
    for raw in value:
        item = str(raw or "").strip().upper()
        if not OBS_ID_RE.fullmatch(item):
            raise ValueError(f"invalid related_id {raw!r}; expected OBS-NNN")
        if (self_key and item == self_key) or item in seen:
            continue
        seen.add(item)
        out.append(item)
        if len(out) >= MAX_RELATED:
            break
    return out


def _apply_element_patch(entry: dict[str, Any], clean: dict[str, Any]) -> None:
    """Apply `elements` or legacy `selector`/`rect`/`attrs` updates with bidirectional sync."""
    if "elements" in clean:
        entry["elements"] = normalize_elements(clean["elements"])
        sync_primary_element(entry)
        return
    if not any(k in clean for k in ("selector", "rect", "attrs")):
        return
    if "selector" in clean:
        entry["selector"] = str(clean["selector"] or "")
    if "rect" in clean:
        if clean["rect"] is not None and not isinstance(clean["rect"], dict):
            raise ValueError("rect must be an object or null")
        entry["rect"] = clean["rect"]
    if "attrs" in clean:
        if not isinstance(clean["attrs"], dict):
            raise ValueError("attrs must be an object")
        entry["attrs"] = clean["attrs"]
    sel = str(entry.get("selector") or "").strip()
    if not sel and "selector" in clean:
        entry["elements"] = []
        sync_primary_element(entry)
    elif sel:
        first = {"selector": sel, "rect": entry.get("rect"), "attrs": entry.get("attrs") or {}}
        tail = [e for e in (entry.get("elements") or []) if isinstance(e, dict) and e.get("selector") != sel]
        entry["elements"] = ([first] + tail)[:MAX_ELEMENTS]


def apply_patch_fields(
    entry: dict[str, Any],
    clean: dict[str, Any],
    kinds: tuple[str, ...],
    max_message: int,
    max_timeline: int,
) -> None:
    """Apply validated editable fields onto an existing catalog observation entry."""
    if "kind" in clean:
        if clean["kind"] not in kinds:
            raise ValueError(f"invalid kind {clean['kind']!r}; expected one of {', '.join(kinds)}")
        entry["kind"] = clean["kind"]
    if "message" in clean:
        entry["message"] = str(clean["message"] or "")[:max_message]
    if "page_path" in clean:
        entry["page_path"] = str(clean["page_path"] or "")
    _apply_element_patch(entry, clean)
    prev_rid = entry.get("recording_id")
    if "related_ids" in clean:
        entry["related_ids"] = normalize_related_ids(clean["related_ids"], self_id=str(entry.get("id") or ""))
    if "recording_id" in clean:
        entry["recording_id"] = str(clean["recording_id"]) if clean["recording_id"] else None
    if "window" in clean:
        if clean["window"] is not None and not isinstance(clean["window"], dict):
            raise ValueError("window must be an object or null")
        entry["window"] = clean["window"]
    if "timeline" in clean:
        if not isinstance(clean["timeline"], list):
            raise ValueError("timeline must be an array")
        entry["timeline"] = list(clean["timeline"])[-max_timeline:]
    _sync_traces_from_legacy(entry, clean, prev_rid, max_timeline)
    apply_trace_ops(entry, clean, max_timeline)
    if "perf_snapshot" in clean:
        entry["perf_snapshot"] = observation_perf.normalize_perf_snapshot(clean["perf_snapshot"])
    for field in PROVENANCE_FIELDS:
        if field in clean:
            entry[field] = str(clean[field] or "")


def validate_import_payload(payload: Any) -> list[dict[str, Any]]:
    """Validate an observation import bundle and return its object items."""
    if not isinstance(payload, dict) or not isinstance(payload.get("observations"), list):
        raise ValueError("import payload must be an object with an 'observations' array")
    items = payload["observations"]
    if len(items) > MAX_IMPORT_ITEMS:
        raise ValueError(f"import exceeds {MAX_IMPORT_ITEMS} observations")
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"observation at index {idx} must be an object")
    return items


def apply_import_metadata(
    entry: dict[str, Any], raw: dict[str, Any], valid_statuses: tuple[str, ...], parse_missed: Any
) -> None:
    """Copy validated optional lifecycle and triage metadata onto an import candidate."""
    if "status" in raw and raw["status"] is not None:
        if raw["status"] not in valid_statuses:
            raise ValueError(f"invalid status {raw['status']!r}")
        entry["status"] = raw["status"]
    for key in ("first_seen", "last_seen"):
        if isinstance(raw.get(key), str) and raw[key].strip():
            entry[key] = raw[key].strip()
    if "occurrence_count" in raw and raw["occurrence_count"] is not None:
        if isinstance(raw["occurrence_count"], bool):
            raise ValueError("occurrence_count must be an integer")
        try:
            entry["occurrence_count"] = max(1, int(raw["occurrence_count"]))
        except (TypeError, ValueError) as exc:
            raise ValueError("occurrence_count must be an integer") from exc
    for field in META_FIELDS + ("source_url",):
        if isinstance(raw.get(field), str) and raw[field]:
            entry[field] = raw[field]
    if "missed_by" in raw and raw["missed_by"] is not None:
        entry["missed_by"] = parse_missed(raw["missed_by"])


def merge_imported_entry(existing: dict[str, Any], candidate: dict[str, Any], now: str) -> bool:
    """Update *existing* in place from *candidate*; return False if nothing changed."""
    if all(existing.get(k) == candidate.get(k) for k in MUTABLE_IMPORT_FIELDS):
        return False
    old_status = str(existing.get("status") or "open")
    for field in MUTABLE_IMPORT_FIELDS:
        if field in candidate:
            existing[field] = candidate[field]
    existing["fingerprint"] = candidate["fingerprint"]
    existing["last_seen"] = now
    existing["occurrence_count"] = max(int(existing.get("occurrence_count") or 1), int(candidate.get("occurrence_count") or 1))
    existing.setdefault("history", []).append({"ts": now, "from": old_status, "to": existing["status"], "note": "imported"})
    return True


def _place_candidates(
    entries: list[dict[str, Any]], candidates: list[dict[str, Any]], allocate_id: Any
) -> tuple[list[tuple[dict[str, Any], dict[str, Any], str]], dict[str, str]]:
    """Match or append every candidate; return (entry, candidate, source ID) rows and the source-to-local ID map."""
    placed = []
    id_map: dict[str, str] = {}
    claimed: set[int] = set()
    for cand in observation_identity.uid_matches_first(entries, candidates):
        source_id = observation_identity.obs_id(cand)
        idx = observation_identity.match_index(entries, cand, claimed)
        if idx is None:
            cand["id"] = allocate_id()
            cand["uid"] = cand.get("uid") or observation_identity.new_uid()
            cand["origin_id"] = source_id
            entries.append(cand)
            idx = len(entries) - 1
        claimed.add(idx)
        entry = entries[idx]
        observation_identity.map_id(id_map, source_id, entry["id"])
        placed.append((entry, cand, source_id))
    return placed, id_map


def apply_import_candidates(
    entries: list[dict[str, Any]], candidates: list[dict[str, Any]], allocate_id: Any, now: str
) -> tuple[dict[str, Any], bool]:
    """Match and merge or append import candidates; return (counts with `dropped_links`, whether entries changed)."""
    counts: dict[str, Any] = {"imported": 0, "updated": 0, "skipped": 0, "dropped_links": []}
    adopted = False
    placed, id_map = _place_candidates(entries, candidates, allocate_id)
    for entry, cand, source_id in placed:
        current = [] if entry is cand else entry.get("related_ids") or []
        links, dropped = observation_identity.remap_links(
            cand.get("related_ids") or [], id_map, entry["id"],
            source_id if observation_identity.same_record(entry, cand) else "", current)
        cand["related_ids"] = links[:MAX_RELATED]
        counts["dropped_links"] += dropped
        if entry is cand:
            counts["imported"] += 1
            continue
        adopted |= observation_identity.adopt_uid(entry, cand)
        before = observation_revisions.snapshot(entry)
        counts["updated" if merge_imported_entry(entry, cand, now) else "skipped"] += 1
        adopted |= observation_revisions.after_import(entry, before, cand)
    return counts, bool(counts["imported"] or counts["updated"] or adopted)
