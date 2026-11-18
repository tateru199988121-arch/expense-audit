"""Single-record and cross-file validation, followed by streaming deduplication."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import blake2b
from sys import intern
from typing import Optional
from zoneinfo import ZoneInfo

from expense.employees import Employee, EmployeesResult
from expense.formats import AMOUNT, CLAIM_ID, CURRENCY, EMPLOYEE_ID, parse_date, parse_timestamp
from expense.text import id_norm, t_norm


FIELDS = ("claim_id", "rev", "employee_id", "spent_on", "submitted_at", "amount",
          "currency", "description", "receipt_no")
_ERROR_ORDER = ("INVALID_JSON", "MISSING_FIELD", "TYPE_ERROR", "INVALID_FORMAT",
                "LENGTH_OUT_OF_RANGE", "OUT_OF_RANGE", "UNKNOWN_EMPLOYEE",
                "INACTIVE_EMPLOYEE", "NO_RATE", "SUBMITTED_BEFORE_SPENT", "SUPERSEDED",
                "DUPLICATE_REVISION", "REVISION_CONFLICT", "DUPLICATE_RECEIPT")
_ID_FIELDS = {"claim_id", "employee_id", "currency", "receipt_no"}
_PATTERNS = {"claim_id": CLAIM_ID, "employee_id": EMPLOYEE_ID,
             "amount": AMOUNT, "currency": CURRENCY}


@dataclass
class Claim:
    __slots__ = FIELDS + ("employee", "rate", "amount_text", "submitted_at_text", "line")

    claim_id: str
    rev: int
    employee_id: str
    spent_on: date
    submitted_at: datetime
    amount: Decimal
    currency: str
    description: str
    receipt_no: Optional[str]
    employee: Employee
    rate: Decimal
    amount_text: str
    submitted_at_text: str
    line: int

    def content_key(self):
        return tuple(getattr(self, field) for field in FIELDS)

    def content_digest(self):
        # Decimal repr preserves trailing zeroes, although equality does not.
        # Timestamp offsets likewise must not distinguish the same instant.
        key = list(self.content_key())
        key[4] = self.submitted_at.astimezone(timezone.utc).isoformat()
        key[5] = str(self.amount.normalize())
        return blake2b(repr(tuple(key)).encode("utf-8"), digest_size=16).digest()


def _error_key(error):
    code, _, field = error.partition(":")
    return _ERROR_ORDER.index(code), FIELDS.index(field) if field else -1


def reported_claim_id(obj):
    value = obj.get("claim_id")
    return id_norm(value) if isinstance(value, str) else value


def check_claim(obj, employees, rates):
    """Return (Claim or None, ordered errors); do not perform batch deduplication.

    employees accepts either EmployeesResult or its usable employee dictionary.
    rates is a RatesResult providing lookup(currency, date).
    """
    if not isinstance(obj, dict):
        return None, ["INVALID_JSON"]
    values = {}
    errors = []
    for field in FIELDS:
        if field == "receipt_no" and obj.get(field) is None:
            values[field] = None
            continue
        if field not in obj:
            errors.append("MISSING_FIELD:" + field)
            continue
        value = obj[field]
        if (field == "rev" and type(value) is not int) or (field != "rev" and not isinstance(value, str)):
            errors.append("TYPE_ERROR:" + field)
            continue
        if field == "rev":
            values[field] = value
            if not 1 <= value <= 999:
                errors.append("OUT_OF_RANGE:" + field)
            continue
        value = id_norm(value) if field in _ID_FIELDS else t_norm(value)
        values[field] = value
        if field in _PATTERNS and not _PATTERNS[field].fullmatch(value):
            errors.append("INVALID_FORMAT:" + field)
        elif field == "spent_on":
            values[field] = parse_date(value)
            if values[field] is None:
                errors.append("INVALID_FORMAT:" + field)
        elif field == "submitted_at":
            values["submitted_at_text"] = value
            values[field] = parse_timestamp(value)
            if values[field] is None:
                errors.append("INVALID_FORMAT:" + field)
        elif field in ("description", "receipt_no"):
            maximum = 200 if field == "description" else 40
            if not 1 <= len(value) <= maximum:
                errors.append("LENGTH_OUT_OF_RANGE:" + field)
        elif field == "amount":
            values["amount_text"] = value
            values[field] = Decimal(value)
            if not 0 < values[field] <= 1000000:
                errors.append("OUT_OF_RANGE:" + field)
    if errors:
        return None, sorted(errors, key=_error_key)

    employee_map = employees.employees if isinstance(employees, EmployeesResult) else employees
    employee = employee_map.get(values["employee_id"])
    if employee is None:
        errors.append("UNKNOWN_EMPLOYEE")
    elif not employee.active:
        errors.append("INACTIVE_EMPLOYEE")
    rate = rates.lookup(values["currency"], values["spent_on"])
    if rate is None:
        errors.append("NO_RATE")
    if employee is not None:
        try:
            local_date = values["submitted_at"].astimezone(ZoneInfo(employee.tz)).date()
        except OverflowError:
            # The spec treats an unrepresentable local date as no earlier
            # than spent_on, including either calendar boundary.
            local_date = values["spent_on"]
        if local_date < values["spent_on"]:
            errors.append("SUBMITTED_BEFORE_SPENT")
    if errors:
        return None, errors
    return Claim(employee=employee, rate=rate, line=0, **values), []


class Group:
    """Keep one full claim and compact peers at the current highest revision."""

    __slots__ = ("rev", "first", "digest", "members")

    def __init__(self, claim):
        self.rev = claim.rev
        self.first = claim
        self.digest = None
        self.members = []


class ClaimGroups:
    def __init__(self):
        self.groups = {}
        self.rejected = []

    def _reject_group(self, group, code):
        claim = group.first
        self.rejected.append((claim.line, claim.claim_id, code))
        # Release each digest as its rejection is added, avoiding two full
        # representations of a large same-revision group at finalization.
        while group.members:
            line, _ = group.members.pop()
            self.rejected.append((line, claim.claim_id, code))

    def add(self, claim):
        claim.claim_id = intern(claim.claim_id)
        group = self.groups.get(claim.claim_id)
        if group is None:
            self.groups[claim.claim_id] = Group(claim)
        elif claim.rev > group.rev:
            self._reject_group(group, "SUPERSEDED")
            self.groups[claim.claim_id] = Group(claim)
        elif claim.rev < group.rev:
            self.rejected.append((claim.line, claim.claim_id, "SUPERSEDED"))
        else:
            if group.digest is None:
                group.digest = group.first.content_digest()
            group.members.append((claim.line, claim.content_digest()))

    def finish(self):
        """Consume the groups and return winners and compact rejection tuples."""
        winners = []
        while self.groups:
            _, group = self.groups.popitem()
            if any(digest != group.digest for _, digest in group.members):
                self._reject_group(group, "REVISION_CONFLICT")
            else:
                winners.append(group.first)
                while group.members:
                    line, _ = group.members.pop()
                    self.rejected.append((line, group.first.claim_id, "DUPLICATE_REVISION"))
        effective = []
        receipts = set()
        for claim in sorted(winners, key=lambda claim: claim.line):
            key = (claim.employee_id, claim.receipt_no)
            if claim.receipt_no is not None and key in receipts:
                self.rejected.append((claim.line, claim.claim_id, "DUPLICATE_RECEIPT"))
            else:
                effective.append(claim)
                if claim.receipt_no is not None:
                    receipts.add(key)
        self.rejected.sort(key=lambda item: item[0])
        return effective, self.rejected


def deduplicate(claims):
    """Compatibility helper; production loading feeds ClaimGroups directly."""
    groups = ClaimGroups()
    for claim in sorted(claims, key=lambda claim: claim.line):
        groups.add(claim)
    effective, rejected = groups.finish()
    return effective, [{"line": line, "claim_id": claim_id, "errors": [code]}
                       for line, claim_id, code in rejected]
