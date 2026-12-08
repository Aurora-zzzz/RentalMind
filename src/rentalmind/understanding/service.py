"""Bounded request-understanding implementations."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ..context.models import ContextSnapshot
from ..llm.protocol import LLMClient
from ..runtime.actions import ActionType
from ..runtime.messages import Message
from .models import Intent, IntentRelation, IntentRelationType, IntentSet


class RequestUnderstandingError(RuntimeError):
    """The bounded understanding call returned no valid IntentSet."""


class RequestUnderstanding(Protocol):
    async def understand(self, *, user_message: str, session_id: str) -> IntentSet:
        """Return a validated hypothesis without touching Runtime state."""


@dataclass
class ScriptedRequestUnderstanding:
    """Deterministic test double that records bounded understanding calls."""

    result: IntentSet | None = None
    responder: Callable[[str, str], IntentSet] | None = None
    calls: list[tuple[str, str]] | None = None

    def __post_init__(self) -> None:
        if self.result is None and self.responder is None:
            raise ValueError("provide result or responder")
        if self.result is not None and self.responder is not None:
            raise ValueError("result and responder are mutually exclusive")
        if self.calls is None:
            self.calls = []

    async def understand(self, *, user_message: str, session_id: str) -> IntentSet:
        assert self.calls is not None
        self.calls.append((user_message, session_id))
        result = (
            self.responder(user_message, session_id)
            if self.responder is not None
            else self.result
        )
        if not isinstance(result, IntentSet):
            raise RequestUnderstandingError("scripted result is not an IntentSet")
        return result


class RuleBasedRequestUnderstanding:
    """Offline fallback which exposes clauses as low-confidence hypotheses.

    This is not a domain classifier. It gives the Runtime a valid IntentSet
    without inventing tools or pretending to know business semantics.
    """

    _splitter = re.compile(
        r"(?:，|,|；|;|\n|并且|同时|另外|还要|以及|然后|之后|再)",
        re.IGNORECASE,
    )

    async def understand(self, *, user_message: str, session_id: str) -> IntentSet:
        del session_id
        clauses = [part.strip(" ：:。.!！?") for part in self._splitter.split(user_message)]
        clauses = [part for part in clauses if part]
        if not clauses:
            clauses = [user_message.strip() or "unspecified request"]
        intents = tuple(
            Intent(
                intent_id=f"intent-{index}",
                type="user_goal",
                entities={"text": clause},
                confidence=0.45,
            )
            for index, clause in enumerate(clauses, start=1)
        )
        relation_type = (
            IntentRelationType.DEPENDS_ON
            if re.search(r"(?:先|首先|然后|之后|再|then|after that)", user_message, re.I)
            else IntentRelationType.INDEPENDENT
        )
        relations = tuple(
            IntentRelation(
                from_intent_id=intents[index - 1].intent_id,
                to_intent_id=intents[index].intent_id,
                relation=relation_type,
            )
            for index in range(1, len(intents))
        )
        return IntentSet(
            schema_version=1,
            intents=intents,
            relations=relations,
        )


class LLMRequestUnderstanding:
    """One-shot structured understanding through the existing LLM adapter.

    It is deliberately not a Runtime or an execution loop. Tool schemas are
    empty, tool calls are rejected, and exactly one model response is accepted.
    """

    def __init__(self, llm: LLMClient, *, max_tokens: int = 800) -> None:
        self.llm = llm
        self.max_tokens = max_tokens

    async def understand(self, *, user_message: str, session_id: str) -> IntentSet:
        del session_id
        instruction = Message.system(
            "Return only a JSON object matching this schema: "
            '{"schema_version":1,"intents":[{"intent_id":"...",'
            '"type":"...","entities":{},"required_inputs":[],'
            '"confidence":0.0}],"relations":[],"ambiguities":[],'
            '"missing_information":[]}. '
            "Identify user goals, not tools. Use confidence from 0 to 1."
        )
        request_message = Message.user(user_message)
        context = ContextSnapshot(
            messages=(instruction, request_message),
            tool_schemas=(),
            blocks=(),
            provider_names=("request_understanding",),
            estimated_tokens=max(1, len(user_message) // 4),
        )
        response = await self.llm.respond(
            messages=context.messages,
            context=context,
            options={"max_tokens": self.max_tokens},
        )
        if response.action.type != ActionType.FINAL_ANSWER or not response.action.content:
            raise RequestUnderstandingError(
                "understanding model must return one JSON final_answer"
            )
        try:
            payload = _parse_json_object(response.action.content)
            return IntentSet.from_dict(payload)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RequestUnderstandingError(
                f"invalid IntentSet from understanding model: {exc}"
            ) from exc


def _parse_json_object(content: str) -> dict[str, object]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("response must be a JSON object")
    return value
