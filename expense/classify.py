"""功能 2：LLM 回應驗證、重試與規則降級。"""
from typing import Optional, Tuple

CATEGORIES = ("meal", "transport", "lodging", "office", "software", "other")


def check_response(raw: str) -> Tuple[Optional[dict], Optional[str]]:
    """依題目步驟 2–9 驗證一次原始回應。
    通過回 ({"category", "merchant"(T-正規化或 None), "confidence"}, None)；失敗回 (None, 失敗代碼)。"""
    raise NotImplementedError


def fallback_category(description: str) -> str:
    """規則分類：T-正規化、ASCII 轉小寫後依關鍵字表由上到下比對。"""
    raise NotImplementedError
