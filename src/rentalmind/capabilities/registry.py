"""Single source of truth for registered capabilities."""

from __future__ import annotations

import re
from collections.abc import Iterable

from .models import (
    CapabilityAvailability,
    CapabilityCandidate,
    CapabilityKind,
    CapabilityQuery,
    CapabilitySpec,
)


class CapabilityRegistry:
    def __init__(self) -> None:
        self._capabilities: dict[tuple[str, str], CapabilitySpec] = {}

    def register(self, spec: CapabilitySpec) -> None:
        key = (spec.name, spec.version)
        if key in self._capabilities:
            raise ValueError(f"capability already registered: {spec.name}@{spec.version}")
        self._capabilities[key] = spec

    def resolve(self, name: str, version: str | None = None) -> CapabilitySpec | None:
        if version is not None:
            return self._capabilities.get((name, version))
        matches = [spec for (spec_name, _), spec in self._capabilities.items() if spec_name == name]
        if not matches:
            return None
        enabled = [spec for spec in matches if spec.enabled]
        executable = [spec for spec in enabled if spec.kind == CapabilityKind.TOOL and callable(getattr(spec, "handler", None))]
        return max(executable or enabled or matches, key=lambda item: _version_sort_key(item.version))

    def available(self) -> tuple[CapabilitySpec, ...]:
        return tuple(self._ordered(spec for spec in self._capabilities.values() if spec.enabled))

    def query(self, query: CapabilityQuery) -> tuple[CapabilityCandidate, ...]:
        candidates: list[CapabilityCandidate] = []
        requested_scopes = set(query.required_scopes)
        requested_tags = set(query.tags)

        for spec in self._ordered(self._capabilities.values()):
            if query.kind is not None and spec.kind != query.kind:
                continue
            if requested_tags and not requested_tags.issubset(spec.tags):
                continue
            if not spec.enabled:
                if query.include_unavailable:
                    candidates.append(
                        CapabilityCandidate.from_spec(
                            spec,
                            availability=CapabilityAvailability.UNAVAILABLE,
                            denial_reason="capability is disabled",
                        )
                    )
                continue
            if not set(spec.required_scopes).issubset(requested_scopes):
                candidates.append(
                    CapabilityCandidate.from_spec(
                        spec,
                        availability=CapabilityAvailability.DENIED,
                        denial_reason="required scopes are not available",
                    )
                )
                continue
            if spec.side_effect not in query.allow_side_effects:
                candidates.append(
                    CapabilityCandidate.from_spec(
                        spec,
                        availability=CapabilityAvailability.DENIED,
                        denial_reason="side effect is not allowed by query",
                    )
                )
                continue
            candidates.append(CapabilityCandidate.from_spec(spec))

        if query.include_unavailable:
            return tuple(candidates)
        return tuple(
            candidate
            for candidate in candidates
            if candidate.availability == CapabilityAvailability.AVAILABLE
        )

    def model_schemas(self) -> tuple[dict[str, object], ...]:
        # Metadata-only Workflow/Agentic Task records are discoverable through
        # query(), but phase 2 exposes only locally executable capabilities to
        # the model.  A future executor can opt in by providing a handler-like
        # execution adapter without changing the registry contract.
        return tuple(
            spec.to_model_schema()
            for spec in self.available()
            if spec.kind == CapabilityKind.TOOL and callable(getattr(spec, "handler", None))
            and spec is self.resolve(spec.name)
        )

    def __len__(self) -> int:
        return len(self._capabilities)

    @staticmethod
    def _ordered(specs: Iterable[CapabilitySpec]) -> tuple[CapabilitySpec, ...]:
        return tuple(sorted(
            specs,
            key=lambda item: (-item.priority, item.name, _version_sort_key(item.version)),
        ))


def _version_sort_key(version: str) -> tuple[tuple[int, object], ...]:
    """Sort common dotted versions naturally without adding a dependency."""

    parts = re.split(r"[.\-_+]", version)
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in parts
    )

