"""Deterministic calculations from explicit numeric and date inputs."""

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

AMOUNTS = ("baseline_monthly_rent", "contract_monthly_rent", "deposit_amount",
           "deposit_months", "payment_months", "agency_fee", "monthly_service_fee",
           "monthly_utility_estimate", "amortization_months")


def _num(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("Expected a number")
    result = Decimal(str(value))
    if not result.is_finite() or not 0 <= result <= 10**12:
        raise ValueError("Expected a finite nonnegative number")
    return result


def _money(value):
    return None if value is None else float(value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def verify_numbers(values, recorded=None):
    n = {key: _num(values.get(key)) for key in AMOUNTS}
    start, end = (values.get(key) for key in ("lease_start", "lease_end"))
    days, valid = None, None
    if start or end:
        try:
            dates = [date.fromisoformat(value) if value else None for value in (start, end)]
            if any(value and parsed.isoformat() != value for value, parsed in zip((start, end), dates)):
                raise ValueError("Expected YYYY-MM-DD")
            if all(dates):
                days = (dates[1] - dates[0]).days
                valid = days > 0
        except (ValueError, TypeError):
            valid = False
    term = None
    if valid:
        first, last = dates
        # Lease dates commonly include the last occupied day.
        following = last + timedelta(days=1) if last < date.max else last
        boundary = following if following.day == first.day else last
        calendar_months = 12 * (boundary.year - first.year) + boundary.month - first.month
        term = (Decimal(calendar_months) if boundary.day == first.day and calendar_months > 0
                else Decimal(days) / Decimal("30.4375"))
    months = n["amortization_months"]
    if months == 0:
        raise ValueError("Amortization months must be positive")
    basis = "explicit" if months is not None else "lease_term" if term else "default_12"
    months = months or term or Decimal(12)
    rent, stated, agency = (n[key] for key in ("contract_monthly_rent", "deposit_amount", "agency_fee"))
    expected = rent * n["deposit_months"] if rent is not None and n["deposit_months"] is not None else None
    initial = {"first_rent": rent * n["payment_months"] if rent is not None and n["payment_months"] is not None else None,
               "deposit": stated if stated is not None else expected, "agency_fee": agency}
    monthly = {"rent": rent, "service_fee": n["monthly_service_fee"],
               "utilities": n["monthly_utility_estimate"], "amortized_agency_fee": agency / months if agency is not None else None}
    missing = sorted({key for part in (initial, monthly) for key, value in part.items() if value is None})
    baseline = n["baseline_monthly_rent"]
    recorded = _num(recorded)
    preferred = recorded if recorded is not None else baseline
    conflicts = []
    if preferred is not None and rent is not None and _money(preferred) != _money(rent):
        conflicts.append("rent")
    if recorded is not None and baseline is not None and _money(recorded) != _money(baseline):
        conflicts.append("baseline")
    if expected is not None and stated is not None and _money(expected) != _money(stated):
        conflicts.append("deposit")
    if valid is False:
        conflicts.append("lease_term")
    subtotal = lambda part: _money(sum((value for value in part.values() if value is not None), Decimal(0)))
    complete = None not in monthly.values()
    return {
        "rent_check": {"recorded_listing_quote": _money(recorded), "user_provided_baseline": _money(baseline),
                       "contract_monthly_rent": _money(rent), "conflict": "rent" in conflicts,
                       "difference": _money(rent-preferred) if rent is not None and preferred is not None else None},
        "deposit_check": {"expected": _money(expected), "stated": _money(stated), "conflict": "deposit" in conflicts},
        "cost_breakdown": {"monthly_components": {k: _money(v) for k, v in monthly.items()},
                           "initial_components": {k: _money(v) for k, v in initial.items()},
                           "initial_cash_required": subtotal(initial) if None not in initial.values() else None,
                           "known_initial_cash_subtotal": subtotal(initial), "monthly_tco": subtotal(monthly) if complete else None,
                           "known_monthly_cost_subtotal": subtotal(monthly), "tco_complete": complete,
                           "amortization_months": _money(months), "amortization_basis": basis},
        "lease_term_check": {"valid": valid, "days": days, "approx_months": _money(term),
                             "guidance": "Use valid YYYY-MM-DD dates with lease_end after lease_start." if valid is False else None},
        "conflicts": conflicts, "missing_inputs": missing,
    }
