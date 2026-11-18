"""Usable exchange rates and lookup by effective date."""

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Dict, List, Tuple

from expense.formats import CURRENCY, RATE_VALUE, parse_date
from expense.text import id_norm, t_norm


HEADER = "currency,effective_date,twd_per_unit"


@dataclass
class RatesResult:
    rates: Dict[str, List[Tuple[date, Decimal]]]
    rows: int
    rejected: List[dict]

    def lookup(self, currency, spent_on):
        if currency == "TWD":
            return Decimal(1)
        entries = self.rates.get(currency, [])
        # Entries are unique by date; binary search only their date component.
        index = bisect_right(entries, (spent_on, Decimal("Infinity"))) - 1
        return entries[index][1] if index >= 0 else None

    def summary(self):
        return {"rows": self.rows, "usable": sum(len(items) for items in self.rates.values()),
                "rejected": self.rejected}


def validate_rates(rows):
    candidates = []
    counts = Counter()
    for number, fields in rows:
        if len(fields) != 3:
            candidates.append((number, None, None, None, ["RATE_BAD_ROW"]))
            continue
        currency = id_norm(fields[0])
        effective_date = parse_date(t_norm(fields[1]))
        value = t_norm(fields[2])
        errors = []
        currency_valid = bool(CURRENCY.fullmatch(currency)) and currency != "TWD"
        if not currency_valid:
            errors.append("RATE_INVALID_CURRENCY")
        if effective_date is None:
            errors.append("RATE_INVALID_DATE")
        rate = Decimal(value) if RATE_VALUE.fullmatch(value) else None
        if rate is None or rate == 0:
            errors.append("RATE_INVALID_VALUE")
        if currency_valid and effective_date is not None:
            counts[(currency, effective_date)] += 1
        candidates.append((number, currency, effective_date, rate, errors))
    rates = {}
    rejected = []
    for number, currency, effective_date, rate, errors in candidates:
        if counts[(currency, effective_date)] > 1:
            errors.append("RATE_DUPLICATE")
        if errors:
            rejected.append({"row": number, "errors": errors})
        else:
            rates.setdefault(currency, []).append((effective_date, rate))
    for entries in rates.values():
        entries.sort()
    return RatesResult(rates, len(candidates), rejected)
