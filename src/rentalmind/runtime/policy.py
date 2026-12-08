"""Minimal policy gateway for phase 1."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..tools.spec import ToolSpec
from .messages import ToolCall


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    allowed: bool
    reason: str | None = None


class ToolPolicy(Protocol):
    async def check(
        self,
        *,
        spec: ToolSpec,
        call: ToolCall,
        run_id: str,
    ) -> PolicyDecision:
        """Return whether the call may execute."""


class AllowAllPolicy:
    async def check(
        self,
        *,
        spec: ToolSpec,
        call: ToolCall,
        run_id: str,
    ) -> PolicyDecision:
        return PolicyDecision(allowed=True)

