"""HTTP API adapter for the single RentalMind Runtime.

The package exports the FastAPI objects lazily.  Lightweight tools such as
the container build verifier can import ``rentalmind.api.version`` without
requiring FastAPI in the host's core-test environment.
"""

__all__ = ["app", "create_app"]


def __getattr__(name: str):
    if name in __all__:
        from .main import app, create_app

        return {"app": app, "create_app": create_app}[name]
    raise AttributeError(name)
