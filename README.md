# 費用報銷稽核工具（expense-audit）

驗證並去重三份報銷匯出檔（申請、員工、匯率），透過 LLM 進行費用分類（含嚴格 Schema 驗證、錯誤分類指數退避重試、規則降級與 Prompt 注入語意交叉檢核），換算新台幣稽核違規，並提供具安全防護與冪等保證的單筆分類 HTTP API。

### 核心亮點

- **嚴謹資料清理與串流去重**：處理全形／半形混用、跨時區換日、改版重送與重複匯出；串流去重讓 100 萬行（332 MB）峰值記憶體由 1,453 MB 降至 117 MB（見 [ADR-0001](docs/adr/0001-streaming-deduplication.md)）。
- **可靠且可觀測的 LLM 管線**：啟動期驗證 `LLM_PROVIDER`，區分永久認證錯誤（401/403 不白重試）與暫時錯誤（指數退避＋抖動），記錄 `input_tokens`／`output_tokens`／`latency_ms`／估算 `cost_usd`（可選 `--log`），並對低限額→高限額的語意衝突強制 `needs_review=true` 搭配離線模擬評測集 `eval/`（LLM 回應為預先寫好、未呼叫真實模型；見 [ADR-0002](docs/adr/0002-llm-fallback-and-injection-guard.md)）。
- **生產導向 HTTP API**：未預期例外回 `500 INTERNAL_ERROR` 且絕不寫入冪等快取；`IdempotencyStore` 具 LRU 上限與 TTL；支援 API Token 驗證、速率限制（429）、併發 `Semaphore`（503）、安全標頭、結構化 JSON 日誌與 `X-Request-ID` 追蹤，並可掛載 `ResultCache`（見 [ADR-0003](docs/adr/0003-http-idempotency-and-production-limits.md)）。
- **乾淨的公開專案**：原開發期的 `logs/`、`handoff/`、`templates/`、`CLAUDE.md`、`todo.md`、檢討檔與 `data/raw/` 重複資料已確認無機密後移除並納入 `.gitignore`，完整開發演進保留於 git 歷史。

### 快速離線重現

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
demo_dir="$(mktemp -d)"
EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json .venv/bin/python -m expense categorize --expenses expenses.jsonl --employees employees.csv --rates rates.csv --out "$demo_dir/categories.jsonl"
.venv/bin/python -m expense audit --expenses expenses.jsonl --employees employees.csv --rates rates.csv --categories "$demo_dir/categories.jsonl"
.venv/bin/python -m pytest -q
```

範例資料中 10 筆有效申請會寫入分類檔（其中 2 筆降級為規則分類，故 `categorize` 結束碼為 5）；`audit` 輸出違規報告（有違規，結束碼為 6）。

---

## 1. 執行方式

```bash
CMD=".venv/bin/python -m expense"
```

一律在專案根目錄執行，呼叫方式為 `$CMD <子指令> [選項]`。

| 子指令 | 用途 | 結束碼 |
|---|---|---|
| `validate --expenses <檔> --employees <檔> --rates <檔>` | 驗證、關聯、去重 | 0、1、2、3 |
| `categorize --expenses <檔> --employees <檔> --rates <檔> --out <檔> [--cache-dir <目錄>] [--workers <1-16>] [--log <檔>]` | LLM 分類與選用指標紀錄 | 0、1、2、4、5 |
| `audit --expenses <檔> --employees <檔> --rates <檔> --categories <檔>` | 換匯與違規稽核 | 0、1、2、6 |
| `serve --port <N> --employees <檔> --rates <檔> [--host <位址>] [--cache-dir <目錄>]` | HTTP API（預設綁 `127.0.0.1`） | 啟動失敗時 1、2、4 |

- `stdout` 只輸出規格定義的精簡 UTF-8 JSON（無空白、結尾一個 LF）；結構化 JSON 日誌與錯誤一律寫入 `stderr`。
- CLI 錯誤時 `stdout` 為空，`stderr` 最後一行固定為 `ERROR <代碼>: <說明>`。
- `--help` 依規格視為未定義選項：結束碼 2。

## 2. 環境需求

- **Python 3.12 以上**（CI 與 Dockerfile 已升級至 `python:3.12-slim`）。
- 執行期相依鎖定於 `requirements.txt`（僅含 `tzdata`、`openai`、`anthropic` 與其直接相依）；開發／測試／靜態檢查工具拆至 `requirements-dev.txt`（`pytest`、`pytest-cov`、`python-dotenv`、`ruff`、`mypy`）。
- 時區資料一律來自 `tzdata` 套件（`zoneinfo.reset_tzpath(to=[])`），跨作業系統結果一致且區分大小寫。
- 測試與 mock 模式完全離線，不需網路與金鑰。

## 3. 安裝步驟

```bash
# 僅執行期
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 含測試與 lint / 型別檢查
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

真實 LLM 模式（選用；程式**只讀環境變數**，不會自動載入 `.env`）：

