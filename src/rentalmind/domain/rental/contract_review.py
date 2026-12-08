"""Deterministic plain-text rental contract review Workflow.

The Workflow extracts explicit facts, checks common clause coverage and can
compare monthly rent with a current-case listing snapshot.  It never calls an
LLM or network, does not persist contract text and does not provide a legal
conclusion.  A Tool adapter in ``capabilities.rental`` exposes this bounded
Workflow through the normal Runtime pipeline.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping


MAX_CONTRACT_CHARS = 30_000
_REQUIRED_CONTRACT_FIELDS = (
    "rent_monthly",
    "deposit_amount",
    "deposit_months",
    "payment_cycle",
    "lease_start",
    "lease_end",
)


@dataclass(frozen=True, slots=True)
class ContractField:
    field: str
    value: Any = None
    normalized_value: Any = None
    unit: str | None = None
    status: str = "missing"
    source_text: str | None = None
    notes: str = ""
    # Keep every candidate when a contract contains conflicting values. The
    # scalar fields remain convenient for the unambiguous case, while this
    # collection prevents downstream code from silently treating the first
    # amount as authoritative.
    candidates: tuple[Mapping[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "normalized_value": self.normalized_value,
            "unit": self.unit,
            "status": self.status,
            "source_text": self.source_text,
            "notes": self.notes,
            "candidates": [dict(item) for item in self.candidates],
        }


@dataclass(frozen=True, slots=True)
class ClauseFinding:
    category: str
    severity: str
    status: str
    message: str
    source_text: str | None = None
    knowledge_needed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "severity": self.severity,
            "status": self.status,
            "message": self.message,
            "source_text": self.source_text,
            "knowledge_needed": self.knowledge_needed,
        }


@dataclass(frozen=True, slots=True)
class ListingContractComparison:
    field: str
    listing_value: Any = None
    contract_value: Any = None
    difference: Any = None
    status: str = "not_comparable"
    listing_source: dict[str, Any] = field(default_factory=dict)
    contract_source: dict[str, Any] = field(default_factory=dict)
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "listing_value": self.listing_value,
            "contract_value": self.contract_value,
            "difference": self.difference,
            "status": self.status,
            "listing_source": dict(self.listing_source),
            "contract_source": dict(self.contract_source),
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class ContractReviewResult:
    contract_fields: dict[str, ContractField]
    clause_findings: tuple[ClauseFinding, ...]
    listing_comparisons: tuple[ListingContractComparison, ...]
    missing_fields: tuple[str, ...]
    ambiguous_fields: tuple[str, ...]
    listing_id: str | None = None
    listing_ref: str | None = None
    listing_resolution: str = "not_provided"
    knowledge_queries: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": True,
            "tool_name": "review_rental_contract",
            "listing_id": self.listing_id,
            "listing_ref": self.listing_ref,
            "listing_resolution": self.listing_resolution,
            "contract_fields": {
                name: value.to_dict() for name, value in self.contract_fields.items()
            },
            "clause_findings": [item.to_dict() for item in self.clause_findings],
            "listing_comparisons": [item.to_dict() for item in self.listing_comparisons],
            "missing_fields": list(self.missing_fields),
            "ambiguous_fields": list(self.ambiguous_fields),
            "knowledge_needed": bool(self.knowledge_queries),
            "knowledge_queries": list(self.knowledge_queries),
            "contract_text_persisted": False,
            "limitations": [
                "只分析用户提供的纯文本合同，不代表已审阅附件或原件。",
                "未核验签署方身份、房屋产权、地方政策或合同效力。",
                "结果是结构化风险提示，不构成正式法律意见。",
            ],
        }


class ContractReviewWorkflow:
    """A bounded, synchronous domain Workflow with no nested Agent loop."""

    def run(
        self,
        contract_text: str,
        *,
        listing: Mapping[str, Any] | None = None,
        listing_ref: str | None = None,
    ) -> ContractReviewResult:
        text = str(contract_text or "")
        if not text.strip():
            raise ValueError("contract_text must not be empty")
        if len(text) > MAX_CONTRACT_CHARS:
            raise ValueError(
                f"contract_text exceeds {MAX_CONTRACT_CHARS} characters; submit it in sections"
            )
        fields = parse_contract_text(text)
        findings = check_common_clauses(fields, text)
        comparisons = compare_contract_listing(fields, listing) if listing else ()
        # Only core commercial/date fields are completeness requirements.  The
        # early-termination penalty is optional and is reported through clause
        # findings when an early-termination clause is present; it should not
        # make every otherwise normal contract look incomplete.
        missing = tuple(
            name
            for name in _REQUIRED_CONTRACT_FIELDS
            if fields[name].status == "missing"
        )
        ambiguous = tuple(
            name
            for name in _REQUIRED_CONTRACT_FIELDS
            if fields[name].status == "ambiguous"
        )
        knowledge_queries = _knowledge_queries(findings)
        listing_id = None
        if listing:
            listing_id = str(listing.get("listing_id") or "") or None
        return ContractReviewResult(
            contract_fields=fields,
            clause_findings=findings,
            listing_comparisons=comparisons,
            missing_fields=missing,
            ambiguous_fields=ambiguous,
            listing_id=listing_id,
            listing_ref=_clean_ref(listing_ref),
            listing_resolution="matched" if listing else "not_provided",
            knowledge_queries=knowledge_queries,
        )


_FIELD_PATTERNS: dict[str, tuple[str, ...]] = {
    "rent_monthly": (
        r"(?:月租金|月租|租金)[^\n。；;]{0,24}?(?P<value>\d+(?:[,，]\d{3})*(?:\.\d+)?)\s*(?:元|人民币|rmb|￥)?",
        r"(?:月租金|月租|租金)[^\n。；;]{0,24}?(?P<value>[零〇一二两三四五六七八九十百千万亿壹贰貳叁參肆伍陆陸柒捌玖拾佰仟萬]+)元",
    ),
    "deposit_amount": (
        r"(?:押金|保证金)[^\n。；;]{0,24}?(?P<value>\d+(?:[,，]\d{3})*(?:\.\d+)?)\s*(?:元|人民币|rmb|￥)",
        r"(?:押金|保证金)[^\n。；;]{0,24}?(?P<value>[零〇一二两三四五六七八九十百千万亿壹贰貳叁參肆伍陆陸柒捌玖拾佰仟萬]+)元",
    ),
    "deposit_months": (r"押(?P<value>[一二三四五六七八九十\d]+)月",),
    "payment_cycle": (
        r"押[一二三四五六七八九十\d]+付(?P<value>[一二三四五六七八九十\d]+)",
        r"(?P<value>月付|季付|半年付|年付|按月|按季度|按年)",
    ),
    "lease_start": (
        r"(?:租期|租赁期限|起租日|开始日期)[^\n]{0,24}?(?P<value>20\d{2}[年./-]\d{1,2}[月./-]\d{1,2}日?)",
    ),
    "lease_end": (
        r"(?:至|到|结束日期|截止日期)[^\n]{0,24}?(?P<value>20\d{2}[年./-]\d{1,2}[月./-]\d{1,2}日?)",
    ),
    "early_termination_notice": (
        r"(?:提前退租|提前解约|解除合同)[^\n。；;]{0,50}?(?P<value>提前?\s*\d+\s*(?:天|日|个月|月))",
    ),
    "early_termination_penalty": (
        r"(?:提前退租|提前解约|解除合同)[^\n。；;]{0,80}?(?P<value>[^\n。；;]{0,48}(?:违约金|押金不退|押金一律不退|赔偿|扣除)[^\n。；;]{0,32})",
    ),
}


_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "壹": 1,
    "贰": 2,
    "貳": 2,
    "叁": 3,
    "參": 3,
    "肆": 4,
    "伍": 5,
    "陆": 6,
    "陸": 6,
    "柒": 7,
    "捌": 8,
    "玖": 9,
}
_CN_UNITS = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000, "万": 10000, "萬": 10000, "亿": 100000000}


def parse_contract_text(text: str) -> dict[str, ContractField]:
    fields = {
        name: _field_from_patterns(name, patterns, text)
        for name, patterns in _FIELD_PATTERNS.items()
    }
    for name in ("lease_start", "lease_end"):
        item = fields[name]
        if item.status == "extracted":
            normalized = _normalize_date(item.value)
            if normalized is None:
                fields[name] = _replace(item, status="ambiguous", notes="日期格式无法确定")
            else:
                fields[name] = _replace(item, normalized_value=normalized)

    cycle = re.search(
        r"押(?P<deposit>[一二三四五六七八九十\d]+)月?付(?P<payment>[一二三四五六七八九十\d]+)",
        text,
    )
    if cycle:
        deposit_months = _cn_number(cycle.group("deposit"))
        payment = _cn_number(cycle.group("payment")) or cycle.group("payment")
        excerpt = _excerpt(text, cycle.start(), cycle.end())
        fields["deposit_months"] = ContractField(
            "deposit_months", cycle.group("deposit"), deposit_months, status="extracted", source_text=excerpt
        )
        fields["payment_cycle"] = ContractField(
            "payment_cycle",
            cycle.group(0),
            f"押{deposit_months}付{payment}",
            status="extracted",
            source_text=excerpt,
        )

    if fields["deposit_amount"].status == "missing":
        rent = fields["rent_monthly"].normalized_value
        months = fields["deposit_months"].normalized_value
        if rent is not None and months is not None:
            derived = float(rent) * float(months)
            fields["deposit_amount"] = ContractField(
                "deposit_amount",
                derived,
                derived,
                unit="CNY",
                status="derived",
                notes="合同未直接写明押金金额，根据明确月租金和押金月数推算",
            )
    return fields


def check_common_clauses(
    fields: Mapping[str, ContractField],
    contract_text: str,
) -> tuple[ClauseFinding, ...]:
    findings: list[ClauseFinding] = []
    for name, label in (
        ("rent_monthly", "月租金"),
        ("deposit_months", "押金月数"),
        ("payment_cycle", "付款周期"),
        ("lease_start", "租期开始日期"),
        ("lease_end", "租期结束日期"),
    ):
        item = fields[name]
        if item.status == "missing":
            findings.append(ClauseFinding(name, "medium", "missing", f"合同未明确{label}。"))
        elif item.status == "ambiguous":
            findings.append(ClauseFinding(name, "medium", "ambiguous", f"合同中的{label}存在歧义，需要核对。", item.source_text, True))

    text = str(contract_text or "")
    early_lines = [
        line.strip()
        for line in text.splitlines()
        if any(word in line for word in ("提前退租", "提前解约", "解除合同"))
    ]
    if not early_lines:
        findings.append(ClauseFinding("early_termination", "low", "missing", "未找到明确的提前退租处理条款。"))
    else:
        source = "；".join(early_lines)[:220]
        if any(word in source for word in ("一律不退", "全部承担", "无条件", "违约金")):
            findings.append(ClauseFinding("early_termination", "medium", "needs_confirmation", "提前退租责任表述较重或缺少适用条件，建议进一步核实。", source, True))
        elif fields["early_termination_notice"].status == "missing":
            findings.append(ClauseFinding("early_termination", "medium", "ambiguous", "出现提前退租条款，但未识别到明确通知期限。", source, True))

    repair_lines = [
        line.strip()
        for line in text.splitlines()
        if any(word in line for word in ("维修", "修理", "自然损耗"))
    ]
    if not repair_lines:
        findings.append(ClauseFinding("maintenance", "medium", "missing", "未找到明确的维修责任条款。"))
    elif "全部" in "；".join(repair_lines) and any(word in "；".join(repair_lines) for word in ("承租人", "租客")):
        findings.append(ClauseFinding("maintenance", "medium", "needs_confirmation", "维修责任可能被笼统地全部转给承租人，建议区分人为损坏与自然损耗。", "；".join(repair_lines)[:220], True))

    return tuple(findings)


def compare_contract_listing(
    fields: Mapping[str, ContractField],
    listing: Mapping[str, Any],
) -> tuple[ListingContractComparison, ...]:
    contract_field = fields["rent_monthly"]
    contract_value = contract_field.normalized_value if contract_field.status in {"extracted", "derived"} else None
    listing_value = _number(listing.get("monthly_rent", listing.get("rent_monthly")))
    listing_source = {
        "listing_id": listing.get("listing_id"),
        "field": "monthly_rent",
        "source_type": listing.get("source_type", "unknown"),
    }
    contract_source = {"field": "rent_monthly", "source_text": contract_field.source_text}
    if listing_value is None or contract_value is None:
        return (
            ListingContractComparison(
                "rent_monthly",
                listing_value,
                contract_value,
                listing_source=listing_source,
                contract_source=contract_source,
                message="房源或合同缺少可确定的月租字段，暂不能比较。",
            ),
        )
    difference = round(float(contract_value) - listing_value, 2)
    matched = difference == 0
    return (
        ListingContractComparison(
            "rent_monthly",
            listing_value,
            contract_value,
            difference,
            "matched" if matched else "conflict",
            listing_source,
            contract_source,
            "合同与房源记录一致。" if matched else f"合同与房源记录相差 {difference:g} 元/月。",
        ),
    )


def contract_review_error(error_type: str, message: str, *, listing_ref: str | None = None) -> dict[str, Any]:
    return {
        "success": False,
        "tool_name": "review_rental_contract",
        "listing_ref": listing_ref,
        "error_type": error_type,
        "error": message,
        "contract_text_persisted": False,
        "limitations": ["未完成合同审查 Workflow，不应据此得出合同结论。"],
    }


def _field_from_patterns(name: str, patterns: tuple[str, ...], text: str) -> ContractField:
    matches: list[re.Match[str]] = []
    for pattern in patterns:
        matches.extend(re.finditer(pattern, text, re.IGNORECASE))
    # A user may write “租金写了 3000，后面又写 3200” without repeating the
    # field label. Capture that explicit correction, while avoiding unrelated
    # listing prices after a comma in the comparison scenario.
    if name == "rent_monthly":
        matches.extend(
            re.finditer(
                r"(?:月租金|月租|租金)[^\n。；;]{0,80}?(?:后面又写|又写|改为|变更为|写成|另写|同时写明|后文写明)"
                r"\s*(?P<value>\d+(?:[,，]\d{3})*(?:\.\d+)?)\s*(?:元|人民币|rmb|￥)?",
                text,
                re.IGNORECASE,
            )
        )
    if not matches:
        return ContractField(name)
    values: list[tuple[Any, str, str]] = []
    for match in sorted(matches, key=lambda item: item.start()):
        raw = (match.groupdict().get("value") or "").strip()
        normalized: Any = raw
        if name in {"rent_monthly", "deposit_amount"}:
            normalized = _number(raw) or _chinese_money(raw.rstrip("元"))
        elif name == "deposit_months":
            normalized = _cn_number(raw)
        values.append((normalized, raw, _excerpt(text, match.start(), match.end())))
    unique = {str(value[0]) for value in values}
    if len(unique) > 1:
        candidates = tuple(
            {
                "value": raw,
                "normalized_value": normalized,
                "source_text": source,
            }
            for normalized, raw, source in values[:5]
        )
        return ContractField(
            name,
            status="ambiguous",
            source_text="；".join(value[2] for value in values[:3]),
            notes="合同中出现多个不一致候选值，需要人工核对",
            candidates=candidates,
        )
    normalized, raw, source = values[0]
    return ContractField(
        name,
        raw,
        normalized,
        unit="CNY" if name in {"rent_monthly", "deposit_amount"} else None,
        status="extracted" if normalized is not None else "ambiguous",
        source_text=source,
        candidates=(
            {
                "value": raw,
                "normalized_value": normalized,
                "source_text": source,
            },
        ),
    )


def _knowledge_queries(findings: tuple[ClauseFinding, ...]) -> tuple[str, ...]:
    values: list[str] = []
    for finding in findings:
        if not finding.knowledge_needed:
            continue
        if finding.category == "early_termination":
            values.append("住宅租赁提前退租和押金处理的一般规则")
        elif finding.category == "maintenance":
            values.append("住宅租赁维修责任和自然损耗的一般规则")
    return tuple(dict.fromkeys(values))


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("，", "")
    match = re.search(r"\d+(?:\.\d+)?", text)
    if match:
        result = float(match.group(0))
        return result * 10000 if "万" in text else result
    return None


def _chinese_money(value: str) -> float | None:
    value = str(value or "").strip()
    if not value:
        return None
    if all(char in _CN_DIGITS for char in value):
        return float(int("".join(str(_CN_DIGITS[char]) for char in value)))
    total = 0
    section = 0
    number = 0
    for char in value:
        if char in _CN_DIGITS:
            number = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            unit = _CN_UNITS[char]
            if unit >= 10000:
                section = (section + (number or 0)) * unit
                total += section
                section = 0
            else:
                section += (number or 1) * unit
            number = 0
        else:
            return None
    return float(total + section + number)


def _cn_number(value: str) -> int | None:
    value = str(value or "").strip()
    if value.isdigit():
        return int(value)
    if value in _CN_DIGITS:
        return _CN_DIGITS[value]
    if "十" in value or "拾" in value:
        normalized = value.replace("拾", "十")
        left, right = normalized.split("十", 1)
        return (_CN_DIGITS.get(left, 1) * 10) + _CN_DIGITS.get(right, 0)
    return None


def _normalize_date(value: Any) -> str | None:
    text = str(value or "").replace("年", "-").replace("月", "-").replace("日", "")
    text = text.replace("/", "-").replace(".", "-")
    try:
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None


def _excerpt(text: str, start: int, end: int, limit: int = 180) -> str:
    value = re.sub(r"\s+", " ", text[max(0, start - 45):min(len(text), end + 45)]).strip()
    return value[:limit]


def _replace(item: ContractField, **changes: Any) -> ContractField:
    values = item.to_dict()
    values.update(changes)
    return ContractField(**values)


def _clean_ref(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:80] or None


__all__ = [
    "MAX_CONTRACT_CHARS",
    "ClauseFinding",
    "ContractField",
    "ContractReviewResult",
    "ContractReviewWorkflow",
    "ListingContractComparison",
    "check_common_clauses",
    "compare_contract_listing",
    "contract_review_error",
    "parse_contract_text",
]
