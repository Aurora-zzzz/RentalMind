"""Expose executable tool schemas and application-provided instructions."""

from ...runtime.messages import Message
from ..models import ContextBlock, ContextSensitivity
from ..provider import ProviderContext


class CapabilityCatalogProvider:
    name = "capability_catalog"
    priority = 130
    token_budget = None
    sensitivity = ContextSensitivity.PUBLIC

    def __init__(self, system_prompt: str | None = None) -> None:
        self.system_prompt = system_prompt

    def supports(self, context: ProviderContext) -> bool:
        return bool(self.system_prompt or context.registry.model_schemas())

    def collect(self, context: ProviderContext) -> ContextBlock:
        schemas = context.registry.model_schemas()
        messages = (Message.system(self.system_prompt),) if self.system_prompt else ()
        return ContextBlock(
            source=self.name,
            content={"tool_schemas": schemas, "messages": messages},
            priority=self.priority,
            estimated_tokens=len(repr(schemas) + (self.system_prompt or "")) // 4,
        )
