"""Categorize validated claims and atomically publish the JSONL output."""

import os
import stat
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

from expense.cache import ResultCache, cache_key
from expense.classify import categorize_claim
from expense.commands import load_all
from expense.errors import ExpenseError
from expense.jsonout import dumps
from expense.llm import make_llm


DEFAULT_OUTPUT_MODE = 0o644


def _prepare_output(path, inputs, default_mode=DEFAULT_OUTPUT_MODE):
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
            mode = default_mode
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
    log_path = options.get("log")
    metrics_records = []
    metrics_lock = threading.Lock()

    def record_metric(entry):
        with metrics_lock:
            metrics_records.append(entry)

    try:
        cache = ResultCache(options.get("cache-dir"))

        def process(claim):
            key = cache_key(llm.model_name, claim)
            cached = cache.get(key, claim.claim_id, claim.description)
            if cached is not None:
                return cached, 0
            row = categorize_claim(
                claim,
                llm,
                metrics_callback=record_metric if log_path else None,
            )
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
            if log_path:
                with open(log_path, "w", encoding="utf-8", newline="\n") as log_stream:
                    for entry in metrics_records:
                        log_stream.write(dumps(entry) + "\n")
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
