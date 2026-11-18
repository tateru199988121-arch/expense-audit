"""Read-only file access and the exact physical-line rules from G6/G7."""

from contextlib import contextmanager

from expense.errors import ExpenseError
from expense.text import is_blank


@contextmanager
def open_input(path):
    try:
        stream = open(path, "rb")
    except FileNotFoundError as exc:
        raise ExpenseError("FILE_NOT_FOUND", 1, "input file not found: {}".format(path)) from exc
    except (OSError, ValueError) as exc:
        raise ExpenseError("FILE_UNREADABLE", 1, "cannot read input: {}".format(path)) from exc
    try:
        with stream:
            yield stream
    except OSError as exc:
        raise ExpenseError("FILE_UNREADABLE", 1, "cannot read input: {}".format(path)) from exc


def binary_lines(stream):
    """Yield (line number, bytes), reading expenses one physical line at a time."""
    for number, line in enumerate(stream, 1):
        if number == 1 and line.startswith(b"\xef\xbb\xbf"):
            line = line[3:]
        if line.endswith(b"\n"):
            line = line[:-1]
        if line.endswith(b"\r"):
            line = line[:-1]
        yield number, line


def _csv_fields(line):
    """Parse one CSV line, treating NUL and CR as ordinary field data."""
    fields = []
    index = 0
    while True:
        field = []
        if index < len(line) and line[index] == '"':
            index += 1
            while index < len(line):
                char = line[index]
                index += 1
                if char == '"':
                    if index < len(line) and line[index] == '"':
                        field.append('"')
                        index += 1
                    else:
                        break
                else:
                    field.append(char)
        while index < len(line) and line[index] != ',':
            field.append(line[index])
            index += 1
        fields.append("".join(field))
        if index == len(line):
            return fields
        index += 1


def read_csv(path, header):
    """Check UTF-8 for the entire CSV before checking its literal header."""
    with open_input(path) as stream:
        try:
            content = stream.read().decode("utf-8", errors="strict")
        except UnicodeError as exc:
            raise ExpenseError("FILE_UNREADABLE", 1, "input is not UTF-8: {}".format(path)) from exc
    if content.startswith("\ufeff"):
        content = content[1:]
    lines = content.split("\n") if content else []
    if lines and lines[-1] == "":
        lines.pop()
    lines = [line[:-1] if line.endswith("\r") else line for line in lines]
    if not lines or lines[0] != header:
        raise ExpenseError("BAD_HEADER", 1, "invalid CSV header: {}".format(path))
    return [(number, _csv_fields(line))
            for number, line in enumerate(lines[1:], 2) if not is_blank(line)]
