"""Conservative rule-based screening of user-provided listing text."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


MAX_LISTING_TEXT_CHARS = 12_000


@dataclass(frozen=True, slots=True)
class RiskSignal:
    code: str
    label: str
    severity: str
    matched_terms: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "label": self.label,
            "severity": self.severity,
            "matched_terms": list(self.matched_terms),
        }


@dataclass(frozen=True, slots=True)
class ListingRiskResult:
    risk_level: str
    signals: tuple[RiskSignal, ...]
    listing_reference: str | None

    def to_dict(self) -> dict[str, Any]:
        labels = [signal.label for signal in self.signals]
        return {
            "success": True,
            "tool_name": "check_rental_listing_risk",
            "risk_level": self.risk_level,
            "risk_signals": [signal.to_dict() for signal in self.signals]
            or [{"code": "no_covered_signal", "label": "未发现规则覆盖的显式风险信号", "severity": "info", "matched_terms": []}],
            "risk_signal_labels": labels or ["未发现规则覆盖的显式风险信号"],
            "required_checks": _required_checks(bool(self.signals)),
            "listing_reference": self.listing_reference,
            "external_source_checked": False,
            "legal_or_ownership_conclusion": False,
            "evidence_basis": "仅基于用户提供的 listing_text 规则筛查",
            "limitations": [
                "没有访问公开网页、平台后台或产权登记信息。",
                "未发现规则覆盖信号不等于房源安全。",
            ],
        }


class RentalListingRiskService:
    """Apply explicit signals without making ownership or legal conclusions."""

    def check(
        self,
        listing_text: str,
        *,
        listing_reference: str | None = None,
    ) -> ListingRiskResult:
        text = str(listing_text or "").strip()
        if not text:
            raise ValueError("listing_text must not be empty")
        if len(text) > MAX_LISTING_TEXT_CHARS:
            raise ValueError(
                f"listing_text exceeds {MAX_LISTING_TEXT_CHARS} characters"
            )
        lowered = text.casefold()
        signals = tuple(
            RiskSignal(code, label, severity, tuple(term for term in terms if term in lowered))
            for code, label, severity, terms in _RULES
            if any(term in lowered for term in terms)
        )
        risk_level = (
            "high"
            if any(signal.severity == "high" for signal in signals)
            else "medium"
            if any(signal.severity == "medium" for signal in signals)
            else "low"
        )
        return ListingRiskResult(
            risk_level=risk_level,
            signals=signals,
            listing_reference=_clean_ref(listing_reference),
        )


_RULES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        "advance_payment_before_verification",
        "要求在看房或签约前先转账/付款",
        "high",
        ("先转", "先付", "先交钱", "先打款", "先汇款", "看房前付款", "签约前付款"),
    ),
    (
        "identity_or_payment_party_unclear",
        "身份、出租关系或收款主体不清",
        "high",
        ("二房东", "转租", "个人收款", "身份不明", "不提供身份证", "收款人不一致", "主体不一致"),
    ),
    (
        "contract_or_viewing_refused",
        "拒绝提供合同或拒绝看房",
        "high",
        ("不提供合同", "不给合同", "拒绝看房", "不能看房", "不让看房"),
    ),
    (
        "credential_or_otp_request",
        "索要密码、验证码或完整敏感证件信息",
        "high",
        ("验证码", "短信码", "登录密码", "支付密码", "完整身份证照片"),
    ),
    (
        "non_refundable_fee",
        "存在不可退费用表述",
        "medium",
        ("不可退", "不退", "概不退", "费用一律不退"),
    ),
    (
        "unusual_fee_structure",
        "费用结构需要进一步核对",
        "medium",
        ("高额中介费", "服务费过高", "额外管理费", "转账手续费"),
    ),
    (
        "information_inconsistency",
        "房源文字存在主体、地址或图片信息不一致",
        "medium",
        ("地址不一致", "姓名不一致", "图片与描述不符", "信息不一致"),
    ),
)


def _required_checks(has_signals: bool) -> list[str]:
    checks = [
        "核对房源地址、出租主体、合同主体与收款主体是否一致",
        "要求查看书面租赁合同和完整费用明细",
        "确认押金、服务费、退还条件和支付对象",
        "在付款前保留房源页面、聊天记录、合同和转账凭证",
    ]
    if has_signals:
        checks.append("在风险信号核验完成前，不支付不可追回的大额费用")
    return checks


def _clean_ref(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:80] or None


__all__ = [
    "MAX_LISTING_TEXT_CHARS",
    "ListingRiskResult",
    "RentalListingRiskService",
    "RiskSignal",
]
