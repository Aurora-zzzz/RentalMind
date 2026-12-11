"""Offline HTTP API smoke test using the real FastAPI adapter and Fake LLM."""

from __future__ import annotations

from fastapi.testclient import TestClient

from rentalmind.api.main import create_app
from rentalmind.app.bootstrap import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.llm.protocol import ModelResponse
from rentalmind.runtime.messages import Message


def fake_assembly(values, settings):
    del values, settings
    return build_application(
        llm=ScriptedFakeLLM(responses=[Message.assistant("HTTP smoke answer")]),
        memory_mode="none",
    )


class FailingLLM:
    async def respond(self, *, messages, context, options=None, purpose=None) -> ModelResponse:
        del messages, context, options
        raise RuntimeError("provider unavailable")


def failed_assembly(values, settings):
    del values, settings
    return build_application(llm=FailingLLM(), memory_mode="none")


def main() -> None:
    app = create_app(
        environment={"RENTALMIND_MEMORY_MODE": "none"},
        assembly_factory=fake_assembly,
    )
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        ready = client.get("/health/ready")
        assert ready.status_code == 200, ready.text
        response = client.post(
            "/v1/chat",
            json={
                "message": "离线 HTTP 验收",
                "user_id": "smoke-user",
                "session_id": "smoke-session",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "completed", body
        assert body["answer"] == "HTTP smoke answer", body
        assert body["session_id"] == "smoke-session", body

    failed_app = create_app(
        environment={"RENTALMIND_MEMORY_MODE": "none"},
        assembly_factory=failed_assembly,
    )
    with TestClient(failed_app) as client:
        response = client.post("/v1/chat", json={"message": "failure mapping"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "failed", body
        assert "provider unavailable" in body["error"], body
    print("http_api=ok")


if __name__ == "__main__":
    main()
