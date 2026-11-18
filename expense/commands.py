"""Load reusable validated data and build the validate command's report."""

from dataclasses import dataclass
from tempfile import TemporaryFile
from typing import List

from expense.claims import Claim, ClaimGroups, check_claim, reported_claim_id
from expense.employees import HEADER as EMPLOYEE_HEADER, EmployeesResult, validate_employees
from expense.jsonout import dumps
from expense.jsonparse import JSONParseError, parse_strict
from expense.rates import HEADER as RATE_HEADER, RatesResult, validate_rates
from expense.readers import binary_lines, open_input, read_csv
from expense.text import is_blank


class Rejections:
    """Spool ordered validation errors; retain only compact batch errors in RAM."""

    def __init__(self):
        self.stream = TemporaryFile(mode="w+b")
        self.count = 0
        self.batch = []

    def __len__(self):
        return self.count + len(self.batch)

    def add(self, line, claim_id, errors):
        row = {"line": line, "claim_id": claim_id, "errors": errors}
        self.stream.write(str(line).encode("ascii") + b"\t" + dumps(row).encode("utf-8") + b"\n")
        self.count += 1

    def serialized(self):
        """Merge both ordered sources without decoding their JSON again."""
        self.stream.seek(0)
        pending = self.stream.readline()
        for line, claim_id, code in self.batch:
            while pending:
                number, payload = pending.split(b"\t", 1)
                if int(number) > line:
                    break
                yield payload[:-1]
                pending = self.stream.readline()
            yield dumps({"line": line, "claim_id": claim_id, "errors": [code]}).encode("utf-8")
        while pending:
            yield pending.split(b"\t", 1)[1][:-1]
            pending = self.stream.readline()

    def close(self):
        self.stream.close()
        # Categorize/audit only need the count after validation.
        self.count += len(self.batch)
        self.batch.clear()


@dataclass
class ValidationResult:
    effective: List[Claim]
    rejected: Rejections
    total_lines: int
    blank_lines: int
    employees: EmployeesResult
    rates: RatesResult

    @property
    def records(self):
        return self.total_lines - self.blank_lines

    @property
    def exit_code(self):
        return 3 if self.rejected or self.employees.rejected or self.rates.rejected else 0

    def write_summary(self, stream):
        """Write the exact G4 bytes, keeping the rejected array streaming."""
        prefix = ('{"expenses":{"total_lines":%d,"blank_lines":%d,'
                  '"records":%d,"effective":%d,"rejected":[')
        stream.write((prefix % (self.total_lines, self.blank_lines, self.records,
                                len(self.effective))).encode("ascii"))
        separator = b""
        for payload in self.rejected.serialized():
            stream.write(separator)
            stream.write(payload)
            separator = b","
        stream.write(b']},"employees":')
        stream.write(dumps(self.employees.summary()).encode("utf-8"))
        stream.write(b',"rates":')
        stream.write(dumps(self.rates.summary()).encode("utf-8"))
        stream.write(b"}\n")

    def close(self):
        self.rejected.close()


def load_all(expenses_path, employees_path, rates_path, *, preflight=None):
    """Preflight input files in spec order, then run all validation stages.

    Keep expenses open while checking both CSVs so no expense content needs to
    be buffered or reparsed. Each expense line is independently decoded.
    An optional preflight checks command-specific inputs after the CSVs and
    before any record validation.
    """
    with open_input(expenses_path) as stream:
        employee_rows = read_csv(employees_path, EMPLOYEE_HEADER)
        rate_rows = read_csv(rates_path, RATE_HEADER)
        if preflight is not None:
            preflight()
        employees = validate_employees(employee_rows)
        rates = validate_rates(rate_rows)
        groups = ClaimGroups()
        rejected = Rejections()
        total_lines = 0
        blank_lines = 0
        try:
            for number, raw in binary_lines(stream):
                total_lines = number
                try:
                    line = raw.decode("utf-8", errors="strict")
                    if is_blank(line):
                        blank_lines += 1
                        continue
                    obj = parse_strict(line)
                    if not isinstance(obj, dict):
                        raise JSONParseError("expected an object")
                except (UnicodeError, JSONParseError):
                    rejected.add(number, None, ["INVALID_JSON"])
                    continue
                claim, errors = check_claim(obj, employees, rates)
                if errors:
                    rejected.add(number, reported_claim_id(obj), errors)
                else:
                    claim.line = number
                    groups.add(claim)
            effective, rejected.batch = groups.finish()
        except BaseException:
            rejected.close()
            raise
    return ValidationResult(effective, rejected, total_lines, blank_lines, employees, rates)
