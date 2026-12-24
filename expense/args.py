"""Strict option/value parsing shared by all four commands."""

import re

from expense.errors import ExpenseError
from expense.text import is_blank


_REQUIRED = {
    "validate": ("expenses", "employees", "rates"),
    "categorize": ("expenses", "employees", "rates", "out"),
    "audit": ("expenses", "employees", "rates", "categories"),
    "serve": ("port", "employees", "rates"),
}
_OPTIONAL = {"validate": (), "categorize": ("cache-dir", "workers", "log"),
             "audit": (), "serve": ("host", "cache-dir")}


def _usage(message):
    raise ExpenseError("USAGE", 2, message)


def parse_args(argv):
    if not argv or argv[0] not in _REQUIRED:
        _usage("expected validate, categorize, audit, or serve")
    command = argv[0]
    allowed = _REQUIRED[command] + _OPTIONAL[command]
    options = {}
    index = 1
    while index < len(argv):
        option = argv[index]
        if not option.startswith("--") or option[2:] not in allowed:
            _usage("unknown option: " + option)
        key = option[2:]
        if key in options:
            _usage("duplicate option: " + option)
        if index + 1 == len(argv):
            _usage("missing value for " + option)
        options[key] = argv[index + 1]
        index += 2
    for key in _REQUIRED[command]:
        if key not in options:
            _usage("missing --" + key)
    for key, maximum in (("workers", 16), ("port", 65535)):
        if key in options:
            value = options[key]
            if re.fullmatch(r"[0-9]+", value) is None:
                _usage("invalid --" + key)
            # Strip zeroes before bounding the length, avoiding int limits.
            digits = value.lstrip("0")
            if not digits or len(digits) > len(str(maximum)) or int(digits) > maximum:
                _usage("--{} must be between 1 and {}".format(key, maximum))
            options[key] = int(digits)
    if command == "serve":
        options.setdefault("host", "127.0.0.1")
        if is_blank(options["host"]):
            _usage("invalid --host")
    return command, options
