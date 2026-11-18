"""Errors that can be reported at the command-line boundary."""


class ExpenseError(Exception):
    def __init__(self, code, exit_code, message):
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code
        self.message = message
