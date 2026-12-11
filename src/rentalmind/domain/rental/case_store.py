"""Isolated local and Redis workspace storage."""

import hashlib
import json
from typing import Protocol

from .case import RentalCase


class RentalCaseStore(Protocol):
    async def active(self, user: str, session: str) -> RentalCase | None: ...
    async def list(self, user: str) -> list[RentalCase]: ...
    async def save(self, case: RentalCase) -> None: ...
    async def activate(self, user: str, session: str, case_id: str) -> None: ...


class InMemoryRentalCaseStore:
    def __init__(self):
        self.cases = {}
        self.sessions = {}

    async def list(self, user):
        return [RentalCase(**json.loads(row)) for (owner, _), row in self.cases.items() if user == owner]

    async def active(self, user, session):
        case_id = self.sessions.get((user, session))
        return next((case for case in await self.list(user)
                     if case.case_id == case_id and case.status == "active"), None)

    async def save(self, case):
        case.touch()
        self.cases[case.user_id, case.case_id] = json.dumps(case.dump(), ensure_ascii=False)

    async def activate(self, user, session, case_id):
        if not any(case.case_id == case_id and case.status == "active" for case in await self.list(user)):
            raise ValueError("Case is unavailable")
        self.sessions[user, session] = case_id


class RedisRentalCaseStore:
    def __init__(self, client, namespace):
        self.client = client
        self.namespace = namespace

    def _key(self, *parts):
        digest = hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
        return f"{self.namespace}:cases:{digest}"

    async def list(self, user):
        return [RentalCase(**json.loads(row)) for row in await self.client.hvals(self._key(user))]

    async def active(self, user, session):
        case_id = await self.client.get(self._key(user, session))
        if case_id:
            row = await self.client.hget(self._key(user), case_id)
            if row:
                case = RentalCase(**json.loads(row))
                return case if case.status == "active" else None
        return None

    async def save(self, case):
        case.touch()
        await self.client.hset(self._key(case.user_id), case.case_id, json.dumps(case.dump(), ensure_ascii=False))

    async def activate(self, user, session, case_id):
        row = await self.client.hget(self._key(user), case_id)
        if not row or json.loads(row)["status"] != "active":
            raise ValueError("Case is unavailable")
        await self.client.set(self._key(user, session), case_id)
