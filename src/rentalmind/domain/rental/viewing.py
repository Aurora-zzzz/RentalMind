"""Deterministic, evidence-oriented viewing checklist generation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ChecklistSection:
    category: str
    items: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"category": self.category, "items": list(self.items)}


@dataclass(frozen=True, slots=True)
class ViewingChecklistResult:
    focus: str
    property_type: str
    sections: tuple[ChecklistSection, ...]
    listing_reference: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": True,
            "tool_name": "build_rental_viewing_checklist",
            "focus": self.focus,
            "property_type": self.property_type,
            "listing_reference": self.listing_reference,
            "checklist": [section.to_dict() for section in self.sections],
            "external_source_checked": False,
            "inspection_completed": False,
            "disclaimer": (
                "这是通用核验清单，不代表已经实地检查房屋、核验身份或确认合同效力。"
            ),
        }


class RentalViewingChecklistService:
    """Build a checklist by inspection phase and user focus."""

    def build(
        self,
        *,
        focus: str = "通用",
        property_type: str = "普通住宅",
        listing_reference: str | None = None,
    ) -> ViewingChecklistResult:
        normalized_focus = _clean_text(focus, default="通用", limit=120)
        normalized_type = _clean_text(property_type, default="普通住宅", limit=40)
        lowered = normalized_focus.casefold()
        sections = list(_BASE_SECTIONS)
        if any(word in lowered for word in ("安全", "风险", "核验", "verify")):
            sections.append(
                ChecklistSection(
                    "风险优先",
                    (
                        "大额预付前完成身份、合同、地址和费用核验",
                        "拒绝提交密码、验证码或超出必要范围的完整身份证件",
                        "核对收款主体与合同主体，不使用他人账户代收作为默认合理",
                    ),
                )
            )
        if any(word in lowered for word in ("签约", "合同", "contract")):
            sections.append(
                ChecklistSection(
                    "签约前",
                    (
                        "逐条确认空白项、附加收费、维修责任和退租条件",
                        "确认双方签字盖章版本和附件清单均已保存",
                        "不要仅依据口头承诺，重要约定写入合同或补充协议",
                    ),
                )
            )
        if any(word in lowered for word in ("通勤", "交通", "metro", "commute")):
            sections.append(
                ChecklistSection(
                    "通勤与周边",
                    (
                        "在实际出发时间测试到工作地或学校的路线",
                        "确认地铁站、公交站和步行路径不是仅凭宣传距离",
                        "观察夜间照明、噪音、商业和生活配套",
                    ),
                )
            )
        return ViewingChecklistResult(
            focus=normalized_focus,
            property_type=normalized_type,
            sections=tuple(sections),
            listing_reference=_clean_text(listing_reference, default="", limit=80) or None,
        )


_BASE_SECTIONS = (
    ChecklistSection(
        "位置与主体",
        (
            "确认实际地址、楼栋、房号与房源描述一致",
            "核对出租主体、合同主体和收款主体是否一致",
            "确认看房联系人身份和联系方式，保留沟通凭证",
        ),
    ),
    ChecklistSection(
        "房屋与设备",
        (
            "检查漏水、墙面、门锁、窗户、采光和通风",
            "测试水电、燃气、空调、热水器和家具家电",
            "记录已有损坏并拍照，确认维修责任和交接方式",
        ),
    ),
    ChecklistSection(
        "费用与合同",
        (
            "核对月租、押金、服务费、杂费和支付对象",
            "确认租期、付款周期、维修责任、退租和续租条款",
            "要求取得书面合同、费用明细和所有附件",
        ),
    ),
    ChecklistSection(
        "证据与下一步",
        (
            "保存房源页面、聊天记录、合同版本和付款凭证",
            "把口头承诺整理成待写入合同的条款清单",
            "未完成主体、费用和合同核验前，不支付不可追回的大额费用",
        ),
    ),
)


def _clean_text(value: str | None, *, default: str, limit: int) -> str:
    text = str(value or "").strip()
    return (text or default)[:limit]


__all__ = [
    "ChecklistSection",
    "RentalViewingChecklistService",
    "ViewingChecklistResult",
]
