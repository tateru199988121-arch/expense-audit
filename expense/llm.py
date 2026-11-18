"""Environment-configured LLM clients, with a deterministic offline mock."""

import threading
from typing import Mapping

from expense.errors import ExpenseError
from expense.jsonparse import JSONParseError, parse_strict


class LLMCallError(Exception):
    """A single LLM attempt failed; callers decide whether to retry."""


class MockLLM:
    model_name = "mock"

    def __init__(self, path):
        self.path = path
        try:
            with open(path, "rb") as stream:
                content = stream.read().decode("utf-8", errors="strict")
            if content.startswith("\ufeff"):
                content = content[1:]
            responses = parse_strict(content)
            if not isinstance(responses, dict) or any(
                not isinstance(values, list)
                or any(value is not None and not isinstance(value, str) for value in values)
                for values in responses.values()
            ):
                raise ValueError("expected an object of arrays containing strings or null")
        except (OSError, ValueError, TypeError, JSONParseError) as exc:
            raise ExpenseError("MOCK_INVALID", 1, "invalid mock file: {}".format(path)) from exc
        self._responses = responses
        self._positions = {}
        self._lock = threading.Lock()

    def complete(self, claim_id, system, user) -> str:
        with self._lock:
            if claim_id not in self._responses:
                raise LLMCallError("claim_id is absent from mock")
            position = self._positions.get(claim_id, 0)
            self._positions[claim_id] = position + 1
            values = self._responses[claim_id]
            if position >= len(values) or values[position] is None:
                raise LLMCallError("mock response unavailable")
            return values[position]


class RealLLM:
    def __init__(self, env: Mapping):
        self.model_name = env["LLM_MODEL"]
        self._provider = env.get("LLM_PROVIDER") or "openai"
        self._key = env["LLM_API_KEY"]
        self._base_url = env.get("LLM_BASE_URL") or None
        self._client = None
        self._client_lock = threading.Lock()

    def _get_client(self):
        with self._client_lock:
            if self._client is None:
                options = {"api_key": self._key, "timeout": 30, "max_retries": 0}
                if self._base_url:
                    options["base_url"] = self._base_url
                if self._provider == "openai":
                    from openai import OpenAI
                    self._client = OpenAI(**options)
                elif self._provider == "anthropic":
                    from anthropic import Anthropic
                    self._client = Anthropic(**options)
                else:
                    raise LLMCallError("unsupported LLM_PROVIDER")
            return self._client

    def complete(self, claim_id, system, user) -> str:
        try:
            client = self._get_client()
            if self._provider == "openai":
                response = client.chat.completions.create(
                    model=self.model_name, temperature=0,
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                )
                raw = response.choices[0].message.content
            else:
                response = client.messages.create(
                    model=self.model_name, temperature=0, max_tokens=1024,
                    system=system, messages=[{"role": "user", "content": user}],
                )
                raw = "".join(block.text for block in response.content if block.type == "text")
            if not isinstance(raw, str):
                raise LLMCallError("response has no text")
            return raw
        except Exception as exc:
            raise LLMCallError("LLM call failed") from exc


def make_llm(env: Mapping):
    """Read only the supplied environment; never load a .env file."""
    if env.get("EXPENSE_LLM") == "mock":
        if "EXPENSE_MOCK_FILE" not in env:
            raise ExpenseError("LLM_CONFIG_MISSING", 4, "EXPENSE_MOCK_FILE is required")
        return MockLLM(env["EXPENSE_MOCK_FILE"])
    if not env.get("LLM_API_KEY") or not env.get("LLM_MODEL"):
        raise ExpenseError("LLM_CONFIG_MISSING", 4, "LLM_API_KEY and LLM_MODEL are required")
    return RealLLM(env)
