"""Conservative, provider-neutral durable memory candidate extraction."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence

from .models import (
    MemoryCandidate,
    MemoryCandidateKind,
    MemoryWriteRequest,
    WorkingTurn,
)


def _text(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class RuleBasedMemoryCandidateExtractor:
    """Extract only explicit, low-risk preference and decision candidates.

    This is a bounded fallback for the first write stage.  It never treats a
    generic request constraint as a cross-session preference unless the user
    uses a durable marker such as ``以后`` or ``长期``.
    """

    _avoid_pattern = re.compile(
        r"(?:以后|长期|一直|始终)(?:都)?(?:不考虑|不要|不选|避开)\s*(?P<value>[^。；;,.，\n]+)"
    )
    _prefer_pattern = re.compile(
        r"(?:以后|长期|一直)?(?:都)?(?:喜欢|偏好|更倾向于)\s*(?P<value>[^。；;,.，\n]+)"
    )
    _remove_pattern = re.compile(
        r"(?:以后)?不再(?P<verb>喜欢|偏好|考虑|选择)\s*"
        r"(?P<value>[^。；;,.，\n]+)"
    )
    _decision_pattern = re.compile(
        r"(?P<verb>接受|选择|拒绝|排除|选了|不要)\s*"
        r"(?P<value>[^。；;,.，\n]+?)"
        r"(?:\s*[,，]\s*(?:因为|由于|原因是)\s*"
        r"(?P<reason>[^。；;,.，\n]+))?"
        r"(?=$|[。；;,.，\n])"
    )
    _sensitive_pattern = re.compile(
        r"(?:\b1\d{10}\b|\b\d{17}[\dXx]\b|\b\d{16,19}\b|"
        r"[\w.+-]+@[\w-]+\.[\w.-]+|"
        r"(?:身份证|银行卡|卡号|密码|口令|api[_ -]?key|token)\s*[：:]\s*\S+|"
        r"(?:家庭住址|详细地址|住址)\s*[：:]\s*[^。；;\n]+)"
    )

    async def extract(self, request: MemoryWriteRequest) -> Sequence[MemoryCandidate]:
        candidates: list[MemoryCandidate] = []
        for turn in request.turns:
            if turn.role != "user":
                continue
            text = _text(turn.content)
            if self._sensitive_pattern.search(text):
                # Durable memory must not become an accidental PII store.
                continue
            for match in self._avoid_pattern.finditer(text):
                value = match.group("value").strip()
                candidates.append(
                    self._profile_candidate(
                        request,
                        turn,
                        preference=f"avoid:{value}",
                    )
                )
            for match in self._prefer_pattern.finditer(text):
                value = match.group("value").strip()
                candidates.append(
                    self._profile_candidate(
                        request,
                        turn,
                        preference=f"prefer:{value}",
                    )
                )
            for match in self._remove_pattern.finditer(text):
                value = match.group("value").strip()
                verb = match.group("verb")
                target = (
                    f"prefer:{value}"
                    if verb in {"喜欢", "偏好"}
                    else f"avoid:{value}"
                )
                candidates.append(
                    MemoryCandidate(
                        kind=MemoryCandidateKind.PROFILE,
                        payload={"remove_preference": target},
                        confidence=0.95,
                        source_event_ids=((turn.source_event_id,) if turn.source_event_id else ()),
                        candidate_id=self._candidate_id(
                            request,
                            MemoryCandidateKind.PROFILE,
                            {"remove_preference": target},
                            turn,
                        ),
                    )
                )
            for match in self._decision_pattern.finditer(text):
                value = match.group("value").strip()
                candidates.append(
                    self._episodic_candidate(
                        request,
                        turn,
                        action=match.group("verb"),
                        value=value,
                        reason=(match.group("reason") or "").strip() or None,
                    )
                )
        return tuple(candidates)

    @staticmethod
    def _candidate_id(
        request: MemoryWriteRequest,
        kind: MemoryCandidateKind,
        payload: dict[str, object],
        turn: WorkingTurn,
    ) -> str:
        raw = json.dumps(
            {
                "user_id": request.user_id,
                "session_id": request.session_id,
                "kind": kind.value,
                "payload": payload,
                "source_event_id": turn.source_event_id,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def _profile_candidate(
        self,
        request: MemoryWriteRequest,
        turn: WorkingTurn,
        *,
        preference: str,
    ) -> MemoryCandidate:
        payload: dict[str, object] = {"preference": preference}
        return MemoryCandidate(
            kind=MemoryCandidateKind.PROFILE,
            payload=payload,
            confidence=0.9,
            source_event_ids=((turn.source_event_id,) if turn.source_event_id else ()),
            candidate_id=self._candidate_id(request, MemoryCandidateKind.PROFILE, payload, turn),
        )

    def _episodic_candidate(
        self,
        request: MemoryWriteRequest,
        turn: WorkingTurn,
        *,
        action: str,
        value: str,
        reason: str | None = None,
    ) -> MemoryCandidate:
        payload: dict[str, object] = {
            "event_type": "conversation_decision",
            "action": action,
            "value": value,
        }
        if reason:
            payload["reason"] = reason
        return MemoryCandidate(
            kind=MemoryCandidateKind.EPISODIC,
            payload=payload,
            confidence=0.85,
            source_event_ids=((turn.source_event_id,) if turn.source_event_id else ()),
            candidate_id=self._candidate_id(request, MemoryCandidateKind.EPISODIC, payload, turn),
        )

