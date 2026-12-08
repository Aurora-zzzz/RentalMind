"""Deterministic policy for selecting memory layers and history scope."""

from __future__ import annotations

import re

from .config import MemoryConfig
from .models import EpisodicScope, MemoryQuery, MemoryQueryPlan


class DefaultMemoryQueryPolicy:
    """Choose a bounded read plan without an extra LLM call.

    The policy is intentionally conservative: ordinary requests never widen
    to user-wide historical recall just because a query contains a vague word
    such as "before".
    """

    _cross_session_markers = (
        "上次",
        "以前的聊天",
        "历史会话",
        "其他会话",
        "跨会话",
        "新会话",
        "过去聊过",
        "之前的会话",
        "last time",
        "previous conversation",
        "history",
    )
    _session_markers = (
        "刚才",
        "前面",
        "本会话",
        "这个会话",
        "当前会话",
        "之前提到",
        "之前说过",
        "之前的要求",
        "earlier",
        "above",
    )
    _decision_markers = (
        "为什么排除",
        "为什么不要",
        "为什么没选",
        "为何排除",
        "为何不要",
        "决策原因",
        "排除原因",
        "没选原因",
        "why did i reject",
        "why did i choose",
    )

    def __init__(self, config: MemoryConfig | None = None) -> None:
        self.config = config or MemoryConfig()

    def plan(self, query: MemoryQuery) -> MemoryQueryPlan:
        text = query.query_text.strip().lower()
        scope = query.requested_scope or self._infer_scope(query, text)
        filters = dict(query.filters)
        reason = "ordinary_request"
        if scope is EpisodicScope.USER:
            reason = "explicit_cross_session_history"
        elif scope is EpisodicScope.SESSION:
            reason = "explicit_current_session_history"
        elif query.decision_question:
            reason = "current_decision_is_authoritative"

        return MemoryQueryPlan(
            user_id=query.user_id,
            session_id=query.session_id,
            include_working=True,
            include_summary=True,
            # The compatibility identity must not become a shared durable
            # profile across callers that forgot to provide a real user ID.
            include_profile=query.user_id != "anonymous",
            episodic_scope=scope,
            filters=filters,
            max_working_items=self.config.working_max_items,
            max_episodic_items=self.config.episodic_top_k,
            reason=reason,
        )

    def _infer_scope(self, query: MemoryQuery, text: str) -> EpisodicScope:
        decision_signal = query.decision_question or any(
            marker in text for marker in self._decision_markers
        )
        if decision_signal and any(marker in text for marker in self._cross_session_markers):
            return EpisodicScope.USER
        if decision_signal:
            return EpisodicScope.NONE
        if any(marker in text for marker in self._cross_session_markers):
            return EpisodicScope.USER
        if any(marker in text for marker in self._session_markers) or "之前" in text:
            return EpisodicScope.SESSION
        return EpisodicScope.NONE
