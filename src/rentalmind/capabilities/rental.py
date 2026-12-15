"""Atomic search, workspace edits and numeric verification."""

from collections import Counter
from dataclasses import replace
from math import isfinite
from uuid import uuid4

from ..domain.rental.case import RentalCase
from ..domain.rental.case_store import RentalCaseStore
from ..domain.rental.in_memory import _matches
from ..domain.rental.models import ListingSearchRequest, RentalListing
from ..domain.rental.numbers import AMOUNTS, verify_numbers
from ..tools.executor import validate_arguments
from ..tools.spec import ToolSpec

ACTIONS = ("create_case", "switch_case", "update_constraints", "favorite", "remove_favorite",
           "exclude", "undo_exclude", "select", "clear_selection", "add_external_listing", "archive_case")
SORTS = ("match_score", "price_asc", "price_desc", "area_desc")
SEARCH_FIELDS = {
    **dict.fromkeys(("city", "district", "near_metro"), {"type": "string"}),
    **dict.fromkeys(("min_rent", "max_rent", "area_min", "area_max"), {"type": "number"}),
    "bedrooms": {"type": "integer"}, "rent_type": {"type": "string", "enum": ["whole", "shared"]},
    "tags": {"type": "array", "items": {"type": "string"}},
}


def _schema(kind, **extra):
    return {"type": kind, **extra}


CONSTRAINT_FIELDS = {**SEARCH_FIELDS, "notes": _schema("string")}
EXTERNAL_FIELDS = {
    **dict.fromkeys(("title", "city", "district", "notes", "source_note"), _schema("string")),
    "monthly_rent": _schema("number"), "area_sqm": _schema("number"),
    "bedrooms": SEARCH_FIELDS["bedrooms"], "rent_type": SEARCH_FIELDS["rent_type"],
}


def _tool(name, description, handler, props, required=(), side_effect="read"):
    return ToolSpec(name=name, description=description, handler=handler, side_effect=side_effect,
                    input_schema={"type": "object", "properties": props, "required": list(required),
                                  "additionalProperties": False})


def _validate_record(value, fields, required=()):
    if not isinstance(value, dict):
        raise ValueError(f"Provide an object with fields: {', '.join(fields)}")
    error = validate_arguments(value, {"properties": fields, "required": required, "additionalProperties": False})
    if error:
        raise ValueError(error)


async def resolve_listing(repository, case, ref):
    key = case.resolve(ref) if case else ref
    if not isinstance(key, str) or not key.strip() or key.startswith("#"):
        raise ValueError(f"Provide a valid listing ID or display reference: {list(case.last_search_refs) if case else []}")
    if case and key in case.external_listings:
        return RentalListing.from_dict(case.external_listings[key])
    rows = await repository.search(ListingSearchRequest(listing_ids=(key,)))
    for item in rows:
        if item.listing_id == key:
            return item
    raise ValueError(f"Unknown listing ID. Valid display references: {list(case.last_search_refs) if case else []}")


