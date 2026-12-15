"""Apply normalized profile updates as versioned records."""

import hashlib
import json
from math import isfinite
from dataclasses import replace

from ..domain.rental.models import _normalize_rent_type
from .extraction import PROFILE_KEYS, contains_pii
from .models import MemoryRecordStatus, ProfileDocument, ProfileItem


def identity(*data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _normalized(key, value):
    if isinstance(value, str):
        value = value.strip()
    if key == "rent_type":
        if not isinstance(value, str):
            return None
        return _normalize_rent_type(value)
    if key == "budget_max":
        if isinstance(value, str) and value.replace(".", "", 1).isascii() and value.replace(".", "", 1).isdigit():
            value = float(value)
        return value if type(value) in (int, float) and value > 0 and isfinite(value) else None
    if isinstance(value, (list, tuple)):
        unique = {}
        for item in value:
            item = _normalized(key, item)
            unique[json.dumps(item, ensure_ascii=False, sort_keys=True)] = item
        return [unique[token] for token in sorted(unique)]
    return value


def consolidate_profile(user, existing, candidates):
    items = list(existing.items if existing else ())
    version = existing.version if existing else 0
    validated = []
    for candidate in candidates:
        row = dict(candidate.payload)
        key, operation, value = row.get("key"), row.get("operation"), row.get("value")
        if (candidate.confidence < .7 or candidate.contains_sensitive_data or contains_pii(row)
                or key not in PROFILE_KEYS or operation not in ("upsert", "remove")):
            continue
        value = _normalized(key, value)
        if operation == "upsert" and value is None:
            continue
        validated.append((candidate, row, key, operation, value))
    upsert_keys = {key for _, _, key, operation, _ in validated if operation == "upsert"}
    revised = False
    for candidate, row, key, operation, value in validated:
        if operation == "remove" and key in upsert_keys:
            continue
        old = next((i for i, item in enumerate(items)
                    if item.key == key and item.status == MemoryRecordStatus.ACTIVE), None)
        if old is None and operation == "remove" or old is not None and operation == "upsert" and _normalized(key, items[old].value) == value:
            continue
        version += 1
        new_id = identity(user, key, version, value) if operation == "upsert" else None
        if old is not None:
            items[old] = replace(items[old], status=MemoryRecordStatus.SUPERSEDED, superseded_by=new_id)
        if new_id:
            items.append(ProfileItem(new_id, key, value, row.get("category", "preference"),
                                     version=version, source_event_ids=candidate.source_event_ids))
        revised = True
    return ProfileDocument(user, tuple(items), version) if revised else None
