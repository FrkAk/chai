"""Evidence records and limits shared by the job fields."""

from decimal import Decimal
from math import inf

from ...common import encode


def provider_fact(name, value, field, given):
    """Keep the original provider value alongside its interpretation."""
    return {
        "fact": name,
        "value": value,
        "origin": "provider",
        "field": field,
        "span": None,
        "excerpt": given if isinstance(given, str) else encode(given),
        "negated": False,
        "disputed": False,
    }


def unique(items):
    """Keep each field value once, in source order."""
    seen, result = set(), []
    for item in items:
        key = (item["fact"], item["field"], encode(item["value"]))
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def text_fact(name, value, field, text, start, end):
    """Quote a field at its original character offsets, before any normalization."""
    return {
        "fact": name,
        "value": value,
        "origin": "text",
        "field": field,
        "span": [start, end],
        "excerpt": text[start:end],
        "negated": False,
        "disputed": False,
    }


def salary_value(low, high, currency, period):
    """Keep open bounds and annualize monthly pay without assuming hours worked."""
    if not period or (low is None and high is None):
        return None
    if currency is not None and (
        not isinstance(currency, str)
        or len(currency) != 3
        or not currency.isascii()
        or not currency.isalpha()
    ):
        return None
    # Keep both the stated and annual amounts within JavaScript's safe integer range.
    most = (2**53 - 1) // (12 if period == "month" else 1)
    annual = []
    for amount in (low, high):
        if amount is not None and (type(amount) not in (int, float) or not 0 < amount <= most):
            return None
        if period == "month" and amount is not None:
            # Keep the decimal rate exact through JSON, including fractional cents.
            exact = Decimal(str(amount)) * 12
            yearly = int(exact) if isinstance(amount, int) else float(exact)
            if Decimal(str(yearly)) != exact:
                return None
        else:
            yearly = None if period == "hour" else amount
        annual.append(yearly)
    if low is not None and high is not None and low > high:
        return None

    return {
        "min": low,
        "max": high,
        "currency": currency.upper() if currency else None,
        "period": period,
        "annual_min": annual[0],
        "annual_max": annual[1],
    }


def _interval(value):
    """Compare only like currencies and time bases, with missing ends unbounded."""
    hourly = value["period"] == "hour"
    prefix = "" if hourly else "annual_"
    group = value["currency"], hourly
    return group, value[prefix + "min"] or 0, value[prefix + "max"] or inf


def resolve_salaries(items):
    """Mark incompatible salary components from the same provider."""
    extrema = {}
    salaries = [item for item in items if item["fact"] == "salary" and item["value"]["currency"]]
    for item in salaries:
        group, low, high = _interval(item["value"])
        floor, ceiling = extrema.get(group, (0, inf))
        extrema[group] = max(floor, low), min(ceiling, high)
    for item in salaries:
        group, low, high = _interval(item["value"])
        floor, ceiling = extrema[group]
        item["disputed"] = high < floor or low > ceiling
