"""Context contracts with lazy exports to keep Runtime imports acyclic."""

__all__ = [
    "ContextAssembler",
    "ContextBlock",
    "ContextProvider",
    "ContextSensitivity",
    "ContextSnapshot",
    "ProviderContext",
]


def __getattr__(name: str):
    if name == "ContextAssembler":
        from .assembler import ContextAssembler

        return ContextAssembler
    if name in {"ContextBlock", "ContextSensitivity", "ContextSnapshot"}:
        from .models import ContextBlock, ContextSensitivity, ContextSnapshot

        return {
            "ContextBlock": ContextBlock,
            "ContextSensitivity": ContextSensitivity,
            "ContextSnapshot": ContextSnapshot,
        }[name]
    if name in {"ContextProvider", "ProviderContext"}:
        from .provider import ContextProvider, ProviderContext

        return {"ContextProvider": ContextProvider, "ProviderContext": ProviderContext}[name]
    raise AttributeError(name)
