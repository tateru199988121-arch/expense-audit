"""G4 JSON 輸出。"""

import json

from expense.jsonparse import JSONNumber


def dumps(obj) -> str:
    """回傳不含結尾換行的 JSON 字串。"""
    if isinstance(obj, JSONNumber):
        return obj.token
    if isinstance(obj, dict):
        return "{" + ",".join(json.dumps(key, ensure_ascii=False) + ":" + dumps(value)
                              for key, value in obj.items()) + "}"
    if isinstance(obj, (list, tuple)):
        return "[" + ",".join(dumps(value) for value in obj) + "]"
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
