"""Environment-configured LLM clients, with a deterministic offline mock."""

from dataclasses import dataclass
import threading
import time
from typing import Dict, Mapping, Optional, Tuple

from expense.errors import ExpenseError
from expense.jsonparse import JSONParseError, parse_strict

SUPPORTED_PROVIDERS = ("openai", "anthropic")

# 每百萬 token 估算單價 (input_usd_per_1m, output_usd_per_1m)，僅供本地成本觀測估算
_MODEL_PRICING_PER_1M: Tuple[Tuple[str, Tuple[float, float]], ...] = (
    ("gpt-4o-mini", (0.15, 0.60)),
    ("gpt-4o", (2.50, 10.00)),
    ("gpt-4.1-mini", (0.40, 1.60)),
    ("gpt-4.1-nano", (0.10, 0.40)),
    ("gpt-4.1", (2.00, 8.00)),
    ("claude-3-5-haiku", (0.80, 4.00)),
    ("claude-haiku", (0.80, 4.00)),
    ("claude-3-5-sonnet", (3.00, 15.00)),
    ("claude-3-7-sonnet", (3.00, 15.00)),
    ("claude-sonnet", (3.00, 15.00)),
    ("claude-opus", (15.00, 75.00)),
)


@dataclass(frozen=True)
class CallMetrics:
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: Optional[float]
    model: str
    provider: str
    status_code: Optional[int] = None
    error_type: Optional[str] = None


