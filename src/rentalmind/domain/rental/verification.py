"""Deterministic association of public evidence with a target listing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class PublicEvidence:
    title: str
    snippet: str
    url: str | None = None
    source_site: str | None = None
    listing_id: str | None = None
    address: str | None = None
    community: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "snippet": self.snippet,
            "url": self.url,
            "source_site": self.source_site,
            "listing_id": self.listing_id,
            "address": self.address,
            "community": self.community,
        }


@dataclass(frozen=True, slots=True)
class EvidenceAssociation:
    evidence: PublicEvidence
    association_level: str
    reason: str
    claim_status: str

    def to_dict(self) -> dict[str, Any]:
        value = self.evidence.to_dict()
        value.update(
            {
                "association_level": self.association_level,
                "association_reason": self.reason,
                "claim_status": self.claim_status,
            }
        )
        return value


@dataclass(frozen=True, slots=True)
class ListingVerificationResult:
    listing_id: str
    overall_status: str
    search_status: str
    associations: tuple[EvidenceAssociation, ...] = ()
    searches_performed: int = 0
    limitations: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": True,
            "tool_name": "build_listing_verification_report",
            "listing_id": self.listing_id,
            "overall_status": self.overall_status,
            "search_status": self.search_status,
            "searches_performed": self.searches_performed,
            "evidence": [item.to_dict() for item in self.associations],
            "listing_verified": False,
            "legal_or_ownership_conclusion": False,
            "limitations": list(self.limitations),
        }


class ListingVerificationWorkflow:
    """Build a report without searching, calling an LLM or opening a loop."""

    def run(
        self,
        listing: Mapping[str, Any],
        evidence: Sequence[Mapping[str, Any]],
        *,
        search_status: str = "success",
        searches_performed: int = 0,
    ) -> ListingVerificationResult:
        listing_id = str(listing.get("listing_id") or listing.get("id") or "").strip()
        if not listing_id:
            raise ValueError("listing_id is required for verification")
        associations = tuple(
            _associate(listing, _evidence(item))
            for item in evidence
            if isinstance(item, Mapping)
        )
        if search_status in {"failed", "timeout"}:
            status = "search_failed"
        elif not associations:
            status = "no_evidence_found"
        elif any(item.association_level.startswith("exact_") for item in associations):
            status = "evidence_found"
        else:
            status = "weak_or_unrelated_evidence"
        return ListingVerificationResult(
            listing_id=listing_id,
            overall_status=status,
            search_status=search_status,
            associations=associations,
            searches_performed=max(0, int(searches_performed)),
            limitations=(
                "公开网页证据不等于房源已被验证、产权已确认或投诉事实已成立。",
                "同名小区或相似标题只能作为弱关联，不能直接归因到目标房源。",
            ),
        )


def _evidence(value: Mapping[str, Any]) -> PublicEvidence:
    return PublicEvidence(
        title=str(value.get("title") or "").strip()[:200],
        snippet=str(value.get("snippet") or value.get("content") or "").strip()[:1000],
        url=_text(value.get("url")),
        source_site=_text(value.get("source_site") or value.get("site")),
        listing_id=_text(value.get("listing_id")),
        address=_text(value.get("address")),
        community=_text(value.get("community")),
    )


def _associate(listing: Mapping[str, Any], evidence: PublicEvidence) -> EvidenceAssociation:
    listing_id = _text(listing.get("listing_id") or listing.get("id"))
    source_url = _text(listing.get("source_url") or listing.get("url"))
    address = _text(listing.get("address"))
    community = _text(listing.get("community") or listing.get("community_name"))
    if listing_id and evidence.listing_id and listing_id == evidence.listing_id:
        return EvidenceAssociation(evidence, "exact_listing_id", "证据显式包含目标 listing_id。", "candidate_match")
    if source_url and evidence.url and source_url == evidence.url:
        return EvidenceAssociation(evidence, "exact_source_url", "证据 URL 与房源来源 URL 一致。", "candidate_match")
    if address and evidence.address and address == evidence.address:
        return EvidenceAssociation(evidence, "exact_address", "证据显式包含目标地址。", "candidate_match")
    text = " ".join((evidence.title, evidence.snippet, evidence.community or "")).casefold()
    if community and community.casefold() in text:
        return EvidenceAssociation(evidence, "same_community_only", "仅匹配小区或社区名称，不能归因到具体房源。", "not_verified")
    return EvidenceAssociation(evidence, "unrelated", "没有识别到目标房源的稳定关联字段。", "not_verified")


def _text(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


__all__ = [
    "EvidenceAssociation",
    "ListingVerificationResult",
    "ListingVerificationWorkflow",
    "PublicEvidence",
]
