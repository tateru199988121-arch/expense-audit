"""Best-effort cache of successful classifications, published atomically."""

import hashlib
import os
import tempfile

from expense.classify import check_response, compute_needs_review
from expense.jsonout import dumps
from expense.jsonparse import parse_strict
from expense.logging_utils import get_logger

_LOGGER = get_logger("expense.cache")


_FIELDS = ("category", "merchant", "confidence", "attempts", "failures")


def cache_key(model_name, claim):
    values = [model_name, claim.claim_id, claim.rev, claim.description,
              claim.amount_text, claim.currency]
    return hashlib.sha256(dumps(values).encode("utf-8")).hexdigest()


class ResultCache:
    def __init__(self, directory):
        self.directory = None
        if directory is not None:
            try:
                os.makedirs(directory, exist_ok=True)
            except (OSError, ValueError):
                _LOGGER.warning(
                    "cannot create cache directory; cache disabled",
                    extra={"event": "cache_disabled", "directory": str(directory)},
                )
            else:
                self.directory = directory

    def get(self, key, claim_id, description):
        if self.directory is None:
            return None
        try:
            with open(os.path.join(self.directory, key + ".json"), "rb") as stream:
                value = parse_strict(stream.read())
            if not isinstance(value, dict) or set(value) != set(_FIELDS):
                return None
            result = {name: value[name] for name in ("category", "merchant", "confidence")}
            checked, failure = check_response(dumps(result))
            if failure is not None or checked != result:
                return None
            attempts, failures = value["attempts"], value["failures"]
            if (type(attempts) is not int or not 1 <= attempts <= 3
                    or not isinstance(failures, list) or len(failures) != attempts - 1
                    or any(not isinstance(item, str) for item in failures)):
                return None
        except (OSError, ValueError, RecursionError):
            return None
        return {
            "claim_id": claim_id,
            "category": value["category"],
            "merchant": value["merchant"],
            "confidence": value["confidence"],
            "needs_review": compute_needs_review(
                value["confidence"], description, value["merchant"], value["category"]
            ),
            "source": "llm",
            "attempts": attempts,
            "failures": failures,
        }

    def put(self, key, row):
        if self.directory is None or row["source"] != "llm":
            return
        temporary = None
        try:
            descriptor, temporary = tempfile.mkstemp(dir=self.directory, prefix=".expense-")
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(dumps({name: row[name] for name in _FIELDS}))
            os.replace(temporary, os.path.join(self.directory, key + ".json"))
        except (OSError, ValueError):
            _LOGGER.warning(
                "cannot write cache entry; continuing without it",
                extra={"event": "cache_write_failed"},
            )
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
