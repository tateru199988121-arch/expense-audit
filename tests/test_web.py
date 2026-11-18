"""加分項 B1：網頁介面 GET /。畫面的互動另用瀏覽器實測（見 README）。"""
import re

import pytest

from test_serve import err_body, req, server  # noqa: F401  （共用伺服器 fixture）


def test_index_html(server):
    s, h, b = req(server, "GET", "/")
    assert s == 200
    assert h["content-type"] == "text/html; charset=utf-8"
    html = b.decode("utf-8")
    assert "<textarea" in html and "Idempotency-Key" in html and "/v1/categorize" in html
    for col in ("category", "merchant", "confidence", "needs_review", "source", "failures"):
        assert col in html
    for part in ("status", "error", "details"):
        assert part in html
    assert req(server, "GET", "/?x=1")[0] == 200


def test_index_renders_text_only(server):
    html = req(server, "GET", "/")[2].decode("utf-8")
    # 申請內容與 LLM 回傳一律以純文字顯示：不用 innerHTML／outerHTML／insertAdjacentHTML／document.write
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", html)
    assert "textContent" in html


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_index_only_get(server, method):
    s, h, b = req(server, method, "/", body=b"{}")
    assert (s, b) == (405, err_body("METHOD_NOT_ALLOWED"))
    assert h["allow"] == "GET"


def test_other_paths_still_404(server):
    assert req(server, "GET", "/index.html")[0] == 404
    assert req(server, "GET", "//")[0] == 404