```bash
cp .env.example .env
set -a; . ./.env; set +a
```

| 變數 | 說明 |
|---|---|
| `LLM_API_KEY` | 金鑰（真實模式必填） |
| `LLM_MODEL` | 模型名稱（真實模式必填） |
| `LLM_PROVIDER` | `openai`（預設，適用 OpenAI 相容端點）或 `anthropic`；啟動時即驗證，無效值立即回結束碼 4 |
| `LLM_BASE_URL` | 自訂端點（例如 `https://openrouter.ai/api/v1`）；留空使用官方端點 |
| `EXPENSE_LLM` | 值剛好是 `mock` 時啟用離線 mock 模式 |
| `EXPENSE_MOCK_FILE` | mock 模式的回應檔路徑 |
| `EXPENSE_RETRY_BACKOFF` | 真實模式暫時錯誤的退避基準秒數（選用，預設 `0.1`） |
| `EXPENSE_API_TOKEN` | `serve` 選用 API Token（設定後 `POST /v1/categorize` 須帶 `Authorization: Bearer <token>` 或 `X-API-Key: <token>`） |
| `EXPENSE_RATE_LIMIT` / `EXPENSE_RATE_WINDOW` | `serve` 滑動視窗限流（預設每 `60` 秒 `300` 次；設 `0` 停用） |
| `EXPENSE_MAX_CONCURRENCY` | `serve` 同時執行 LLM 分類的最大併發數（預設 `32`，超額回 `503 SERVER_BUSY`） |
| `EXPENSE_IDEMPOTENCY_MAX_ENTRIES` / `EXPENSE_IDEMPOTENCY_TTL_SECONDS` | `serve` 冪等表 LRU 上限（預設 `10000`）與 TTL 秒數（預設 `3600`） |
| `EXPENSE_CACHE_DIR` | `serve` 選用結果快取目錄（亦可用 `--cache-dir` 指定） |

## 4. 四個功能的指令範例與實際輸出

`sample-output/` 的五份基準輸出由 `scripts/make_sample.sh` 以 mock 模式產生，可逐位元組重現（`tests/test_delivery.py` 會持續驗證）。

### 架構與資料流

```mermaid
flowchart TD
    A["expenses.jsonl / employees.csv / rates.csv"] --> B["expense/commands.py 串流讀檔"]
    B --> C["expense/claims.py 驗證、關聯與串流去重"]
    H["單筆 HTTP POST /v1/categorize"] --> I["expense/server.py 驗證、限流、併發與有界冪等"]
    I -->|驗證單筆| C
    I -.選用快取.-> RC["expense/cache.py ResultCache"]
    C -->|有效申請| D["expense/classify.py 分類、退避重試、規則降級與語意交叉檢核"]
    D --> E["expense/llm.py OpenAI / Anthropic / MockLLM + Token 觀測"]
    D -->|批次| J["categories.jsonl + 選用 --log metrics.jsonl"]
    D -->|單筆| R["HTTP JSON + 安全標頭 + X-Request-ID"]
    C -->|批次有效申請| K["expense/audit.py 換匯、違規稽核與彙總"]
    J --> K
    K --> L["稽核報告 JSON"]
```

### 功能 1：validate

```bash
.venv/bin/python -m expense validate --expenses expenses.jsonl --employees employees.csv --rates rates.csv
```

結束碼 3（範例資料刻意包含錯誤）。輸出見 `sample-output/validate.json`。

### 功能 2：categorize

```bash
EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json .venv/bin/python -m expense categorize \
  --expenses expenses.jsonl --employees employees.csv --rates rates.csv \
  --out /tmp/categories.jsonl --log /tmp/metrics.jsonl
```

結束碼 5（C0010、C0015 降級為規則分類）。`stdout`：

```json
{"effective":10,"rejected":13,"llm":8,"fallback":2,"needs_review":3,"llm_calls":16}
```

### 功能 3：audit

```bash
.venv/bin/python -m expense audit --expenses expenses.jsonl --employees employees.csv --rates rates.csv --categories sample-output/categories.jsonl
```

結束碼 6（有違規）。完整輸出見 `sample-output/audit.json`。

### 功能 4：serve

```bash
EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json .venv/bin/python -m expense serve \
  --port 18731 --employees employees.csv --rates rates.csv
```

```text
$ curl -s http://127.0.0.1:18731/health
{"status":"ok"}

$ curl -si -X POST http://127.0.0.1:18731/v1/categorize \
    -H "Content-Type: application/json" -H "Idempotency-Key: demo-1" -d '<C0003 JSON>'
HTTP/1.0 200 OK
Idempotent-Replayed: false
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
...
{"claim_id":"C0003","category":"transport","merchant":"台灣高鐵","confidence":95,"needs_review":false,"source":"llm","attempts":2,"failures":["NOT_JSON"]}
```

- 預設只綁 `127.0.0.1`；對外監聽請明確加 `--host 0.0.0.0` 並設定 `EXPENSE_API_TOKEN`。
- `>= 500` 的伺服器錯誤（如 `500 INTERNAL_ERROR`、`503 SERVER_BUSY`）不會快取進冪等表，客戶端可使用原 `Idempotency-Key` 安全重試。

