"""Execute bounded, isolated read-only child runs."""

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass

from ..capabilities.registry import CapabilityRegistry
from ..llm.protocol import LLMClient
from ..tools.spec import ToolSpec
from .loop import Runtime
from .events import EventType
from .policy import PolicyDecision
from .state import RunLimits, RunStatus

_in_child = ContextVar("in_child", default=False)
_RESERVED = {"ask_user", "update_plan"}


class ReadOnlyPolicy:
    async def check(self, *, spec, call, run_id):
        allowed = spec.side_effect in {"none", "read"} and spec.name not in _RESERVED
        return PolicyDecision(allowed, None if allowed else "Child runs can only read")


@dataclass(frozen=True)
class SubAgentResult:
    index: int
    status: str
    answer: str | None = None
    error: str | None = None
    observations: tuple = ()


class ParallelSubAgentRunner:
    def __init__(self, *, llm: LLMClient, registry: CapabilityRegistry,
                 allowed_tools: set[str], concurrency: int = 3,
                 limits: RunLimits | None = None) -> None:
        if not 1 <= concurrency <= 8:
            raise ValueError("Child concurrency must be between 1 and 8")
        self.llm = llm
        self.concurrency = concurrency
        self.limits = limits or RunLimits(
            max_iterations=3, max_tool_calls=2, max_failed_tool_calls=2,
            max_retries_per_tool=0, run_timeout_seconds=10,
        )
        if not (
            1 <= self.limits.max_iterations <= 5
            and 0 <= self.limits.max_tool_calls <= 5
            and 0 <= self.limits.max_failed_tool_calls <= 5
            and 0 <= self.limits.max_retries_per_tool <= 1
            and 0 < self.limits.run_timeout_seconds <= 30
            and 0 < self.limits.default_tool_timeout_seconds <= 10
        ):
            raise ValueError("Child execution limits are outside the allowed bounds")
        self.registry = CapabilityRegistry()
        for name in sorted(allowed_tools):
            spec = registry.resolve(name)
            if (
                not isinstance(spec, ToolSpec) or not spec.enabled
                or spec.side_effect not in {"none", "read"} or name in _RESERVED
            ):
                raise ValueError(f"Tool {name!r} cannot be exposed to a child run")
            self.registry.register(spec)

    async def run(self, tasks: list[str]) -> list[SubAgentResult]:
        if _in_child.get():
            raise RuntimeError("Nested child runs are disabled")
        if len(tasks) > 16 or any(not isinstance(task, str) or not task.strip()
                                  or len(task) > 8000 for task in tasks):
            raise ValueError("Provide at most 16 nonempty bounded child tasks")
        semaphore = asyncio.Semaphore(self.concurrency)

        async def execute(index, task):
            async with semaphore:
                runtime = Runtime(
                    llm=self.llm, registry=self.registry, policy=ReadOnlyPolicy(),
                    purpose="subagent",
                )
                token = _in_child.set(True)
                try:
                    result = await runtime.run(user_message=task, limits=self.limits)
                except Exception as exc:
                    return SubAgentResult(index, "failed", error=type(exc).__name__)
                finally:
                    _in_child.reset(token)
                observations = tuple(event.payload["message"]["content"] for event in
                                     runtime.event_log.for_run(result.run_id)
                                     if event.type == EventType.TOOL_RESULT_RECORDED)
                if result.status == RunStatus.COMPLETED:
                    return SubAgentResult(index, "completed", (result.final_message or "")[:8000],
                                          observations=observations)
                status = "timeout" if result.error == "run deadline exceeded" else result.status.value
                return SubAgentResult(index, status, error=result.error or status, observations=observations)

        return list(await asyncio.gather(*(execute(i, task) for i, task in enumerate(tasks))))
