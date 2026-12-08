"""Deterministic Context Provider assembly."""

from __future__ import annotations

from collections.abc import Iterable

from ..capabilities.registry import CapabilityRegistry
from ..memory.models import MemoryReadResult
from ..runtime.messages import Message
from ..runtime.state import RunState
from ..tasks.models import TaskState
from .models import ContextBlock, ContextSnapshot
from .provider import ContextProvider, ProviderContext
from .providers.capabilities import CapabilityCatalogProvider
from .providers.memory import MemoryContextProvider
from .providers.planning import PlanningProvider
from .providers.task import TaskContextProvider
from .providers.understanding import UnderstandingProvider
from .providers.transcript import TranscriptProvider


class ContextAssembler:
    def __init__(
        self,
        *,
        registry: CapabilityRegistry,
        providers: Iterable[ContextProvider] | None = None,
        token_budget: int | None = None,
    ) -> None:
        self.registry = registry
        self.token_budget = token_budget
        self.providers = tuple(
            sorted(
                (
                    providers
                    if providers is not None
                    else (
                        UnderstandingProvider(),
                        TaskContextProvider(),
                        PlanningProvider(),
                        TranscriptProvider(),
                        MemoryContextProvider(),
                        CapabilityCatalogProvider(),
                    )
                ),
                key=lambda provider: (-provider.priority, provider.name),
            )
        )

    def build(
        self,
        state: RunState,
        *,
        memory_result: MemoryReadResult | None = None,
        task_state: TaskState | None = None,
        transcript_messages: tuple[Message, ...] | None = None,
        apply_budget: bool = True,
        preserve_transcript: bool = False,
    ) -> ContextSnapshot:
        provider_context = ProviderContext(
            state=state,
            registry=self.registry,
            memory_result=memory_result,
            task_state=task_state,
            transcript_messages=transcript_messages,
        )
        selected: list[ContextBlock] = []
        omitted: list[str] = []
        used_tokens = 0

        for provider in self.providers:
            if not provider.supports(provider_context):
                continue
            block = provider.collect(provider_context)
            block_budget = provider.token_budget
            if block_budget is not None and block.estimated_tokens > block_budget:
                omitted.append(provider.name)
                continue
            if (
                apply_budget
                and not (preserve_transcript and provider.name == "transcript")
                and self.token_budget is not None
                and used_tokens + block.estimated_tokens > self.token_budget
            ):
                omitted.append(provider.name)
                continue
            selected.append(block)
            used_tokens += block.estimated_tokens

        messages = self._messages_from(selected)
        tool_schemas = self._tool_schemas_from(selected)
        required_capabilities = self._required_capabilities_from(selected)
        return ContextSnapshot(
            messages=messages,
            tool_schemas=tool_schemas,
            blocks=tuple(selected),
            provider_names=tuple(block.source for block in selected),
            omitted_providers=tuple(omitted),
            token_budget=self.token_budget,
            estimated_tokens=used_tokens,
            required_capabilities=required_capabilities,
        )

    @staticmethod
    def _messages_from(blocks: list[ContextBlock]):
        messages = []
        for block in blocks:
            block_messages = block.content.get("messages")
            if block_messages is not None:
                messages.extend(block_messages)
        if messages:
            system_messages = [message for message in messages if message.role == "system"]
            other_messages = [message for message in messages if message.role != "system"]
            return tuple(system_messages + other_messages)
        # No fallback to RunState here: if a transcript Provider was omitted
        # by budget or policy, the resulting Snapshot must reflect that fact.
        return ()

    @staticmethod
    def _tool_schemas_from(blocks: list[ContextBlock]):
        for block in blocks:
            schemas = block.content.get("tool_schemas")
            if schemas is not None:
                return tuple(schemas)
        return ()

    @staticmethod
    def _required_capabilities_from(blocks: list[ContextBlock]) -> tuple[str, ...]:
        for block in blocks:
            values = block.content.get("required_capabilities")
            if isinstance(values, (list, tuple)):
                return tuple(str(value) for value in values if str(value).strip())
        return ()

