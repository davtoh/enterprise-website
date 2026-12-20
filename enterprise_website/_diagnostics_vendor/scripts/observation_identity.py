#!/usr/bin/env python3
"""Permanent identity for observations: uids, cross-store matching and link remapping.

`OBS-NNN` is only a local label: two machines both have an OBS-002. The `uid` is what travels
between stores, so import and pull match with it and then translate `related_ids`.
Python standard library only.
"""

import re
from typing import Any, Iterable
import uuid

_UID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
_OBS_ID_RE = re.compile(r"OBS-\d+")


def new_uid() -> str:
    return uuid.uuid4().hex


def clean_uid(value: Any) -> str:
    """Return a usable uid, or '' for a missing or malformed one (treated as an old record)."""
    return value if isinstance(value, str) and _UID_RE.fullmatch(value) else ""


def obs_id(entry: dict[str, Any]) -> str:
    return str(entry.get("id") or "").strip().upper()


def _same_old_record(entry: dict[str, Any], cand: dict[str, Any]) -> bool:
    """Same ID at the source and same `first_seen`; only valid when one side predates uids."""
    if clean_uid(entry.get("uid")) and clean_uid(cand.get("uid")):
        return False
    key, seen = obs_id(cand), cand.get("first_seen")
    return bool(seen and _OBS_ID_RE.fullmatch(key) and (entry.get("origin_id") or obs_id(entry)) == key and entry.get("first_seen") == seen)


def match_index(entries: list[dict[str, Any]], cand: dict[str, Any], claimed: Iterable[int] = ()) -> int | None:
    """Find the local entry for *cand*: uid, then fingerprint, then ID + `first_seen`. Never the ID alone.

    *claimed* entries already matched another record of the same run: two records of one source are two observations.
    """
    uid, fp = clean_uid(cand.get("uid")), cand.get("fingerprint")
    if uid:
        idx = next((i for i, e in enumerate(entries) if e.get("uid") == uid), None)
        if idx is not None:
            return idx
    free = [i for i in range(len(entries)) if i not in claimed]
    idx = next((i for i in free if fp and entries[i].get("fingerprint") == fp), None)
    if idx is None:
        idx = next((i for i in free if _same_old_record(entries[i], cand)), None)
    return idx


def uid_matches_first(entries: list[dict[str, Any]], cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order candidates so a weaker match cannot claim an entry that another candidate owns by uid."""
    known = {e["uid"] for e in entries if clean_uid(e.get("uid"))}
    return sorted(cands, key=lambda c: clean_uid(c.get("uid")) not in known)


def same_record(entry: dict[str, Any], cand: dict[str, Any]) -> bool:
    """False when both sides have a uid and they differ: the same finding, logged separately on two machines."""
    mine, theirs = clean_uid(entry.get("uid")), clean_uid(cand.get("uid"))
    return not (mine and theirs) or mine == theirs


def adopt_uid(entry: dict[str, Any], cand: dict[str, Any]) -> bool:
    """Give an old local entry the uid of the record it matched; True when the entry changed."""
    uid = clean_uid(cand.get("uid"))
    if clean_uid(entry.get("uid")) or not uid:
        return False
    entry["uid"] = uid
    return True


def map_id(id_map: dict[str, str], old_id: str, new_id: str) -> None:
    """Record old -> new; an old ID that names two different observations maps to '' (ambiguous)."""
    if old_id:
        id_map[old_id] = new_id if id_map.get(old_id, new_id) == new_id else ""


def remap_links(
    links: Iterable[str], id_map: dict[str, str], self_id: str, source_id: str = "", current: Iterable[str] = (),
) -> tuple[list[str], list[dict[str, str]]]:
    """Translate links to local IDs; return (links, dropped).

    When some links cannot be translated the incoming list is incomplete, so *current* local
    links are kept. A link this same store already has (`source_id == self_id`) is not a drop.
    """
    mapped: list[str] = []
    unknown: list[str] = []
    for link in links:
        target = id_map.get(link, "")
        (mapped if target else unknown).append(target or link)
    kept = list(current) if unknown else []
    if source_id == self_id:
        unknown = [link for link in unknown if link not in kept]
    out = [link for link in dict.fromkeys(kept + mapped) if link != self_id]
    return out, [{"id": self_id, "link": link} for link in unknown]
