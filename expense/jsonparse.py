"""共用規則 C 的嚴格 JSON 解析。"""

import json
from decimal import Decimal


class JSONParseError(ValueError):
    pass


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise JSONParseError("duplicate object key")
        result[key] = value
    return result


def _constant(value):
    raise JSONParseError("invalid JSON constant: " + value)


def parse_strict(data):
    """data 是 bytes 或 str。語法錯、非 UTF-8、NaN/Infinity、重複鍵都丟 JSONParseError。
    整數為 int，帶小數點或指數的數字為 decimal.Decimal。不檢查頂層型別。"""
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8", errors="strict")
        return json.loads(data, object_pairs_hook=_object, parse_constant=_constant,
                          parse_float=Decimal)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise JSONParseError(str(exc)) from exc
