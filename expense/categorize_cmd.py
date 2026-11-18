"""Categorize validated claims and atomically publish the JSONL output."""

import os
import stat
import tempfile

from expense.classify import categorize_claim
from expense.commands import load_all
from expense.errors import ExpenseError
from expense.jsonout import dumps
from expense.llm import make_llm


def _prepare_output(path, inputs):
    """Preflight without touching the target; reserve a sibling temporary file."""
    parent = os.path.dirname(os.path.abspath(path))
    try:
        if os.path.isdir(path) or not os.path.isdir(parent):
            raise OSError("output or parent is not a writable file location")
        if os.path.exists(path):
            if not os.access(path, os.W_OK):
                raise OSError("output is not writable")
            for source in inputs:
                if os.path.samefile(path, source):
                    raise OSError("output is also an input file")
            mode = stat.S_IMODE(os.stat(path).st_mode)
        else:
            mask = os.umask(0)
            os.umask(mask)
            mode = 0o666 & ~mask
        descriptor, temporary = tempfile.mkstemp(dir=parent)
        os.close(descriptor)
        return temporary, mode
    except (OSError, ValueError) as exc:
        raise ExpenseError("OUTPUT_UNWRITABLE", 1, "cannot write output: {}".format(path)) from exc


def run_categorize(options):
    paths = [options[key] for key in ("expenses", "employees", "rates")]
    validation = load_all(*paths)
    llm = make_llm(os.environ)
    if os.environ.get("EXPENSE_LLM") == "mock":
        paths.append(os.environ["EXPENSE_MOCK_FILE"])
    target = options["out"]
    temporary, mode = _prepare_output(target, paths)
    try:
        rows = [categorize_claim(claim, llm)
                for claim in sorted(validation.effective, key=lambda claim: claim.claim_id)]
        try:
            with open(temporary, "w", encoding="utf-8", newline="\n") as stream:
                for row in rows:
                    stream.write(dumps(row) + "\n")
            os.chmod(temporary, mode)
            os.replace(temporary, target)
        except (OSError, ValueError) as exc:
            raise ExpenseError("OUTPUT_UNWRITABLE", 1, "cannot write output: {}".format(target)) from exc
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    fallback = sum(row["source"] == "fallback" for row in rows)
    return {
        "effective": len(rows),
        "rejected": len(validation.rejected),
        "llm": len(rows) - fallback,
        "fallback": fallback,
        "needs_review": sum(row["needs_review"] for row in rows),
        "llm_calls": sum(row["attempts"] for row in rows),
    }, 5 if fallback else 0
