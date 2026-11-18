"""G4 JSON 輸出。"""

import json


def dumps(obj) -> str:
    """回傳不含結尾換行的 JSON 字串。"""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
