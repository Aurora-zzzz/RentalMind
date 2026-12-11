"""User-scoped workspace and latest search references."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from uuid import uuid4


@dataclass
class RentalCase:
    user_id: str
    title: str
    case_id: str = field(default_factory=lambda: uuid4().hex)
    status: str = "active"
    stage: str = "exploring"
    constraints: dict = field(default_factory=dict)
    last_search_refs: dict = field(default_factory=dict)
    external_listings: dict = field(default_factory=dict)
    favorites: list = field(default_factory=list)
    excluded: dict = field(default_factory=dict)
    selected_listing_id: str | None = None
    updated_at: str = ""

    def dump(self):
        return asdict(self)

    def resolve(self, ref):
        if isinstance(ref, str) and ref.startswith("#"):
            if ref not in self.last_search_refs:
                raise ValueError(f"Unknown display reference. Valid: {list(self.last_search_refs)}")
            return self.last_search_refs[ref]
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError("listing_ref is required")
        return ref

    def touch(self):
        self.updated_at = datetime.now(timezone.utc).isoformat()
