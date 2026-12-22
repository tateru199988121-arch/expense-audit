"""共用規則 C 的嚴格 JSON 解析。"""

import json
from decimal import Decimal


class JSONParseError(ValueError):
    pass


class JSONNumber(Decimal):
    """A decimal JSON number retaining its original spelling for output."""

    token: str

    def __new__(cls, token: str):
        value = super().__new__(cls, token)
        value.token = token
        return value


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise JSONParseError("duplicate object key")
        result[key] = value
    return result


def _constant(value):
    raise JSONParseError("invalid JSON constant: " + value)


def _check_strings(value):
    if isinstance(value, str):
        if any("\ud800" <= char <= "\udfff" for char in value):
            raise JSONParseError("unpaired surrogate in JSON string")
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_strings(key)
            _check_strings(item)
    elif isinstance(value, list):
        for item in value:
            _check_strings(item)


def parse_strict(data):
    """data 是 bytes 或 str。語法錯、非 UTF-8、surrogate、NaN/Infinity、重複鍵都丟 JSONParseError。
    整數為 int，帶小數點或指數的數字為 JSONNumber（Decimal 子類）。不檢查頂層型別。"""
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8", errors="strict")
        value = json.loads(data, object_pairs_hook=_object, parse_constant=_constant,
                           parse_float=JSONNumber)
        _check_strings(value)
        return value
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise JSONParseError(str(exc)) from exc
