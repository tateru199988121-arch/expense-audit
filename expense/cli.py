"""入口：只解析參數、組物件、呼叫核心。"""

import sys

from expense.args import parse_args
from expense.audit import run_audit
from expense.categorize_cmd import run_categorize
from expense.commands import load_all
from expense.errors import ExpenseError
from expense.jsonout import dumps
from expense.server import run_serve


def _report_error(code, message):
    # An exception or path can contain line breaks; keep the final error one line.
    message = str(message).replace("\r", " ").replace("\n", " ") or "unspecified error"
    print("ERROR {}: {}".format(code, message), file=sys.stderr)


def main(argv):
    try:
        command, options = parse_args(argv)
        if command == "serve":
            return run_serve(options)
        elif command == "categorize":
            summary, exit_code = run_categorize(options)
        elif command == "audit":
            summary, exit_code = run_audit(options)
        elif command == "validate":
            result = load_all(options["expenses"], options["employees"], options["rates"])
            try:
                result.write_summary(sys.stdout.buffer)
                return result.exit_code
            finally:
                result.close()
        else:
            raise ExpenseError("INTERNAL", 1, "not implemented")
        output = (dumps(summary) + "\n").encode("utf-8")
        sys.stdout.buffer.write(output)
        return exit_code
    except ExpenseError as exc:
        _report_error(exc.code, exc.message)
        return exc.exit_code
    except Exception as exc:
        _report_error("INTERNAL", str(exc))
        return 1
