"""The configurable civic taxonomy (PRD FR-03, FR-08): categories, issue types and the category -> department mapping.

Defaults live in config.py. An administrator's edit is stored in `settings['taxonomy']`, validated here, and takes effect in
every process within a minute (`refresh`). Changing categories or issue types changes the questions put to the decider, so it
changes the prompt version and the affected analyses show up as stale; changing only departments re-maps analytics at once.
"""

from __future__ import annotations

import hashlib
import json
import re
import time

from . import config, db

NOT_CIVIC = "not_civic"
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")
_DEFAULT = {"categories": config.CATEGORIES, "issue_types": config.ISSUE_TYPES, "departments": config.DEPARTMENTS}
_doc: dict = _DEFAULT
_loaded_at = 0.0


def categories() -> dict[str, str]:
    return _doc["categories"]


def civic_categories() -> list[str]:
    return [c for c in _doc["categories"] if c != NOT_CIVIC]


def issue_types() -> dict[str, dict[str, str]]:
    return _doc["issue_types"]


def departments() -> dict[str, list[str]]:
    return _doc["departments"]


def dept_of(category: str | None) -> str | None:
    for dept, cats in _doc["departments"].items():
        if category in cats:
            return dept
    return None


def label_hash() -> str:
    """Identifies the label space. Empty for the shipped defaults so prompt versions stay readable."""
    if _doc["categories"] == config.CATEGORIES and _doc["issue_types"] == config.ISSUE_TYPES:
        return ""
    body = json.dumps({"c": _doc["categories"], "i": _doc["issue_types"]}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()[:8]


def validate(doc: dict) -> dict:
    """Returns a clean document or raises ValueError with a message an administrator can act on."""
    if not isinstance(doc, dict):
        raise ValueError("the taxonomy must be an object")
    cats, issues, depts = doc.get("categories"), doc.get("issue_types", {}), doc.get("departments")
    if not isinstance(cats, dict) or len(cats) < 2:
        raise ValueError("categories must map at least two ids to descriptions")
    if NOT_CIVIC not in cats:
        raise ValueError(f"the category '{NOT_CIVIC}' is required: it is how posts outside the taxonomy are recognised")
    if len(cats) > 40:
        raise ValueError("at most 40 categories")
    for cid, desc in cats.items():
        if not _ID_RE.fullmatch(cid):
            raise ValueError(f"category id '{cid}': lowercase letters, digits and underscores, starting with a letter")
        if not str(desc).strip():
            raise ValueError(f"category '{cid}' needs a description; the model reads it")
    if not isinstance(issues, dict):
        raise ValueError("issue_types must map a category id to {issue id: description}")
    for cid, opts in issues.items():
        if cid not in cats:
            raise ValueError(f"issue_types names an unknown category '{cid}'")
        if not isinstance(opts, dict) or not opts:
            raise ValueError(f"issue_types['{cid}'] must be a non-empty object")
        for oid in opts:
            if not _ID_RE.fullmatch(oid):
                raise ValueError(f"issue type id '{oid}' under '{cid}' is not a valid id")
    if not isinstance(depts, dict) or not depts:
        raise ValueError("departments must map department names to lists of category ids")
    mapped: set[str] = set()
    for name, members in depts.items():
        if not str(name).strip() or len(name) > 80:
            raise ValueError(f"department name '{name}' is empty or too long")
        if not isinstance(members, list):
            raise ValueError(f"department '{name}' must list category ids")
        for cid in members:
            if cid not in cats:
                raise ValueError(f"department '{name}' names an unknown category '{cid}'")
            if cid == NOT_CIVIC:
                raise ValueError(f"department '{name}' cannot own '{NOT_CIVIC}'")
            mapped.add(cid)
    unmapped = set(cats) - mapped - {NOT_CIVIC}
    if unmapped:
        raise ValueError("every civic category needs a department; unmapped: " + ", ".join(sorted(unmapped)))
    return {"categories": cats, "issue_types": issues, "departments": depts}


async def refresh(force: bool = False) -> None:
    global _doc, _loaded_at
    if not force and time.monotonic() - _loaded_at < 60:
        return
    stored = await db.setting("taxonomy")
    _doc = validate(stored) if stored else _DEFAULT
    _loaded_at = time.monotonic()


async def save(doc: dict) -> dict:
    clean = validate(doc)
    await db.set_setting("taxonomy", clean)
    await refresh(force=True)
    return clean


async def reset() -> None:
    await db.execute("DELETE FROM settings WHERE key='taxonomy'")
    await refresh(force=True)


def document() -> dict:
    return {"categories": _doc["categories"], "issue_types": _doc["issue_types"], "departments": _doc["departments"], "customised": _doc is not _DEFAULT, "label_hash": label_hash()}
