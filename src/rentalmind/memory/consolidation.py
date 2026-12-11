"""Apply normalized profile updates as versioned records."""

import hashlib
import json
from dataclasses import replace

from .extraction import PROFILE_KEYS, contains_pii
from .models import MemoryRecordStatus, ProfileDocument, ProfileItem


def identity(*data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def consolidate_profile(user, existing, candidates):
    items = list(existing.items if existing else ())
    version = existing.version if existing else 0
    revised = False
    for candidate in candidates:
        row = dict(candidate.payload)
        key, operation, value = row.get("key"), row.get("operation"), row.get("value")
        if (candidate.confidence < .7 or candidate.contains_sensitive_data or contains_pii(row)
                or key not in PROFILE_KEYS or operation not in ("upsert", "remove")):
            continue
        old = next((i for i, item in enumerate(items)
                    if item.key == key and item.status == MemoryRecordStatus.ACTIVE), None)
        if old is None and operation == "remove" or old is not None and operation == "upsert" and items[old].value == value:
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
