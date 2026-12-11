"""Runtime-level errors."""


class RuntimeErrorBase(Exception):
    """Base class for expected runtime failures."""


class RunResumeError(RuntimeErrorBase):
    """A requested Run cannot be resumed under the current ownership/state."""


class RunResumeConflict(RunResumeError):
    """Another request is already progressing the requested Run."""


class RunNotFoundError(RunResumeError):
    """The requested Run has no recoverable Event Log."""