def estimate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> Optional[float]:
    """依模型名稱估算本次呼叫美元成本；mock 回 0.0，未知模型回 None。"""
    normalized = model_name.strip().lower()
    if normalized == "mock":
        return 0.0
    if "/" in normalized:
        normalized = normalized.rsplit("/", 1)[-1]
    for prefix, (in_rate, out_rate) in _MODEL_PRICING_PER_1M:
        if normalized.startswith(prefix):
            cost = (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000.0
            return round(cost, 8)
    return None


def _classify_exception(exc: Exception) -> Tuple[bool, Optional[int], str]:
    """區分永久認證錯誤（401/403）與可重試暫時錯誤（429/5xx/連線逾時）。"""
    status_code = getattr(exc, "status_code", None)
    if not isinstance(status_code, int):
        status_code = None
    name = type(exc).__name__
    if status_code in (401, 403) or name in ("AuthenticationError", "PermissionDeniedError"):
        return False, status_code, "auth_error"
    if status_code == 429 or name == "RateLimitError":
        return True, 429, "rate_limit"
    return True, status_code, "transient"


class LLMCallError(Exception):
    """A single LLM attempt failed; callers decide whether to retry."""

    def __init__(
        self,
        message: str = "LLM call failed",
        *,
        retryable: bool = True,
        status_code: Optional[int] = None,
        error_type: str = "transient",
    ):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.error_type = error_type


class MockLLM:
    model_name = "mock"
    provider_name = "mock"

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
            raise ExpenseError("MOCK_INVALID", 1, f"invalid mock file: {path}") from exc
        self._responses = responses
        self._positions: Dict[str, int] = {}
        self._lock = threading.Lock()
        self._local = threading.local()

    @property
    def last_metrics(self) -> Optional[CallMetrics]:
        return getattr(self._local, "metrics", None)

    def complete(self, claim_id, system, user) -> str:
        started = time.perf_counter()
        with self._lock:
            if claim_id not in self._responses:
                self._local.metrics = CallMetrics(
                    input_tokens=0,
                    output_tokens=0,
                    latency_ms=round((time.perf_counter() - started) * 1000.0, 3),
                    cost_usd=0.0,
                    model=self.model_name,
                    provider=self.provider_name,
                    error_type="mock_missing",
                )
                raise LLMCallError("claim_id is absent from mock")
            position = self._positions.get(claim_id, 0)
            self._positions[claim_id] = position + 1
            values = self._responses[claim_id]
            if position >= len(values) or values[position] is None:
                self._local.metrics = CallMetrics(
                    input_tokens=0,
                    output_tokens=0,
                    latency_ms=round((time.perf_counter() - started) * 1000.0, 3),
                    cost_usd=0.0,
                    model=self.model_name,
                    provider=self.provider_name,
                    error_type="mock_unavailable",
                )
                raise LLMCallError("mock response unavailable")
            result = values[position]
        self._local.metrics = CallMetrics(
            input_tokens=0,
            output_tokens=0,
            latency_ms=round((time.perf_counter() - started) * 1000.0, 3),
            cost_usd=0.0,
            model=self.model_name,
            provider=self.provider_name,
        )
        return result


class RealLLM:
    def __init__(self, env: Mapping):
        self.model_name = env["LLM_MODEL"]
        provider = env.get("LLM_PROVIDER") or "openai"
        if provider not in SUPPORTED_PROVIDERS:
            raise ExpenseError(
                "LLM_CONFIG_MISSING",
                4,
                f"unsupported LLM_PROVIDER: {provider} (expected openai or anthropic)",
            )
        self._provider = provider
        self.provider_name = provider
        self._key = env["LLM_API_KEY"]
        self._base_url = env.get("LLM_BASE_URL") or None
        self._client = None
        self._client_lock = threading.Lock()
        self._local = threading.local()

    @property
    def last_metrics(self) -> Optional[CallMetrics]:
        return getattr(self._local, "metrics", None)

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
                    raise ExpenseError(
                        "LLM_CONFIG_MISSING",
                        4,
                        f"unsupported LLM_PROVIDER: {self._provider}",
                    )
            return self._client

    def complete(self, claim_id, system, user) -> str:
        started = time.perf_counter()
        try:
            client = self._get_client()
            input_tokens = 0
            output_tokens = 0
            if self._provider == "openai":
                response = client.chat.completions.create(
                    model=self.model_name, temperature=0,
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                )
                raw = response.choices[0].message.content
                usage = getattr(response, "usage", None)
                if usage is not None:
                    input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
                    output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            else:
                response = client.messages.create(
                    model=self.model_name, temperature=0, max_tokens=1024,
                    system=system, messages=[{"role": "user", "content": user}],
                )
                raw = "".join(block.text for block in response.content if block.type == "text")
                usage = getattr(response, "usage", None)
                if usage is not None:
                    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
                    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
            latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
            self._local.metrics = CallMetrics(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=latency_ms,
                cost_usd=estimate_cost_usd(self.model_name, input_tokens, output_tokens),
                model=self.model_name,
                provider=self._provider,
            )
            if not isinstance(raw, str):
                raise LLMCallError("response has no text")
            return raw
        except LLMCallError:
            raise
        except Exception as exc:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
            retryable, status_code, error_type = _classify_exception(exc)
            self._local.metrics = CallMetrics(
                input_tokens=0,
                output_tokens=0,
                latency_ms=latency_ms,
                cost_usd=0.0,
                model=self.model_name,
                provider=self._provider,
                status_code=status_code,
                error_type=error_type,
            )
            raise LLMCallError(
                "LLM call failed",
                retryable=retryable,
                status_code=status_code,
                error_type=error_type,
            ) from exc


def make_llm(env: Mapping):
    """Read only the supplied environment; never load a .env file."""
    if env.get("EXPENSE_LLM") == "mock":
        if "EXPENSE_MOCK_FILE" not in env:
            raise ExpenseError("LLM_CONFIG_MISSING", 4, "EXPENSE_MOCK_FILE is required")
        return MockLLM(env["EXPENSE_MOCK_FILE"])
    if not env.get("LLM_API_KEY") or not env.get("LLM_MODEL"):
        raise ExpenseError("LLM_CONFIG_MISSING", 4, "LLM_API_KEY and LLM_MODEL are required")
    return RealLLM(env)
