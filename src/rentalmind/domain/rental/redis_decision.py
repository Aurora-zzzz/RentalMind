"""Redis-backed current-case listing decision state."""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from .decision import (
    DecisionStoreError,
    ListingDecisionState,
    resolve_listing_reference,
)


class RedisListingDecisionStore:
    """Persist the current listing case without mixing it into four-layer Memory."""

    def __init__(
        self,
        client: Any,
        *,
        namespace: str = "rentalmindpy",
        ttl_seconds: int = 30 * 24 * 3600,
    ) -> None:
        if client is None:
            raise ValueError("Redis client is required")
        if not namespace.strip():
            raise ValueError("namespace must not be empty")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self.client = client
        self.namespace = namespace
        self.ttl_seconds = ttl_seconds

    async def get_context(self, user_id: str, session_id: str) -> ListingDecisionState:
        key = self._key(user_id, session_id)
        raw = self.client.get(key)
        raw = await _maybe_await(raw)
        if raw is None:
            return _empty_state(user_id, session_id)
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        try:
            return _from_dict(json.loads(str(raw)))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise DecisionStoreError("listing_decision_state_invalid") from exc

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
        await self._save(updated)
        return updated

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
        await self._save(updated)
        return updated

    async def _save(self, state: ListingDecisionState) -> None:
        payload = json.dumps(state.to_dict(), ensure_ascii=False, sort_keys=True)
        setter = getattr(self.client, "set", None)
        if setter is None:
            raise DecisionStoreError("redis_set_unavailable")
        result = setter(self._key(state.user_id, state.session_id), payload, ex=self.ttl_seconds)
        await _maybe_await(result)

    def _key(self, user_id: str, session_id: str) -> str:
        if not str(user_id).strip() or not str(session_id).strip():
            raise DecisionStoreError("user_id_and_session_id_required")
        digest = hashlib.sha256(f"{user_id}\0{session_id}".encode("utf-8")).hexdigest()
        return f"{self.namespace}:listing-decision:{digest}"


async def _maybe_await(value: Any) -> Any:
    if hasattr(value, "__await__"):
        return await value
    return value


def _empty_state(user_id: str, session_id: str) -> ListingDecisionState:
    return ListingDecisionState(user_id=user_id, session_id=session_id, updated_at=_now())


def _from_dict(value: dict[str, Any]) -> ListingDecisionState:
    return ListingDecisionState(
        user_id=str(value["user_id"]),
        session_id=str(value["session_id"]),
        last_candidates=tuple(copy.deepcopy(value.get("last_candidates") or [])),
        favorites=tuple(str(item) for item in value.get("favorites") or []),
        excluded=tuple(copy.deepcopy(value.get("excluded") or [])),
        selected=copy.deepcopy(value.get("selected")),
        decision_log=tuple(copy.deepcopy(value.get("decision_log") or [])),
        version=int(value.get("version", 1)),
        updated_at=str(value.get("updated_at") or ""),
    )


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


__all__ = ["RedisListingDecisionStore"]
