from rentalmind.domain.rental.models import RentalListing


def test_listing_model_normalizes_legacy_rentalmind_field_names() -> None:
    listing = RentalListing.from_dict(
        {
            "listing_id": "legacy-1",
            "title": "legacy",
            "city": "上海",
            "district": "浦东",
            "rent_monthly": 5000,
            "area_m2": 60,
            "bedrooms": 1,
            "rent_type": "whole",
            "source_type": "demo_fixture",
            "is_live": False,
            "demo_only": True,
        }
    )

    assert listing.monthly_rent == 5000
    assert listing.area_sqm == 60
    assert listing.rent_type == "whole"
