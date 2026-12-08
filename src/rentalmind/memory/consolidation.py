"""Policy-only candidate deduplication and conflict filtering."""

from __future__ import annotations

import json
from collections.abc import Sequence

from .models import (
    EpisodicEvent,
    MemoryCandidate,
    MemoryCandidateKind,
    ProfileDocument,
)


class DefaultMemoryConsolidator:
    """Keep candidates that are new and safe to persist.

    The consolidator does not perform storage I/O.  Existing profile values
    are used for exact preference deduplication; episodic IDs are already
    deterministic and therefore idempotent at the store boundary.
    """

    def consolidate(
        self,
        *,
        existing_profile: ProfileDocument | None,
        existing_events: Sequence[EpisodicEvent],
        candidates: Sequence[MemoryCandidate],
    ) -> Sequence[MemoryCandidate]:
        del existing_events
        existing_preferences = set(existing_profile.preferences if existing_profile else ())
        seen: set[str] = set()
        result: list[MemoryCandidate] = []
        for candidate in candidates:
            if candidate.confidence < 0.8 or candidate.contains_sensitive_data:
                continue
            fingerprint = json.dumps(
                {
                    "kind": candidate.kind.value,
                    "payload": dict(candidate.payload),
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            if candidate.kind is MemoryCandidateKind.PROFILE:
                preference = candidate.payload.get("preference")
                removal = candidate.payload.get("remove_preference")
                if isinstance(removal, str) and removal.strip():
                    # A correction is allowed only for an exact existing
                    # preference; it cannot invent a wildcard deletion.
                    if removal not in existing_preferences:
                        continue
                elif not isinstance(preference, str) or not preference.strip():
                    continue
                elif preference in existing_preferences:
                    continue
            result.append(candidate)
        return tuple(result)

