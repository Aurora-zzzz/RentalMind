"""Current-case listing decision state.

This store is intentionally separate from the four long-term Memory layers.
It keeps only the latest recommendation references and explicit user actions
for one ``user_id + session_id`` pair.  The default implementation is
in-memory; a Redis adapter can be added later without changing Tool or
Runtime contracts.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol


class DecisionStoreError(RuntimeError):
    """Raised when a current-case listing reference cannot be resolved."""


@dataclass(frozen=True, slots=True)
class ListingDecisionState:
    user_id: str
    session_id: str
    last_candidates: tuple[dict[str, Any], ...] = ()
    favorites: tuple[str, ...] = ()
    excluded: tuple[dict[str, Any], ...] = ()
    selected: dict[str, Any] | None = None
    decision_log: tuple[dict[str, Any], ...] = ()
    version: int = 1
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "last_candidates": copy.deepcopy(list(self.last_candidates)),
            "favorites": list(self.favorites),
            "excluded": copy.deepcopy(list(self.excluded)),
            "selected": copy.deepcopy(self.selected),
            "decision_log": copy.deepcopy(list(self.decision_log)),
            "updated_at": self.updated_at,
        }


class ListingDecisionStore(Protocol):
    async def get_context(self, user_id: str, session_id: str) -> ListingDecisionState:
        ...

    async def save_candidates(
        self,
        user_id: str,
        session_id: str,
        candidates: list[dict[str, Any]],
    ) -> ListingDecisionState:
        ...

    async def save_decision(
        self,
        user_id: str,
        session_id: str,
        listing_ref: str | None,
        action: str,
        reason: str = "",
    ) -> ListingDecisionState:
        ...


class InMemoryListingDecisionStore:
    """Deterministic current-session store for the phase 8A MVP."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], ListingDecisionState] = {}

    async def get_context(self, user_id: str, session_id: str) -> ListingDecisionState:
        key = _key(user_id, session_id)
        state = self._items.get(key) or _empty_state(user_id, session_id)
        return _copy_state(state)

    async def save_candidates(
        self,
        user_id: str,
        session_id: str,
        candidates: list[dict[str, Any]],
    ) -> ListingDecisionState:
        state = await self.get_context(user_id, session_id)
        updated = ListingDecisionState(
            user_id=state.user_id,
            session_id=state.session_id,
            last_candidates=tuple(copy.deepcopy(item) for item in candidates),
            favorites=state.favorites,
            excluded=state.excluded,
            selected=state.selected,
            decision_log=state.decision_log,
            version=state.version,
            updated_at=_now(),
        )
        self._items[_key(user_id, session_id)] = updated
        return _copy_state(updated)

    async def save_decision(
        self,
        user_id: str,
        session_id: str,
        listing_ref: str | None,
        action: str,
        reason: str = "",
    ) -> ListingDecisionState:
        normalized_action = str(action or "").strip().lower()
        allowed = {
            "favorite",
            "exclude",
            "select",
            "remove_favorite",
            "undo_exclude",
            "clear_selection",
        }
        if normalized_action not in allowed:
            raise DecisionStoreError("unsupported_decision_action")

        state = await self.get_context(user_id, session_id)
        listing: dict[str, Any] | None = None
        if normalized_action != "clear_selection":
            listing = resolve_listing_reference(state, listing_ref)
        listing_id = str(listing.get("listing_id")) if listing else None
        favorites = list(state.favorites)
        excluded = [copy.deepcopy(item) for item in state.excluded]
        selected = copy.deepcopy(state.selected)
        if normalized_action == "favorite" and listing_id not in favorites:
            assert listing_id is not None
            favorites.append(listing_id)
        elif normalized_action == "remove_favorite":
            favorites = [value for value in favorites if value != listing_id]
        elif normalized_action == "exclude":
            assert listing_id is not None
            if not any(item.get("listing_id") == listing_id for item in excluded):
                excluded.append({"listing_id": listing_id, "reason": reason[:200]})
        elif normalized_action == "undo_exclude":
            excluded = [item for item in excluded if item.get("listing_id") != listing_id]
        elif normalized_action == "select":
            assert listing_id is not None
            selected = {"listing_id": listing_id, "reason": reason[:200]}
        elif normalized_action == "clear_selection":
            selected = None

        decision_log = list(state.decision_log)
        decision_log.append(
            {
                "listing_id": listing_id,
                "action": normalized_action,
                "reason": reason[:200],
                "at": _now(),
            }
        )
        updated = ListingDecisionState(
            user_id=state.user_id,
            session_id=state.session_id,
            last_candidates=state.last_candidates,
            favorites=tuple(favorites),
            excluded=tuple(excluded),
            selected=selected,
            decision_log=tuple(decision_log),
            version=state.version,
            updated_at=_now(),
        )
        self._items[_key(user_id, session_id)] = updated
        return _copy_state(updated)


def resolve_listing_reference(
    state: ListingDecisionState,
    listing_ref: str | None,
) -> dict[str, Any]:
    reference = str(listing_ref or "").strip().upper()
    if not reference:
        raise DecisionStoreError("listing_reference_required")
    for candidate in state.last_candidates:
        alias = str(candidate.get("alias") or "").strip().upper()
        listing_id = str(candidate.get("listing_id") or "").strip().upper()
        if reference in {alias, listing_id}:
            return copy.deepcopy(candidate)
    raise DecisionStoreError("listing_context_missing_or_reference_unknown")


def _empty_state(user_id: str, session_id: str) -> ListingDecisionState:
    return ListingDecisionState(
        user_id=user_id,
        session_id=session_id,
        updated_at=_now(),
    )


def _copy_state(state: ListingDecisionState) -> ListingDecisionState:
    value = state.to_dict()
    return ListingDecisionState(
        user_id=str(value["user_id"]),
        session_id=str(value["session_id"]),
        last_candidates=tuple(value["last_candidates"]),
        favorites=tuple(value["favorites"]),
        excluded=tuple(value["excluded"]),
        selected=value["selected"],
        decision_log=tuple(value["decision_log"]),
        version=int(value["version"]),
        updated_at=str(value["updated_at"]),
    )


def _key(user_id: str, session_id: str) -> tuple[str, str]:
    if not str(user_id).strip() or not str(session_id).strip():
        raise DecisionStoreError("user_id_and_session_id_required")
    return str(user_id), str(session_id)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


__all__ = [
    "DecisionStoreError",
    "InMemoryListingDecisionStore",
    "ListingDecisionState",
    "ListingDecisionStore",
    "resolve_listing_reference",
]
