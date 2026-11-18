# Codex 任務單 04-fix：serve 並行連線被 reset

## 失敗的測試（Claude 在沙箱外執行）

`tests/test_serve.py::test_many_concurrent_requests_never_5xx`：20 條執行緒同時發 100 個請求，部分連線在 `connect()` 就得到 `ConnectionResetError: [Errno 54] Connection reset by peer`。

## 根因

`socketserver.TCPServer.request_queue_size` 預設是 5（listen backlog）。macOS 在 backlog 滿時直接 RST 新連線。題目要求「大量並行請求後伺服器仍存活」，評審也會打並行請求。

## 要做的事

- `expense/server.py` 的伺服器類別設定 `request_queue_size = 128`（類別屬性即可）。不要改其他行為。
- 不准改 `tests/`。

## 完成條件

`.venv/bin/python -m pytest -q --ignore=tests/test_serve.py` 全綠（serve 測試由 Claude 在外面跑）。

不要 commit，完成後回報改了哪些檔案與測試輸出。
