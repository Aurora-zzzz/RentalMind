from __future__ import annotations

import asyncio
from threading import Event, Lock, Thread

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from rentalmind.app.bootstrap import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message
from rentalmind.llm.protocol import ModelResponse
from rentalmind.api.main import _idempotency_key, create_app


def _fake_assembly(values, settings):
    del values, settings
    return build_application(
        llm=ScriptedFakeLLM(responses=[Message.assistant("测试回答")]),
        memory_mode="none",
    )


class _FailingLLM:
    async def respond(self, *, messages, context, options=None, purpose=None):
        del messages, context, options
        raise RuntimeError("provider unavailable")


class _BlockingLLM:
    """Hold the first request open so a second request overlaps its claim."""

    def __init__(self) -> None:
        self.entered = Event()
        self.release = Event()
        self._lock = Lock()
        self.calls = 0

    async def respond(self, *, messages, context, options=None, purpose=None):
        del messages, context, options
        with self._lock:
            self.calls += 1
            self.entered.set()
        released = await asyncio.to_thread(self.release.wait, 5)
        if not released:
            raise RuntimeError("test LLM was not released")
        return ModelResponse(message=Message.assistant("并发回答"))


def _failed_assembly(values, settings):
    del values, settings
    return build_application(llm=_FailingLLM(), memory_mode="none")


