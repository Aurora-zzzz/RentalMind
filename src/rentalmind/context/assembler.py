"""Deterministic Context Provider assembly."""

from __future__ import annotations

from collections.abc import Iterable

from ..capabilities.registry import CapabilityRegistry
from ..memory.models import MemoryReadResult
from ..runtime.messages import Message
from ..runtime.state import RunState
from .models import ContextBlock, ContextSnapshot
from .provider import ContextProvider, ProviderContext
from .providers.capabilities import CapabilityCatalogProvider
from .providers.memory import MemoryContextProvider
from .providers.plan import PlanProvider
from .providers.transcript import TranscriptProvider


class ContextAssembler:
    def __init__(
        self,
        *,
        registry: CapabilityRegistry,
        providers: Iterable[ContextProvider] | None = None,
        token_budget: int | None = None,
        system_prompt: str | None = None,
    ) -> None:
        self.registry = registry
        self.token_budget = token_budget
        self.providers = tuple(
            sorted(
                (
                    providers
                    if providers is not None
                    else (
                        PlanProvider(),
                        TranscriptProvider(),
                        MemoryContextProvider(),
                        CapabilityCatalogProvider(system_prompt),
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
        transcript_messages: tuple[Message, ...] | None = None,
        apply_budget: bool = True,
        preserve_transcript: bool = False,
    ) -> ContextSnapshot:
        provider_context = ProviderContext(
            state=state,
            registry=self.registry,
            memory_result=memory_result,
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
                and provider.name != "capability_catalog"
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
        return ContextSnapshot(
            messages=messages,
            tool_schemas=tool_schemas,
            blocks=tuple(selected),
            provider_names=tuple(block.source for block in selected),
            omitted_providers=tuple(omitted),
            token_budget=self.token_budget,
            estimated_tokens=used_tokens,
        )

    @staticmethod
    def _messages_from(blocks: list[ContextBlock]):
        messages, reference = [], []
        for block in blocks:
            target = reference if block.content.get("reference_only") else messages
            target.extend(block.content.get("messages", ()))
        system = [message for message in messages if message.role == "system"]
        transcript = [message for message in messages if message.role != "system"]
        return tuple(system + reference + transcript)

    @staticmethod
    def _tool_schemas_from(blocks: list[ContextBlock]):
        for block in blocks:
            schemas = block.content.get("tool_schemas")
            if schemas is not None:
                return tuple(schemas)
        return ()

