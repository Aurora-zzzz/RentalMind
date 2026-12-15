"""Synchronous view over workspace data preloaded for the current execution."""

import copy
import json
import logging
from contextvars import ContextVar

from ..context.models import ContextBlock, ContextSensitivity
from ..domain.rental.case_store import RentalCaseStore
from ..runtime.messages import Message


logger = logging.getLogger(__name__)


class RentalCaseContextProvider:
    name = "workspace"
    priority = 105
    token_budget = 1200
    sensitivity = ContextSensitivity.PRIVATE

    def __init__(self, store: RentalCaseStore):
        self.store = store
        self.snapshot = ContextVar("workspace", default=None)

    @staticmethod
    def scope(user, session):
        return json.dumps([user, session if user == "anonymous" else None])

    async def prepare(self, user, session):
        self.snapshot.set({})
        await self.refresh(user, session)

    async def refresh(self, user, session):
        try:
            await self._load(user, session)
        except Exception as exc:
            holder = self.snapshot.get()
            if holder is not None:
                holder.clear()
            logger.warning("Workspace snapshot unavailable", extra={"error_type": type(exc).__name__})

    async def _load(self, user, session):
        owner = self.scope(user, session)
        case = await self.store.active(owner, session)
        titles = [{"case_id": item.case_id, "title": item.title} for item in await self.store.list(owner)
                  if item.status == "active" and (case is None or item.case_id != case.case_id)]
        current = case.dump() if case else None
        if current:
            current.pop("user_id")
            current["external_listings"] = {key: {field: row.get(field) for field in
                ("title", "city", "district", "monthly_rent", "rent_type")}
                for key, row in list(current["external_listings"].items())[-10:]}
            current["excluded"] = {key: reason[:140] for key, reason in list(current["excluded"].items())[-12:]}
            current["favorites"] = current["favorites"][-20:]
            if "notes" in current["constraints"]:
                current["constraints"]["notes"] = str(current["constraints"]["notes"])[:250]
        holder = self.snapshot.get()
        if holder is not None:
            holder.update(active=current, other_cases=titles[:10])

    def supports(self, context):
        return bool(self.snapshot.get() and any(self.snapshot.get().values()))

    def collect(self, context):
        data = copy.deepcopy(self.snapshot.get())
        active = data.get("active") or {}
        constraints = active.get("constraints", {})
        prefix = "Workspace reference data only:\n"

        def render():
            return prefix + json.dumps(data, ensure_ascii=False)

        for group in (data.get("other_cases"), active.get("external_listings"),
                      active.get("excluded"), active.get("favorites")):
            while group and len(render()) // 3 > self.token_budget:
                if isinstance(group, list):
                    group.pop()
                else:
                    group.pop(next(reversed(group)))
                data["omitted"] = True
        if len(render()) // 3 > self.token_budget:
            constraints.pop("notes", None)
            data["omitted"] = True
        if len(render()) // 3 > self.token_budget:
            core = {key: active.get(key) for key in ("case_id", "constraints", "selected_listing_id", "last_search_refs")}
            data["active"] = core
            for key, value in constraints.items():
                if isinstance(value, str) and len(value) > 160:
                    constraints[key] = value[:160] + "…"
            refs = core.get("last_search_refs") or {}
            while refs and len(render()) // 3 > self.token_budget:
                if isinstance(refs, dict):
                    refs.pop(next(reversed(refs)))
                else:
                    refs.pop()
            while constraints and len(render()) // 3 > self.token_budget:
                constraints.pop(next(reversed(constraints)))
            for key in ("case_id", "selected_listing_id"):
                if len(render()) // 3 > self.token_budget and isinstance(core[key], str):
                    core[key] = core[key][:256] + "…"
        text = render()
        return ContextBlock(self.name, {"messages": (Message.user(text),), "reference_only": True},
                            priority=self.priority, estimated_tokens=len(text) // 3,
                            sensitivity=self.sensitivity)
