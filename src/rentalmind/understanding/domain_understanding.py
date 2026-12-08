"""Deterministic rental-domain request understanding.

This is deliberately a bounded classifier, not an Agent. Runtime calls it at
most once after the complexity gate; it only returns a validated IntentSet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .domain_intents import RentalIntentType
from .models import Intent, IntentRelation, IntentRelationType, IntentSet


@dataclass(frozen=True, slots=True)
class RentalDomainRequestUnderstanding:
    """Map clauses and explicit rental constraints to typed intent hypotheses."""

    schema_version: int = 2

    async def understand(self, *, user_message: str, session_id: str) -> IntentSet:
        del session_id
        clauses = _split_clauses(user_message)
        intents: list[Intent] = []
        for index, clause in enumerate(clauses, start=1):
            intent_type = _classify_clause(clause)
            entities = {"text": clause}
            if intent_type == RentalIntentType.SEARCH_LISTINGS:
                entities.update(_extract_search_entities(clause))
            intents.append(
                Intent(
                    intent_id=f"intent-{index}",
                    type=intent_type.value,
                    entities=entities,
                    required_inputs=_required_inputs(intent_type, entities),
                    confidence=_confidence(intent_type, clause),
                )
            )

        relations = _relations(intents, user_message)
        return IntentSet(
            schema_version=self.schema_version,
            intents=tuple(intents),
            relations=relations,
            ambiguities=_ambiguities(user_message),
            missing_information=tuple(
                sorted(
                    {
                        item
                        for intent in intents
                        for item in intent.required_inputs
                    }
                )
            ),
        )


def _split_clauses(text: str) -> list[str]:
    clauses = [
        part.strip(" ：:。.!！?？")
        for part in re.split(
            r"(?:，|,|；|;|\d+[.)、]|\n|并且|同时|另外|还要|以及|此外|顺便|然后|之后|再)",
            text,
            flags=re.IGNORECASE,
        )
    ]
    return [part for part in clauses if part] or [text.strip() or "unspecified request"]


def _classify_clause(clause: str) -> RentalIntentType:
    if re.search(r"合同|租约|条款|审查|审核|contract|lease", clause, re.I):
        return RentalIntentType.CONTRACT_REVIEW
    if re.search(r"公开投诉|公开信息|公开证据|核验房源|核查房源|验证房源|证据核验|verify listing|public evidence", clause, re.I):
        return RentalIntentType.LISTING_VERIFICATION
    if re.search(r"纠纷|争议|押金要不回来|退押金失败|升级人工|dispute|handoff", clause, re.I):
        return RentalIntentType.DISPUTE_SUMMARY
    if re.search(r"一般规则|租房规则|租赁规则|知识库|解释一下|通常怎么|knowledge|policy", clause, re.I):
        return RentalIntentType.KNOWLEDGE_QUERY
    if re.search(r"风险|可疑|骗局|诈骗|安全|risk|scam", clause, re.I):
        return RentalIntentType.LISTING_RISK
    if re.search(r"看房.*(?:清单|检查|注意)|看房清单|检查清单|viewing checklist", clause, re.I):
        return RentalIntentType.VIEWING_CHECKLIST
    if re.search(r"比较|对比|哪个更|性价比|compare|versus", clause, re.I):
        return RentalIntentType.COMPARE_LISTINGS
    if re.search(r"推荐|建议|适合我|recommend|suggest", clause, re.I):
        return RentalIntentType.RECOMMEND_LISTINGS
    if re.search(r"看房|带看|预约|联系房东|viewing|visit", clause, re.I):
        return RentalIntentType.VIEWING_REQUEST
    if re.search(r"找|查|搜索|筛选|房源|租房|listing|rental|search", clause, re.I):
        return RentalIntentType.SEARCH_LISTINGS
    return RentalIntentType.USER_GOAL


def _extract_search_entities(clause: str) -> dict[str, object]:
    entities: dict[str, object] = {}
    city_match = re.search(
        r"(?:在|去|位于)\s*([\u4e00-\u9fff]{2,8})(?:市|区)?", clause
    )
    if city_match is None:
        city_match = re.search(
            r"(北京|上海|广州|深圳|杭州|成都|南京|苏州|武汉|西安|重庆|天津)",
            clause,
        )
    if city_match:
        entities["city"] = city_match.group(1)
    district_match = re.search(r"([\u4e00-\u9fff]{2,8})区", clause)
    if district_match:
        entities["district"] = district_match.group(1)
    elif "浦东" in clause:
        entities["district"] = "浦东"
    elif "浦西" in clause:
        entities["district"] = "浦西"
    rent_match = re.search(r"(?:预算|不超过|最多|低于|以内)\s*(\d{3,6})\s*(?:元|块)?", clause)
    if rent_match:
        entities["max_rent"] = int(rent_match.group(1))
    bedroom_match = re.search(r"([0-9一二两三四五六七八九十]+)\s*(?:室|居|bed(?:room)?s?)", clause, re.I)
    if bedroom_match:
        entities["bedrooms"] = _parse_small_number(bedroom_match.group(1))
    metro_match = re.search(r"(?:近|靠近|附近|near)\s*(?:地铁|metro)?\s*([\u4e00-\u9fffA-Za-z0-9]+)", clause, re.I)
    if metro_match:
        entities["near_metro"] = metro_match.group(1)
    tags = [
        tag
        for marker, tag in (
            ("整租", "整租"),
            ("合租", "合租"),
            ("电梯", "电梯"),
            ("有阳台", "阳台"),
            ("近地铁", "近地铁"),
        )
        if marker in clause
    ]
    if tags:
        entities["tags"] = tags
    return entities


def _required_inputs(intent_type: RentalIntentType, entities: dict[str, object]) -> tuple[str, ...]:
    if intent_type == RentalIntentType.VIEWING_REQUEST:
        return ("listing_id or selected listing",)
    if intent_type == RentalIntentType.LISTING_RISK:
        return ("listing text",)
    if intent_type == RentalIntentType.CONTRACT_REVIEW:
        return ("contract text",)
    if intent_type == RentalIntentType.KNOWLEDGE_QUERY:
        return ("knowledge question",)
    if intent_type == RentalIntentType.LISTING_VERIFICATION:
        return ("listing facts or listing reference", "verification query")
    if intent_type == RentalIntentType.DISPUTE_SUMMARY:
        return ("dispute reason",)
    if intent_type == RentalIntentType.VIEWING_CHECKLIST:
        return ()
    if intent_type in {RentalIntentType.COMPARE_LISTINGS, RentalIntentType.RECOMMEND_LISTINGS}:
        return ("candidate listings",)
    if intent_type == RentalIntentType.SEARCH_LISTINGS and not any(
        key in entities for key in ("city", "district", "max_rent", "bedrooms", "near_metro", "tags")
    ):
        return ("search constraints",)
    return ()


def _confidence(intent_type: RentalIntentType, clause: str) -> float:
    if intent_type == RentalIntentType.USER_GOAL:
        return 0.35
    if intent_type == RentalIntentType.SEARCH_LISTINGS and "房源" in clause:
        return 0.92
    return 0.82


def _relations(intents: list[Intent], message: str) -> tuple[IntentRelation, ...]:
    if len(intents) < 2:
        return ()
    relation_type = (
        IntentRelationType.DEPENDS_ON
        if re.search(r"先|首先|然后|之后|再|first|then|after", message, re.I)
        else IntentRelationType.INDEPENDENT
    )
    return tuple(
        IntentRelation(
            from_intent_id=intents[index - 1].intent_id,
            to_intent_id=intents[index].intent_id,
            relation=relation_type,
        )
        for index in range(1, len(intents))
    )


def _ambiguities(message: str) -> tuple[str, ...]:
    if re.search(r"或者|还是|哪个|不确定|either|or", message, re.I):
        return ("multiple_interpretations_or_alternatives",)
    return ()


def _parse_small_number(value: str) -> int:
    if value.isdigit():
        return int(value)
    mapping = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
               "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    if value in mapping:
        return mapping[value]
    raise ValueError(f"unsupported bedroom number: {value}")