def build_case_tools(repository, store: RentalCaseStore, projection):
    def owner(ctx):
        return projection.scope(ctx.user_id, ctx.session_id)

    async def search(args, ctx):
        case = await store.active(owner(ctx), ctx.session_id)
        limit = args.get("limit", 5)
        if not 1 <= limit <= 10:
            raise ValueError("limit must be 1..10")
        fields = {key: value for key, value in args.items() if key in SEARCH_FIELDS}
        req = ListingSearchRequest.from_arguments(fields)
        for lower, upper in ((req.min_rent, req.max_rent), (req.area_min, req.area_max)):
            if (any(not isfinite(v) or v < 0 for v in (lower, upper) if v is not None)
                    or lower is not None and upper is not None and lower > upper):
                raise ValueError("Invalid numeric range")
        if req.bedrooms is not None and req.bedrooms < 0 or any(
            not isinstance(tag, str) or not tag.strip() for tag in args.get("tags", ())
        ):
            raise ValueError("Bedrooms must be nonnegative and tags must be nonempty strings")
        external = [RentalListing.from_dict(row) for row in (case.external_listings.values() if case else ())]
        excluded = case.excluded if case and not args.get("include_excluded") else {}
        async def matches(request):
            rows = await repository.search(replace(request, tags=()))
            return list({row.listing_id: row for row in (*rows, *external)
                         if row.listing_id not in excluded and _matches(row, replace(request, tags=()))}.values())
        rows = await matches(req)
        tags = set(req.tags)
        hard = len(set(fields) - {"tags"})
        def score(row):
            return (hard + len(tags.intersection(row.tags))) / max(1, hard + len(tags))
        sort = args.get("sort_by", "match_score")
        def key(row):
            if sort == "area_desc":
                return row.area_sqm is None, -(row.area_sqm or 0), row.listing_id
            if sort in {"price_asc", "price_desc"}:
                return row.monthly_rent is None, (row.monthly_rent or 0) * (-1 if sort == "price_desc" else 1), row.listing_id
            return -score(row), row.monthly_rent if row.monthly_rent is not None else float("inf"), row.listing_id
        selected = sorted(rows, key=key)[:limit]
        refs = {f"#{i}": row.listing_id for i, row in enumerate(selected, 1)}
        facts, inventory = {}, None
        if not rows:
            for field in ("max_rent", "min_rent", "district", "rent_type", "bedrooms", "area_min", "area_max", "near_metro"):
                if getattr(req, field) is None:
                    continue
                relaxed = await matches(replace(req, **{field: None}))
                facts[f"matches_without_{field}"] = len(relaxed)
                if field == "max_rent":
                    facts["min_available_rent_under_other_filters"] = min(
                        (item.monthly_rent for item in relaxed if item.monthly_rent is not None), default=None)
            if req.city:
                available = await matches(ListingSearchRequest(city=req.city))
                prices = [item.monthly_rent for item in available if item.monthly_rent is not None]
                inventory = {"city": req.city, "total_listings": len(available),
                             "districts": sorted({item.district for item in available if item.district}),
                             "min_monthly_rent": min(prices, default=None), "max_monthly_rent": max(prices, default=None),
                             "rent_type_distribution": dict(Counter(item.rent_type for item in available if item.rent_type))}
        else:
            new_case = case is None
            case = case or RentalCase(owner(ctx), "Current search")
            case.last_search_refs = refs
            await store.save(case)
            if new_case:
                await store.activate(owner(ctx), ctx.session_id, case.case_id)
            await projection.refresh(ctx.user_id, ctx.session_id)
        output = []
        for ref, row in zip(refs, selected):
            data = row.to_dict()
            output.append({**data, "ref": ref, "match_score": score(row),
                           "missing_fields": [name for name, value in data.items() if value in (None, "", [])]})
        return {"listings": output, "total_matches": len(rows), "relaxation_facts": facts,
                "city_inventory_summary": inventory}

    async def manage(args, ctx):
        user, session, action = owner(ctx), ctx.session_id, args["action"]
        case = await store.active(user, session)
        if action == "create_case":
            title = args.get("title", "").strip()
            if not title:
                raise ValueError("title is required")
            case = RentalCase(user, title)
        elif action == "switch_case":
            if not args.get("case_id", "").strip():
                raise ValueError("case_id is required for switch_case")
            await store.activate(user, session, args["case_id"])
            await projection.refresh(ctx.user_id, session)
            return {"case": (await store.active(user, session)).dump()}
        elif case is None:
            raise ValueError("Create or switch to an active case first")
        external_id = None
        if action in {"create_case", "update_constraints"}:
            fields = args.get("constraints", {})
            if action == "update_constraints" and "constraints" not in args:
                raise ValueError("constraints is required for update_constraints")
            _validate_record(fields, CONSTRAINT_FIELDS)
            ListingSearchRequest.from_arguments({k: v for k, v in fields.items() if k != "notes"})
            case.constraints.update(fields)
        elif action == "add_external_listing":
            data = args.get("external_listing")
            _validate_record(data, EXTERNAL_FIELDS, ("title",))
            if not data["title"].strip():
                raise ValueError("external_listing.title is required")
            external_id = f"ext-{uuid4().hex}"
            item = RentalListing.from_dict({**data, "listing_id": external_id, "source_type": "user_provided", "demo_only": False})
            case.external_listings[external_id] = item.to_dict()
        elif action == "archive_case":
            case.status = "archived"
        elif action == "clear_selection":
            case.selected_listing_id = None
        else:
            key = (await resolve_listing(repository, case, args.get("listing_ref"))).listing_id
            if action == "favorite" and key not in case.favorites:
                case.favorites.append(key)
            elif action == "remove_favorite" and key in case.favorites:
                case.favorites.remove(key)
            elif action == "exclude":
                if not args.get("reason", "").strip():
                    raise ValueError("reason is required")
                case.excluded[key] = args["reason"]
                if case.selected_listing_id == key:
                    case.selected_listing_id = None
            elif action == "undo_exclude":
                case.excluded.pop(key, None)
            elif action == "select":
                if key in case.excluded:
                    raise ValueError("Undo exclusion before selecting")
                case.selected_listing_id = key
        await store.save(case)
        if action == "create_case":
            await store.activate(user, session, case.case_id)
        await projection.refresh(ctx.user_id, session)
        return {"listing_id": external_id} if external_id else {"case": case.dump()}

    async def calculate(args, ctx):
        case = await store.active(owner(ctx), ctx.session_id)
        async def compute(item):
            ref = item.get("listing_ref")
            listing = await resolve_listing(repository, case, ref) if ref else None
            return verify_numbers(item, listing.monthly_rent if listing else None)
        result = await compute(args)
        if "compare_items" in args:
            items = args["compare_items"]
            if len(items) > 10 or any(not isinstance(item, dict) or item.keys() - comparison_fields.keys() for item in items):
                raise ValueError("compare_items must contain up to ten objects")
            top_level = {key: value for key, value in args.items() if key in number_fields}
            if top_level:
                items = [top_level, *items]
            compared = [{"index": index, "listing_ref": item.get("listing_ref"),
                         **({"label": item["label"]} if "label" in item else {}), **await compute(item)}
                        for index, item in enumerate(items)]
            result["comparison_ranking"] = sorted(
                (item for item in compared if item["cost_breakdown"]["tco_complete"]),
                key=lambda item: (item["cost_breakdown"]["monthly_tco"], item["index"]))
            result["incomplete_items"] = [item for item in compared if not item["cost_breakdown"]["tco_complete"]]
        return result

    # Refreshing display references leaves the Runtime decision fingerprint intact.
    number_fields = {**dict.fromkeys(AMOUNTS, _schema("number")),
                     **dict.fromkeys(("lease_start", "lease_end"), _schema("string")),
                     "listing_ref": _schema("string", description="Existing listing ID or #N only. "
                                            "Use compare_items[].label for custom names.")}
    comparison_fields = {**number_fields, "label": _schema("string", description="Display name only. No listing lookup.")}
    return (
        _tool("search_listings", ("Find matching listings and save the latest display references. Use filter fields only for "
                                 "non-negotiable constraints. Put soft preferences in tags or compare them in the results."), search, {
            **SEARCH_FIELDS, "limit": _schema("integer", minimum=1, maximum=10, default=5),
            "sort_by": _schema("string", enum=list(SORTS), default=SORTS[0]), "include_excluded": _schema("boolean")}),
        _tool("manage_rental_case", "Manage the user's current case and listing decisions.", manage, {
            "action": _schema("string", enum=list(ACTIONS)),
            **dict.fromkeys(("case_id", "title", "listing_ref", "reason"), _schema("string")),
            "constraints": _schema("object", properties=CONSTRAINT_FIELDS, required=[], additionalProperties=False),
            "external_listing": _schema("object", properties=EXTERNAL_FIELDS, required=["title"], additionalProperties=False)}, ("action",), "write"),
        _tool("verify_rental_numbers", ("Calculate cash, total monthly cost and date consistency. For comparison, put all plans in "
               "compare_items. A top-level plan, if provided, is included first in the comparison."),
              calculate, {**number_fields, "compare_items": _schema("array", items=_schema(
                  "object", properties=comparison_fields, additionalProperties=False))}),
    )
