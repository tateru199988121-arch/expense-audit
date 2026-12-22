# ADR-0003：HTTP 錯誤語意、有界冪等快取與已知生產限制

- 狀態：已採用
- 日期：2026-12-22

## 背景

`serve` 提供單筆即時分類 HTTP API（`POST /v1/categorize`），直接觸發付費 LLM 呼叫並支援 `Idempotency-Key`。早期實作將未預期內部例外回傳 `400 INVALID_JSON` 且永久寫入無上限記憶體 dict，存在 HTTP 語意錯誤、OOM 與帳單爆衝風險。

## 決策

1. **正確的 5xx 語意與不快取原則**：未預期內部例外回傳 `500 INTERNAL_ERROR`；所有 `>= 500` 回應（含併發滿載 `503 SERVER_BUSY`）不得快取進 `IdempotencyStore`，但須先喚醒同 key 併發等待者再釋放 key，讓客戶端可立即重試。
2. **有界冪等快取（TTL + LRU）**：`IdempotencyStore` 採用 `OrderedDict` 實作 LRU 容量上限（預設 10,000 筆）與 TTL 過期淘汰（預設 3,600 秒），並可透過環境變數調整。
3. **HTTP 安全與流量防護**：支援 opt-in API Token 驗證（`EXPENSE_API_TOKEN`，採 `hmac.compare_digest` 防止時序攻擊）、滑動視窗速率限制（`429 RATE_LIMIT_EXCEEDED` + `Retry-After`）、併發 `BoundedSemaphore`（`503 SERVER_BUSY`）、基本安全標頭（`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Content-Security-Policy`）與請求追蹤（`X-Request-ID` + JSON 結構化日誌）。
4. **選用結果快取**：支援 `serve --cache-dir`（或 `EXPENSE_CACHE_DIR`）掛載既有 `ResultCache`，降低重複內容呼叫 LLM 的成本。

## 已知生產限制

- **單機記憶體狀態**：`IdempotencyStore` 與 `RateLimiter` 存於單一行程記憶體，多實例水平擴展時需改為 Redis／SQLite 等共用後端。
- **標準庫 HTTP Server**：基於 Python `ThreadingHTTPServer`（HTTP/1.0），正式公開環境前建議置於 Nginx／Caddy 等反向代理之後處理 TLS 終止、連線池與 DoS 防護。
- **預設驗證為選用**：為相容既有 CLI／本地測試介面，未設定 `EXPENSE_API_TOKEN` 時不強制驗證；對外暴露（如 `--host 0.0.0.0`）務必設定 `EXPENSE_API_TOKEN`。
