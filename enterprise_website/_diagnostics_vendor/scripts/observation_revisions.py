#!/usr/bin/env python3
"""Wording history of an observation, so pull knows which side is newer (the same idea as git commits).

Every change to the wording (kind, page, message, elements) adds a random revision to `revisions`, and the list
travels with the observation. A side is newer only when its history contains what the other side says now; anything
else is for a person to decide. Timestamps and fingerprints cannot tell: status changes move the first, and the
second ignores numbers, letter case and every element after the first.
Each edit also records a hash of the wording it replaced, so a record without revisions (older version, other
server) is recognized while it still says something this observation said before. `wording_key` is that hash for the
current wording: when it does not match the text, something that does not know revisions edited the observation.
Python standard library only.
"""

import hashlib
import json
import re
from typing import Any, NamedTuple
import uuid

MAX_REVISIONS = 100
_REV_RE = re.compile(r"[cr][0-9a-f]{16}")
WORDING_FIELDS = ("kind", "message", "page_path", "selector", "rect", "attrs", "elements")


class Snapshot(NamedTuple):
    """State to take before a change, for :func:`note_edit` and :func:`after_import`."""

    content: str
    key: str
    revisions: list[str]


def new_revision() -> str:
    return "r" + uuid.uuid4().hex[:16]


def wording_key(entry: dict[str, Any]) -> str:
    """Revision derived from what the observation says, for records that carry none."""
    elements = entry.get("elements")
    selectors = [str(e.get("selector") or "") for e in elements if isinstance(e, dict)] if isinstance(elements, list) else []
    selectors = selectors or [s for s in [str(entry.get("selector") or "")] if s]
    basis = [str(entry.get(k) or "") for k in ("kind", "message", "page_path")] + selectors
    return "c" + hashlib.sha256(json.dumps(basis).encode("utf-8")).hexdigest()[:16]


def _valid(raw: Any) -> list[str]:
    """The list when every item is a revision, else []: half a history would prove the wrong thing."""
    if not isinstance(raw, list) or not all(isinstance(r, str) and _REV_RE.fullmatch(r) for r in raw):
        return []
    return list(dict.fromkeys(raw))[-MAX_REVISIONS:]


def revisions(entry: dict[str, Any]) -> list[str]:
    """The entry's revisions, oldest first, the current one last; never empty."""
    known, now, sealed = _valid(entry.get("revisions")), wording_key(entry), entry.get("wording_key")
    if known and sealed and sealed != now:
        return joined(known, [*_valid([sealed]), now])
    return known or [now]


def standing(entry: dict[str, Any]) -> set[str]:
    """Every revision that stands for the current wording: the last one, and those joined with it."""
    known = revisions(entry)
    if entry.get("wording_key") not in (None, wording_key(entry)):
        return {known[-1]}
    return {known[-1], *(r for r in _valid(entry.get("same_wording")) if r in known)}


def joined(older: list[str], newer: list[str]) -> list[str]:
    return ([r for r in older if r not in newer] + newer)[-MAX_REVISIONS:]


def record(entry: dict[str, Any], history: list[str], same: set[str] | None = None) -> None:
    """Store *history* and which of its revisions stand for the current wording; call :func:`seal` if that changes after."""
    entry["revisions"] = history
    seal(entry)
    entry["same_wording"] = [r for r in history[:-1] if r in (same or set())]


def seal(entry: dict[str, Any]) -> None:
    """Note that the history describes the wording as it is now."""
    entry["wording_key"] = wording_key(entry)


def begin(entry: dict[str, Any]) -> dict[str, Any]:
    """Start the history of a new observation."""
    record(entry, [new_revision()])
    return entry


def snapshot(entry: dict[str, Any]) -> Snapshot:
    content = json.dumps([entry.get(k) for k in WORDING_FIELDS], sort_keys=True)
    return Snapshot(content, wording_key(entry), revisions(entry))


def note_edit(entry: dict[str, Any], before: Snapshot) -> None:
    """Add a revision when the wording really changed since *before*."""
    if snapshot(entry).content != before.content:
        record(entry, joined(before.revisions, [before.key, new_revision()]))


def compare(local: dict[str, Any], remote: dict[str, Any]) -> str:
    """`take` (the source is proven newer), `join` (same wording, separate histories), `conflict` (no proof: a
    person decides) or '' (the source says nothing newer)."""
    mine, theirs = revisions(local), revisions(remote)
    if theirs[-1] in mine:
        return ""
    if mine[-1] in theirs:
        return "take"
    if wording_key(local) == wording_key(remote):
        return "join"
    source_behind, source_ahead = bool(standing(remote) & set(mine)), bool(standing(local) & set(theirs))
    if source_behind != source_ahead:
        return "take" if source_ahead else ""
    return "conflict"


def follow(local: dict[str, Any], remote: dict[str, Any]) -> None:
    """The source's wording becomes the local one; call it before copying the wording, then :func:`seal`."""
    same = standing(remote) | (standing(local) if compare(local, remote) == "join" else set())
    record(local, joined(revisions(local), revisions(remote)), same)


def after_import(existing: dict[str, Any], before: Snapshot, cand: dict[str, Any]) -> bool:
    """Revisions of an entry that an import may have overwritten; True when they changed.

    An import replaces the wording even with an older one, which then counts as a new edit made here.
    """
    mine, theirs = before.revisions, revisions(cand)
    reworded = wording_key(cand) != before.key
    if theirs[-1] not in mine and (reworded or theirs[-1].startswith("r")):
        same = standing(cand) | (set() if reworded else standing(existing))
        record(existing, joined(joined(mine, [before.key]) if reworded else mine, theirs), same)
        return True
    if reworded:
        record(existing, joined(mine, [before.key, new_revision()]))
    return reworded