def test_health_and_chat_use_the_single_runtime_adapter() -> None:
    app = create_app(
        environment={"RENTALMIND_MEMORY_MODE": "none"},
        assembly_factory=_fake_assembly,
    )
    with TestClient(app) as client:
        assert client.get("/health/live").json() == {"status": "ok"}
        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["runtime"] == "ok"

        response = client.post(
            "/v1/chat",
            json={
                "message": "给我一个测试回答",
                "user_id": "api-user",
                "session_id": "api-session",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "completed"
        assert body["answer"] == "测试回答"
        assert body["session_id"] == "api-session"


def test_chat_rejects_empty_messages() -> None:
    app = create_app(
        environment={"RENTALMIND_MEMORY_MODE": "none"},
        assembly_factory=_fake_assembly,
    )
    with TestClient(app) as client:
        response = client.post("/v1/chat", json={"message": ""})
        assert response.status_code == 422


def test_runtime_failure_is_returned_as_application_result() -> None:
    app = create_app(
        environment={"RENTALMIND_MEMORY_MODE": "none"},
        assembly_factory=_failed_assembly,
    )
    with TestClient(app) as client:
        response = client.post("/v1/chat", json={"message": "provider failure"})

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "failed"
        assert "provider unavailable" in body["error"]


def test_request_id_identity_encoding_is_collision_safe() -> None:
    assert _idempotency_key(
        user_id="u\x00",
        session_id="s",
        request_id="r",
    ) != _idempotency_key(
        user_id="u",
        session_id="\x00s",
        request_id="r",
    )


def test_request_id_allows_only_one_first_concurrent_execution() -> None:
    llm = _BlockingLLM()

    def assembly_factory(values, settings):
        del values, settings
        return build_application(llm=llm, memory_mode="none")

    app = create_app(
        environment={"RENTALMIND_MEMORY_MODE": "none"},
        assembly_factory=assembly_factory,
    )
    payload = {
        "message": "并发请求",
        "user_id": "api-user",
        "session_id": "api-session",
        "request_id": "same-request",
    }
    first_response: dict[str, object] = {}

    with TestClient(app) as client:
        first_thread = Thread(
            target=lambda: first_response.setdefault("response", client.post("/v1/chat", json=payload)),
            daemon=True,
        )
        first_thread.start()
        assert llm.entered.wait(2), "the first request did not reach the LLM"

        second = client.post("/v1/chat", json=payload)
        assert second.status_code == 409
        assert second.json()["detail"]["code"] == "request_in_progress"

        llm.release.set()
        first_thread.join(timeout=5)
        assert not first_thread.is_alive()
        first = first_response["response"]
        assert first.status_code == 200
        assert first.json()["answer"] == "并发回答"
        assert llm.calls == 1

        retry = client.post("/v1/chat", json=payload)
        assert retry.status_code == 200
        assert retry.json() == first.json()
        assert llm.calls == 1


def test_run_and_trace_reads_require_matching_resource_identity() -> None:
    app = create_app(
        environment={"RENTALMIND_MEMORY_MODE": "none"},
        assembly_factory=_fake_assembly,
    )
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat",
            json={
                "message": "给我一个测试回答",
                "user_id": "owner-a",
                "session_id": "session-a",
            },
        )
        assert response.status_code == 200
        run_id = response.json()["run_id"]

        missing = client.get(f"/v1/runs/{run_id}")
        assert missing.status_code == 400

        wrong = client.get(
            f"/v1/runs/{run_id}",
            params={"user_id": "owner-b", "session_id": "session-a"},
        )
        assert wrong.status_code == 403

        status = client.get(
            f"/v1/runs/{run_id}",
            params={"user_id": "owner-a", "session_id": "session-a"},
        )
        assert status.status_code == 200
        trace = client.get(
            f"/v1/runs/{run_id}/trace",
            params={"user_id": "owner-a", "session_id": "session-a"},
        )
        assert trace.status_code == 200

def test_chat_accepts_image_blocks_and_keeps_them_out_of_events():
    llm = ScriptedFakeLLM(responses=[Message.assistant("received")])
    assembly = build_application(llm=llm, memory_mode="none")
    app = create_app(assembly_factory=lambda *_: assembly)
    data = "c2FmZS10ZXN0LWltYWdl"
    blocks = [{"type": "image", "source": {
        "type": "base64", "media_type": "image/png", "data": data,
    }}]
    with TestClient(app) as client:
        response = client.post("/v1/chat", json={"message": blocks})
    assert response.status_code == 200
    assert response.json()["answer"] == "received"
    assert llm.calls[0].messages[-1].content == blocks
    assert data not in repr(assembly.runtime.event_log.for_run(response.json()["run_id"]))


def test_request_id_reuses_generated_session_and_rejects_changed_payload():
    app = create_app(environment={"RENTALMIND_MEMORY_MODE": "none"}, assembly_factory=_fake_assembly)
    with TestClient(app) as client:
        payload = {"message": "first", "request_id": "same"}
        first = client.post("/v1/chat", json=payload)
        retry = client.post("/v1/chat", json=payload)
        assert first.status_code == retry.status_code == 200
        assert first.json() == retry.json() and first.json()["session_id"]
        mismatch = client.post("/v1/chat", json={**payload, "message": "different"})
        assert mismatch.status_code == 409
        assert mismatch.json()["detail"]["code"] == "idempotency_payload_mismatch"


def test_failed_resume_releases_claim_for_corrected_retry():
    app = create_app(environment={"RENTALMIND_MEMORY_MODE": "none"}, assembly_factory=_fake_assembly)
    with TestClient(app) as client:
        payload = {"message": "first", "request_id": "same", "session_id": "session"}
        missing = client.post("/v1/chat", json={**payload, "run_id": "missing"})
        assert missing.status_code == 404
        retry = client.post("/v1/chat", json=payload)
        assert retry.status_code == 200 and retry.json()["status"] == "completed"


def test_waiting_user_is_cached_by_request_id():
    from rentalmind.runtime.messages import ToolCall

    llm = ScriptedFakeLLM([Message.assistant("", tool_calls=(ToolCall("ask", "ask_user",
        {"question": "Which district?"}),))])
    app = create_app(environment={"RENTALMIND_MEMORY_MODE": "none"},
        assembly_factory=lambda *_: build_application(llm=llm, memory_mode="none"))
    with TestClient(app) as client:
        payload = {"message": "find a home", "request_id": "same", "session_id": "session"}
        first = client.post("/v1/chat", json=payload)
        retry = client.post("/v1/chat", json=payload)
        assert first.status_code == retry.status_code == 200
        assert first.json() == retry.json() and first.json()["status"] == "waiting_user"
        assert len(llm.calls) == 1
