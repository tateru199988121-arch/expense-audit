"""Categorize validated claims and atomically publish the JSONL output."""

import os
import stat
import tempfile
from concurrent.futures import ThreadPoolExecutor

from expense.cache import ResultCache, cache_key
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
    validation.close()
    llm = make_llm(os.environ)
    if os.environ.get("EXPENSE_LLM") == "mock":
        paths.append(os.environ["EXPENSE_MOCK_FILE"])
    target = options["out"]
    temporary, mode = _prepare_output(target, paths)
    try:
        cache = ResultCache(options.get("cache-dir"))

        def process(claim):
            key = cache_key(llm.model_name, claim)
            cached = cache.get(key, claim.claim_id)
            if cached is not None:
                return cached, 0
            row = categorize_claim(claim, llm)
            cache.put(key, row)
            return row, row["attempts"]

        claims = sorted(validation.effective, key=lambda claim: claim.claim_id)
        workers = options.get("workers", 1)
        if workers == 1:
            results = [process(claim) for claim in claims]
        else:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                results = list(executor.map(process, claims))
        rows = [row for row, calls in results]
        llm_calls = sum(calls for row, calls in results)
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
        "llm_calls": llm_calls,
    }, 5 if fallback else 0
