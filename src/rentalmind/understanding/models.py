"""Versioned, provider-neutral request understanding models."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping


class IntentRelationType(StrEnum):
    INDEPENDENT = "independent"
    DEPENDS_ON = "depends_on"
    CONFLICTS_WITH = "conflicts_with"


@dataclass(frozen=True, slots=True)
class Intent:
    """One user goal; it is not a tool choice or an execution step."""

    intent_id: str
    type: str
    entities: dict[str, Any]
    required_inputs: tuple[str, ...] = ()
    confidence: float = 0.0

    def __post_init__(self) -> None:
        if not self.intent_id.strip():
            raise ValueError("intent_id must not be empty")
        if not self.type.strip():
            raise ValueError("intent type must not be empty")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("intent confidence must be between 0 and 1")
        object.__setattr__(self, "entities", MappingProxyType(dict(self.entities)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent_id": self.intent_id,
            "type": self.type,
            "entities": dict(self.entities),
            "required_inputs": list(self.required_inputs),
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "Intent":
        entities = value.get("entities", {})
        required_inputs = value.get("required_inputs", ())
        if not isinstance(entities, Mapping):
            raise ValueError("intent entities must be an object")
        if isinstance(required_inputs, (str, bytes)) or not isinstance(
            required_inputs, (list, tuple)
        ):
            raise ValueError("intent required_inputs must be an array")
        return cls(
            intent_id=str(value.get("intent_id", "")),
            type=str(value.get("type", "")),
            entities=dict(entities),
            required_inputs=tuple(str(item) for item in required_inputs),
            confidence=float(value.get("confidence", 0.0)),
        )


@dataclass(frozen=True, slots=True)
class IntentRelation:
    from_intent_id: str
    to_intent_id: str
    relation: IntentRelationType

    def to_dict(self) -> dict[str, str]:
        return {
            "from_intent_id": self.from_intent_id,
            "to_intent_id": self.to_intent_id,
            "relation": self.relation.value,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "IntentRelation":
        try:
            relation = IntentRelationType(str(value["relation"]))
        except (KeyError, ValueError) as exc:
            raise ValueError("invalid intent relation") from exc
        return cls(
            from_intent_id=str(value.get("from_intent_id", "")),
            to_intent_id=str(value.get("to_intent_id", "")),
            relation=relation,
        )


@dataclass(frozen=True, slots=True)
class IntentSet:
    """Structured hypotheses about user goals, owned by Runtime once accepted."""

    schema_version: int
    intents: tuple[Intent, ...]
    relations: tuple[IntentRelation, ...] = ()
    ambiguities: tuple[str, ...] = ()
    missing_information: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version <= 0:
            raise ValueError("schema_version must be positive")
        if not self.intents:
            raise ValueError("IntentSet must contain at least one intent")
        ids = [intent.intent_id for intent in self.intents]
        if len(ids) != len(set(ids)):
            raise ValueError("intent IDs must be unique")
        known = set(ids)
        for relation in self.relations:
            if not relation.from_intent_id or not relation.to_intent_id:
                raise ValueError("intent relation IDs must not be empty")
            if relation.from_intent_id not in known or relation.to_intent_id not in known:
                raise ValueError("intent relation references an unknown intent")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "intents": [intent.to_dict() for intent in self.intents],
            "relations": [relation.to_dict() for relation in self.relations],
            "ambiguities": list(self.ambiguities),
            "missing_information": list(self.missing_information),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "IntentSet":
        intents = value.get("intents", ())
        relations = value.get("relations", ())
        ambiguities = value.get("ambiguities", ())
        missing_information = value.get("missing_information", ())
        if not isinstance(intents, (list, tuple)):
            raise ValueError("intents must be an array")
        if not isinstance(relations, (list, tuple)):
            raise ValueError("relations must be an array")
        return cls(
            schema_version=int(value.get("schema_version", 0)),
            intents=tuple(Intent.from_dict(item) for item in intents),
            relations=tuple(IntentRelation.from_dict(item) for item in relations),
            ambiguities=_string_tuple(ambiguities, "ambiguities"),
            missing_information=_string_tuple(
                missing_information, "missing_information"
            ),
        )


def _string_tuple(value: object, field_name: str) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise ValueError(f"{field_name} must be an array")
    return tuple(str(item) for item in value)
