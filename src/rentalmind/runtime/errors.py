"""Runtime-level errors."""


class RuntimeErrorBase(Exception):
    """Base class for expected runtime failures."""


class ModelProtocolError(RuntimeErrorBase):
    """The LLM response cannot be represented as a canonical action."""


class RuntimeBudgetExceeded(RuntimeErrorBase):
    """The runtime cannot perform another model or tool operation."""


class RunResumeError(RuntimeErrorBase):
    """A requested Run cannot be resumed under the current ownership/state."""


class RunResumeConflict(RunResumeError):
    """Another request is already progressing the requested Run."""


class RunNotFoundError(RunResumeError):
    """The requested Run has no recoverable Event Log."""