## 5. mock 模式用法與評測集

```bash
export EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json
.venv/bin/python -m expense categorize --expenses expenses.jsonl --employees employees.csv --rates rates.csv --out /tmp/categories.jsonl
```

- 自備擴充測試檔 `mock/extra-mock.json` 與 `mock/extra-expenses.jsonl` 涵蓋 6 種驗證失敗／重試／降級案例。
- **離線模擬評測集（Prompt 注入防禦與分類準確率）**：LLM 回應為預先寫在 `eval/dataset.jsonl` 的 `simulated_responses`，評測**未呼叫真實模型**：

```bash
.venv/bin/python eval/run_eval.py --dataset eval/dataset.jsonl --report eval/report.md
```

完整評測結果見 [eval/report.md](eval/report.md)。這是離線模擬：後處理規則標記 10/10 筆自選注入案例（正常案例的模擬回答即標準答案，準確率 14/14 必然成立），只證明規則行為，不代表模型的防禦能力；真實模型的準確率與攔截率尚未量測。

## 6. 跑測試與靜態檢查的單一指令

```bash
# 全套測試（含覆蓋率）
.venv/bin/python -m pytest --cov=expense --cov-report=term-missing -q

# Lint 與型別檢查
.venv/bin/ruff check expense eval
.venv/bin/mypy expense
```

測試不需網路與金鑰（`serve` 測試會綁定 `127.0.0.1` 隨機埠）；標記 `@pytest.mark.real` 的真實 API 測試預設排除，需金鑰時可執行 `.venv/bin/python -m pytest -m real -q`。

## 7. 完成的加分項與架構決策

| 編號 | 內容 | 狀態 | 證據 |
|---|---|---|---|
| B1 | 網頁介面 `GET /`（純 `textContent` 防 XSS） | 完成 | `tests/test_web.py` |
| B2 | `categorize` / `serve` `--cache-dir <目錄>` | 完成 | `tests/test_bonus.py`、`tests/test_ops_and_cache.py` |
| B3 | `categorize --workers <1-16>` | 完成 | `tests/test_bonus.py` |
| B4 | 大檔串流去重（100 萬行／峰值 RSS 117 MB） | 完成 | `scripts/bench_big.py`、[ADR-0001](docs/adr/0001-streaming-deduplication.md) |
| B5 | 容器化 Dockerfile（Python 3.12、非 root、`HEALTHCHECK`） | 已完成設定與 CI workflow；**本機未安裝 Docker，由 GitHub Actions CI 執行 `docker build` 與 `/health` 冒煙驗證** | `Dockerfile`、`.github/workflows/test.yml` |

架構決策紀錄置於 `docs/adr/`：
- [0001-streaming-deduplication.md](docs/adr/0001-streaming-deduplication.md)
- [0002-llm-fallback-and-injection-guard.md](docs/adr/0002-llm-fallback-and-injection-guard.md)
- [0003-http-idempotency-and-production-limits.md](docs/adr/0003-http-idempotency-and-production-limits.md)

## 8. 已知限制

- **單機記憶體狀態**：`serve` 的 `IdempotencyStore`（LRU/TTL）與 `RateLimiter` 存放於單一行程記憶體中，不跨多實例共享；水平擴展部署須改接 Redis 或共用資料庫。
- **標準庫 HTTP Server**：`serve` 採用 Python `ThreadingHTTPServer`（HTTP/1.0），不提供 TLS 終止與完整連線池，正式環境建議置於反向代理（如 Nginx／Caddy）後方並啟用 `EXPENSE_API_TOKEN`。
- **估算成本表**：`expense/llm.py` 的 `cost_usd` 為靜態單價估算，未收錄模型回傳 `null`，實際帳單仍以供應商後台為準。
- **Docker 實跑驗證**：開發機未安裝 Docker daemon，容器建置與 `/health` 檢查改由 `.github/workflows/test.yml` 的 `docker` job 執行。
- **格式與邊界**：`rates.rejected[]` 僅輸出 `{"row","errors"}`；`categorize --out` 不可與輸入檔同檔；年份接近 9999 時避免溢位崩潰；JSON 巢狀維持 Python 預設遞迴上限防止執行緒崩潰；`Content-Type` 僅接受無額外未知參數的 `application/json`（選填 `charset=utf-8`）。

## 9. 使用了哪些 AI 工具，以及用在哪些部分

| 工具 | 用在哪裡 |
|---|---|
| Claude Code | 需求拆解、介面與測試規劃、工程審查與驗收 |
| Codex CLI | 初版核心模組實作 |
| Gemini | 依工程審查報告補齊錯誤語意、安全防護、可觀測性、注入防禦評測集、CI／Dockerfile 與 ADR 文件（測試先行） |
| 執行期 LLM | `categorize`／`serve` 真實模式費用分類 |
