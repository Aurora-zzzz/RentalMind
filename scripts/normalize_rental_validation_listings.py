"""Normalize the legacy RentalMind validation snapshot for RentalMindAgentPy.

The source file is intentionally kept untouched.  This script produces a
provider-neutral listing fixture that the current repository can load while
retaining source/provenance and data-quality metadata for explanations.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = Path(r"D:\LLM\RentalMind\data\validation\rental_real_schema_v1.json")
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json"


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _split_values(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = _text(value)
    if not text:
        return []
    return [item.strip() for item in re.split(r"[,，、;；|]", text) if item.strip()]


def normalize(source: Path, output: Path) -> dict[str, Any]:
    raw = json.loads(source.read_text(encoding="utf-8"))
    rows = raw.get("listings") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        raise ValueError("validation fixture must contain a listings array")

    # The source snapshot omits city, but every district belongs to the
    # Shanghai sample scope.  Keep this inference explicit in metadata.
    inferred_city = "上海"
    seen_ids: Counter[str] = Counter()
    normalized_rows: list[dict[str, Any]] = []

    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"listing at index {index} is not an object")
        original_id = _text(row.get("listing_id"))
        if not original_id:
            raise ValueError(f"listing at index {index} has no listing_id")
        seen_ids[original_id] += 1
        listing_id = original_id
        if seen_ids[original_id] > 1:
            listing_id = f"{original_id}-dup-{seen_ids[original_id]:02d}"

        rent = row.get("rent_monthly", row.get("rent"))
        area = row.get("area_m2", row.get("area"))
        bedrooms = row.get("bedrooms")
        if not isinstance(rent, (int, float)) or rent <= 0:
            raise ValueError(f"invalid rent for {original_id}")
        if not isinstance(area, (int, float)) or area <= 0:
            raise ValueError(f"invalid area for {original_id}")
        if not isinstance(bedrooms, int) or bedrooms < 0:
            raise ValueError(f"invalid bedrooms for {original_id}")

        source_tags = _split_values(row.get("tags"))
        subway_stations = _split_values(row.get("subway"))
        normalized: dict[str, Any] = {
            "listing_id": listing_id,
            "title": _text(row.get("title")) or listing_id,
            "description": _text(row.get("description")),
            "city": inferred_city,
            "district": _text(row.get("district")) or "未知",
            "community": _text(row.get("community")),
            "address": _text(row.get("address")),
            "monthly_rent": int(rent),
            "area_sqm": float(area),
            "bedrooms": bedrooms,
            "bathrooms": row.get("bathrooms"),
            "floor": _text(row.get("floor")),
            "orientation": _text(row.get("orientation")),
            "rent_type": _text(row.get("rent_type")),
            "metro_stations": subway_stations,
            "tags": source_tags,
            "source_type": "external_validation",
            "source_provider": _text(row.get("source_provider")) or "rental_real_sample",
            "source_url": _text(row.get("source_url")),
            "source_listing_id": _text(row.get("source_listing_id")),
            "source_row": index,
            "source_is_live": bool(raw.get("is_live", False)),
            "is_live": False,
            "demo_only": True,
            "is_synthetic": bool(row.get("is_synthetic", False)),
            "real": bool(row.get("real", False)),
            "data_quality": row.get("data_quality") or {},
            "provenance": row.get("provenance") or {},
            "normalization": {
                "source_city_missing": not bool(_text(row.get("city"))),
                "city_value": inferred_city,
                "city_method": "dataset_scope_inference",
                "subway_source_field": "subway",
                "duplicate_id_suffix_applied": listing_id != original_id,
            },
        }
        if listing_id != original_id:
            normalized["original_listing_id"] = original_id
        normalized_rows.append(normalized)

    result = {
        "dataset_id": "rental_real_schema_v1_normalized",
        "schema_version": "rentalmindagentpy-listing-v1",
        "source_file": str(source),
        "source_dataset": raw.get("source_dataset"),
        "source_is_live": bool(raw.get("is_live", False)),
        "is_live": False,
        "demo_only": True,
        "normalization_policy": {
            "city": "上海 inferred from the source validation dataset scope; original city fields were empty",
            "subway": "split source subway field; empty source remains empty",
            "identity": "duplicate listing IDs receive a deterministic -dup-NN suffix",
            "provenance": "source, quality and provenance metadata are retained per listing",
        },
        "listings": normalized_rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = normalize(args.source, args.output)
    print(f"normalized={len(result['listings'])}")
    print(f"output={args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
