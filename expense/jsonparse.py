"""共用規則 C 的嚴格 JSON 解析。"""


class JSONParseError(ValueError):
    pass


def parse_strict(data):
    """data 是 bytes 或 str。語法錯、非 UTF-8、NaN/Infinity、重複鍵都丟 JSONParseError。
    整數為 int，帶小數點或指數的數字為 decimal.Decimal。不檢查頂層型別。"""
    raise NotImplementedError
