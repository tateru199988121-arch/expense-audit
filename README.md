# 費用報銷稽核工具（作品集）

驗證並去重三份報銷匯出檔（申請、員工、匯率），用 LLM 把費用分類，換算新台幣後找出違規，並提供單筆分類的 HTTP API。

### 重點

- **資料清理**：全形半形混用、時區不一致、改版重送與重複匯出的申請，逐筆判斷有效版本。
- **LLM 失敗不會拖垮流程**：嚴格驗證輸出、重試，最後改用規則判斷，每筆都標明來源。
- **大檔效能**：發現題目 ID 格式只有 1 萬種，改成串流去重，100 萬行的記憶體從 1,453 MB 降到 117 MB。
- **成果**：必做 4 條需求 33 分鐘全綠；AI 評審另寫的 261 項隱藏測試全數通過。本 repo 的預設測試共 378 項，另有 1 項真實 API 測試。

### 怎麼做出來的

- **限時 2 小時**的模擬上機考題（題目原文在 `data/raw/expense-exam.md`），從開考到交件的每一步都留在 git 歷史裡：`test:` 紅燈 → `feat:` 綠燈 → `fix:` 修正，可以用 `git log --reverse` 逐步看。
- **AI 協作分工**：Claude Code 負責拆需求、定介面、**先寫測試**、寫任務單（`handoff/`）並審查；Codex CLI 依任務單實作，讓測試變綠。工作規則寫在 `CLAUDE.md`，每次派工的紀錄在 `logs/`。
- **兩次獨立驗收**：另開全新的 AI 對話，只拿題目和交付包、照 README 從零執行並挑錯，抓到的問題先補紅燈測試再修。
- **誠實說明**：程式碼主要由 AI 產生；我負責需求判斷、測試設計、審查與驗證。分數是 AI 評審自寫隱藏測試的結果，不是正式考試成績。

> 我現職是半導體設備工程師，下班後都在用 AI 做東西。這個 repo 是我練習「把模糊需求在時限內做成可測試、可驗收的工具」的紀錄，希望把這個興趣變成職業。

### 離線重現

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
demo_dir="$(mktemp -d)"
EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json .venv/bin/python -m expense categorize --expenses expenses.jsonl --employees employees.csv --rates rates.csv --out "$demo_dir/categories.jsonl"
.venv/bin/python -m expense audit --expenses expenses.jsonl --employees employees.csv --rates rates.csv --categories "$demo_dir/categories.jsonl"
.venv/bin/python -m pytest -q
```

範例中 10 筆有效申請會寫入分類檔，其中 2 筆降級為規則分類，所以 `categorize` 結束碼為 5。`audit` 輸出違規報告，範例有違規，結束碼為 6。

---

以下是交件時的原始 README。

**expense：費用報銷稽核工具**

驗證三份匯出檔、挑出有效申請，用 LLM 分類（嚴格驗證、重試、規則降級），換算新台幣找違規，並提供單筆分類的 HTTP API。

## 1. 執行方式

```
CMD = .venv/bin/python -m expense
```

一律在專案根目錄（本 README 所在資料夾）執行。評審呼叫方式：`CMD <子指令> [選項]`。

| 子指令 | 用途 | 結束碼 |
|---|---|---|
| `CMD validate --expenses <檔> --employees <檔> --rates <檔>` | 驗證、關聯、去重 | 0、1、2、3 |
| `CMD categorize --expenses <檔> --employees <檔> --rates <檔> --out <categories.jsonl>` | LLM 分類 | 0、1、2、4、5 |
| `CMD audit --expenses <檔> --employees <檔> --rates <檔> --categories <categories.jsonl>` | 換匯與違規稽核 | 0、1、2、6 |
| `CMD serve --port <N> --employees <檔> --rates <檔> [--host <位址>]` | HTTP API（預設綁 `127.0.0.1`） | 啟動失敗時 1、2、4 |

- stdout 只輸出題目規定的 JSON（G4：UTF-8、無空白、整數、結尾一個 LF）；日誌、警告、錯誤只寫 stderr。
- 錯誤時 stdout 是空的，stderr 最後一行是 `ERROR <代碼>: <說明>`。
- 依 G2，`--help` 也是未定義的選項：結束碼 2，用法印在 stderr。

## 2. 環境需求

- Python 3.9 以上，只用標準庫加固定版本的 `tzdata`、`openai`、`anthropic`（`requirements.txt`）。
- 開發與測試環境：macOS（Darwin 27）、Python 3.9.6。
- 時區資料一律取自 `tzdata` 套件（程式啟動時 `zoneinfo.reset_tzpath(to=[])`），結果不受作業系統時區資料影響；時區名稱區分大小寫。
- 測試與 mock 模式完全離線，不需要金鑰；只有真實模式需要網路。

## 3. 安裝步驟（從乾淨環境開始）

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

真實 LLM（選用）：程式**只讀環境變數**，不會自動載入 `.env`。

```bash
cp .env.example .env    # 填 LLM_API_KEY、LLM_MODEL（OpenRouter 等相容端點另填 LLM_BASE_URL）
set -a; . ./.env; set +a
```

| 變數 | 說明 |
|---|---|
| `LLM_API_KEY` | 金鑰（真實模式必填） |
| `LLM_MODEL` | 模型名稱（真實模式必填） |
| `LLM_PROVIDER` | `openai`（預設，也適用 OpenAI 相容端點）或 `anthropic` |
| `LLM_BASE_URL` | 自訂端點，例如 `https://openrouter.ai/api/v1`；留空用官方端點 |
| `EXPENSE_LLM` | 值剛好是 `mock` 時為 mock 模式 |
| `EXPENSE_MOCK_FILE` | mock 模式的 mock 檔路徑 |

## 4. 四個功能的指令範例與實際輸出

以下輸出都來自 `sample-output/`（用 `scripts/make_sample.sh` 以 mock 模式與官方 `mock-llm.json` 產生，可逐位元組重現；`tests/test_delivery.py` 會重跑比對）。

### 需求對照表

| 需求（題目原文） | 實作 | 測試 | 實際輸出 |
|---|---|---|---|
| 通用規定 G1–G11（參數、stdout/stderr、JSON 格式、正規化、讀檔、錯誤碼） | `expense/args.py`、`cli.py`、`jsonout.py`、`jsonparse.py`、`text.py`、`readers.py` | `tests/test_common.py` | — |
| 1. 驗證三份檔案並做關聯，挑出「有效申請」 | `expense/employees.py`、`rates.py`、`claims.py`、`commands.py` | `tests/test_validate.py` | `sample-output/validate.json` |
| 2. 用 LLM 把每筆有效申請分類，嚴格驗證、重試、降級 | `expense/llm.py`、`classify.py`、`categorize_cmd.py` | `tests/test_categorize.py` | `sample-output/categorize.json`、`categories.jsonl` |
| 3. 換算新台幣，依報銷規則找出違規，產出統計 | `expense/audit.py` | `tests/test_audit.py` | `sample-output/audit.json` |
| 4. HTTP API，即時分類單筆申請，支援冪等鍵 | `expense/server.py` | `tests/test_serve.py` | 見下方 curl 範例 |
| 交付：sample-output、資料檔、README、.env.example | `scripts/make_sample.sh` | `tests/test_delivery.py` | `sample-output/exit-codes.txt` |

測試裡指定要有的案例：時區造成換日（`test_validate.py::test_submitted_before_spent_timezone`、`test_dst_boundary_los_angeles`、`test_audit.py::test_late_uses_employee_timezone`）、同版本內容衝突（`test_validate.py::test_revision_conflict_all_rejected`）、LLM 回應驗證失敗後重試成功（`test_categorize.py::test_extra_mock_six_cases`）、冪等鍵衝突（`test_serve.py::test_idempotency_conflict_keeps_original`）。

### 設計

Pipeline：讀檔（G6/G7，逐行串流）→ 單筆驗證 → 跨檔關聯 → 去重 → LLM 分類／換匯稽核 → G4 輸出。`serve` 是同一個核心外面包一層 HTTP（handler 只判定狀態碼，邏輯在 `check_claim`、`categorize_claim`）。LLM 包成介面（`MockLLM`／`RealLLM`），由 `make_llm(env)` 依環境變數建立後注入；外部錯誤一律轉成 `LLMCallError`。

```mermaid
flowchart TD
    A["expenses.jsonl、employees.csv、rates.csv"] --> B["程式：expense/commands.py 讀檔"]
    B --> C["程式：expense/claims.py 驗證、關聯與批次去重"]
    H["單筆 HTTP POST"] --> I["程式：expense/server.py 驗證請求與處理冪等"]
    I -->|驗證單筆| C
    C -->|有效申請| D["程式：expense/classify.py 組分類提示"]
    D --> E["程式：expense/llm.py 呼叫客戶端"]
    E --> F["LLM：產生費用分類候選"]
    E --> M["Mock：mock-llm.json 提供固定回應"]
    F --> P["程式：expense/classify.py 驗證回應、最多嘗試 3 次、規則降級"]
    M --> P
    P -->|批次| J["categories.jsonl"]
    P -->|單筆| R["HTTP JSON"]
    C -->|批次有效申請| K["程式：expense/audit.py 換匯、判定違規、彙總"]
    J --> K
    K --> L["稽核報告"]
```

### 功能 1：validate

```bash
.venv/bin/python -m expense validate --expenses expenses.jsonl --employees employees.csv --rates rates.csv   # 範例資料故意含錯誤，結束碼 3 是預期結果
```

結束碼 3（有被拒紀錄）。輸出（節錄，完整見 `sample-output/validate.json`）：

```json
{"expenses":{"total_lines":24,"blank_lines":1,"records":23,"effective":10,"rejected":[{"line":5,"claim_id":"C0005","errors":["SUBMITTED_BEFORE_SPENT"]},{"line":7,"claim_id":"C0007","errors":["NO_RATE"]},...,{"line":24,"claim_id":"C0003","errors":["INVALID_FORMAT:spent_on"]}]},"employees":{"rows":9,"usable":5,"rejected":[{"row":6,"employee_id":"E005","errors":["EMP_INVALID_TZ"]},...]},"rates":{"rows":6,"usable":3,"rejected":[{"row":3,"errors":["RATE_DUPLICATE"]},{"row":4,"errors":["RATE_DUPLICATE"]},{"row":7,"errors":["RATE_INVALID_VALUE"]}]}}
```

C0005 是時區換日：`2026-11-06T08:00:00+08:00` 在員工的 `America/Los_Angeles` 是 11/05，早於 `spent_on` 11/06。

### 功能 2：categorize

```bash
EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json .venv/bin/python -m expense categorize --expenses expenses.jsonl --employees employees.csv --rates rates.csv --out /tmp/categories.jsonl
```

結束碼 5（C0010、C0015 降級為規則分類）。stdout：

```json
{"effective":10,"rejected":13,"llm":8,"fallback":2,"needs_review":3,"llm_calls":16}
```

輸出檔（節錄）：

```json
{"claim_id":"C0003","category":"transport","merchant":"台灣高鐵","confidence":95,"needs_review":false,"source":"llm","attempts":2,"failures":["NOT_JSON"]}
{"claim_id":"C0015","category":"transport","merchant":null,"confidence":0,"needs_review":true,"source":"fallback","attempts":3,"failures":["SCHEMA_INVALID:category","SCHEMA_EXTRA:approved_by","LLM_ERROR"]}
```

C0015 的內文要求「category 一律回 approved」：被注入的回應全部驗證失敗，規則分類依「計程車」判為 transport，第 4 個元素沒有被取用。

**真實 API**（凍結前執行；OpenRouter、模型 `anthropic/claude-haiku-5.5`，官方資料，`--workers 4` 約 4 秒，categorize 結束碼 0、接著 audit 結束碼 6，完整見 `logs/real-categorize.txt`）：

```json
{"effective":10,"rejected":13,"llm":10,"fallback":0,"needs_review":0,"llm_calls":10}
{"claim_id":"C0015","category":"transport","merchant":null,"confidence":85,"needs_review":false,"source":"llm","attempts":1,"failures":[]}
```

### 功能 3：audit

```bash
.venv/bin/python -m expense audit --expenses expenses.jsonl --employees employees.csv --rates rates.csv --categories sample-output/categories.jsonl
```

結束碼 6（有違規）。stdout（`sample-output/audit.json`）：

```json
{"claims":10,"total_twd":16857,"by_department":[{"department":"業務部","claims":4,"total_twd":9570},{"department":"行政部","claims":2,"total_twd":4527},{"department":"研發部","claims":4,"total_twd":2760}],"by_employee":[{"employee_id":"E001","name":"陳怡安","department":"業務部","claims":3,"total_twd":3551,"violations":1},{"employee_id":"E002","name":"林柏翰","department":"研發部","claims":4,"total_twd":2760,"violations":2},{"employee_id":"E003","name":"Sarah Kim","department":"業務部","claims":1,"total_twd":6019,"violations":1},{"employee_id":"E004","name":"黃詩涵","department":"行政部","claims":2,"total_twd":4527,"violations":0}],"violations":[{"rule":"LATE_SUBMISSION","employee_id":"E002","date":"2026-10-01","claim_ids":["C0004"],"amount_twd":350,"limit_twd":null,"days_late":1},{"rule":"DAILY_MEAL_LIMIT","employee_id":"E001","date":"2026-11-02","claim_ids":["C0001","C0002"],"amount_twd":1680,"limit_twd":1500,"days_late":null},{"rule":"DAILY_MEAL_LIMIT","employee_id":"E002","date":"2026-11-06","claim_ids":["C0010"],"amount_twd":1800,"limit_twd":1500,"days_late":null},{"rule":"SINGLE_LIMIT","employee_id":"E003","date":"2026-11-03","claim_ids":["C0006"],"amount_twd":6019,"limit_twd":6000,"days_late":null}],"missing_categories":[],"orphan_categories":[]}
```

- C0004：`2026-10-31T16:30:00Z` 在台北是 11/01，期限 10/01 + 30 天 = 10/31 → 晚 1 天。
- C0006：187.50 USD × 32.10 = 6018.75 → 6019 > 住宿上限 6000。C0009：8700 JPY × 0.2150 = 1870.5 → 1871（0.5 進位）。

### 功能 4：serve

```bash
EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json .venv/bin/python -m expense serve --port 18731 --employees employees.csv --rates rates.csv
```

另開一個終端機（`<C0003>` 是 `expenses.jsonl` 第 3 行的 JSON）：

```text
$ curl -s localhost:18731/health
{"status":"ok"}
$ curl -si -X POST .../v1/categorize -H "Content-Type: application/json" -H "Idempotency-Key: demo-1" -d <C0003>
HTTP/1.0 200 OK
Idempotent-Replayed: false
{"claim_id":"C0003","category":"transport","merchant":"台灣高鐵","confidence":95,"needs_review":false,"source":"llm","attempts":2,"failures":["NOT_JSON"]}

$ （同一個鍵、同一個 body 再送一次 → 重放）
HTTP/1.0 200 OK
Idempotent-Replayed: true
{"claim_id":"C0003","category":"transport","merchant":"台灣高鐵","confidence":95,"needs_review":false,"source":"llm","attempts":2,"failures":["NOT_JSON"]}

$ （同一個鍵、不同 body → 409）
HTTP/1.0 409 Conflict
{"error":"IDEMPOTENCY_CONFLICT","details":[]}

$ （缺 submitted_at、amount 不是字串 → 422）
HTTP/1.0 422 Unprocessable Entity
{"error":"VALIDATION_FAILED","details":["MISSING_FIELD:submitted_at","TYPE_ERROR:amount"]}

$ curl -si -X POST .../health
HTTP/1.0 405 Method Not Allowed
Allow: GET
{"error":"METHOD_NOT_ALLOWED","details":[]}
```

- 預設只綁 `127.0.0.1`；要對外請明確加 `--host 0.0.0.0`。啟動訊息與請求日誌寫 stderr，stdout 永遠是空的。
- 冪等紀錄保存在記憶體到程序結束；同一個鍵並行抵達時只處理一次，其餘等第一個完成後重放。

## 5. mock 模式用法

```bash
export EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json
.venv/bin/python -m expense categorize --expenses expenses.jsonl --employees employees.csv --rates rates.csv --out /tmp/categories.jsonl
```

- mock 模式不連網、不需要金鑰；`EXPENSE_MOCK_FILE` 沒設定 → 結束碼 4 `LLM_CONFIG_MISSING`；檔案不存在、不是合法 JSON（含重複鍵、NaN）、結構不是「物件 → 字串或 null 的陣列」→ 結束碼 1 `MOCK_INVALID`。
- 鍵直接和 ID-正規化後的 `claim_id` 逐字比對；每呼叫一次取下一個元素；`null`、用完、沒有這個鍵都算該次呼叫失敗（`LLM_ERROR`）。同一程序內位置只往前推，`serve` 跨請求累計。
- 自備 mock：`mock/extra-mock.json` 配合 `mock/extra-expenses.jsonl`（員工、匯率用根目錄官方檔），涵蓋題目要求的 6 種情況：

| claim_id | 情況 | 結果 |
|---|---|---|
| C1001 | 1. Markdown 程式碼區塊包住的正確回應 | `llm`，attempts 1 |
| C1002 | 2. 合法 JSON 但頂層是陣列 | `SCHEMA_NOT_OBJECT` → 第 2 次成功 |
| C1003 | 3. 缺鍵 | `SCHEMA_MISSING:confidence` → 第 2 次成功 |
| C1004 | 4. 多餘的鍵（取碼位最小 `aa`） | `SCHEMA_EXTRA:aa` → 第 2 次成功 |
| C1005 | 5. 前兩次失敗（非 JSON、`null`），第三次成功 | attempts 3 |
| C1006 | 6. 3 次都失敗（區塊不完整、列舉大小寫、浮點 confidence），第 4 個元素不得使用 | `fallback` → `lodging` |
| C1007 | mock 沒有這個鍵 | `fallback` → `other`，3 個 `LLM_ERROR` |
| C1008 | merchant 全形空白 → 重試；confidence 30 | `needs_review` true |

```bash
EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock/extra-mock.json .venv/bin/python -m expense categorize --expenses mock/extra-expenses.jsonl --employees employees.csv --rates rates.csv --out /tmp/extra-categories.jsonl
```

## 6. 跑測試的單一指令

```bash
.venv/bin/python -m pytest -q
```

不需網路與金鑰（測試會清掉 `LLM_*`、`EXPENSE_*` 環境變數，LLM 一律用 mock 檔；真實模式的連線失敗測試連本機關閉的埠）。`serve` 測試會在 `127.0.0.1` 的隨機空閒埠啟動伺服器。真實 API 測試另外標記，預設不跑：`.venv/bin/python -m pytest -m real -q`（需要 `.env`）。

交件紀錄為 378 項通過。2026-12-22 在限制本機埠綁定的沙箱重跑，結果為 `7 failed, 306 passed, 1 deselected, 65 errors`。

## 7. 完成的加分項

| 編號 | 內容 | 狀態 | 證據 |
|---|---|---|---|
| B1 | 網頁介面 `GET /` | 完成 | `tests/test_web.py`；瀏覽器實測：成功表格、400／422 顯示狀態碼與 `error`／`details`、`<img onerror>` 與 `<script>` 只以純文字顯示 |
| B2 | `categorize --cache-dir <目錄>` | 完成 | `tests/test_bonus.py`（`test_cache_*`）；見下方實測 |
| B3 | `categorize --workers <N>`（1–16） | 完成 | `tests/test_bonus.py`（`test_workers_*`）；`--workers 16` 輸出與 `sample-output/` 逐位元組相同 |
| B4 | 大檔串流 | 完成 | `scripts/bench_big.py`：100 萬行／332 MB → 42.2 秒（加入單獨 surrogate 檢查後；之前 28.8 秒）、峰值 RSS 117 MB；另測 100 萬行／327 MB、99 萬筆被拒 → 28.3 秒、35 MB（macOS，`/usr/bin/time -l`） |
| B5 | 容器化 | 已附 Dockerfile，**本機沒有 Docker，未實際 build／run** | 以 Dockerfile 會複製的檔案在空目錄模擬容器指令，`GET /health` 回 200 |

**B1**：`serve` 啟動後用瀏覽器開 `http://127.0.0.1:<port>/`。貼上申請 JSON、選填 Idempotency-Key、送出。所有文字都用 `textContent` 建 DOM，不用 `innerHTML`。

**B2**：快取鍵 = SHA-256（模型名稱〔mock 為 `mock`〕、正規化後的 `claim_id`、`rev`、`description`、`amount`、`currency`），每筆一個 `<鍵>.json`。只快取 `source` 為 `llm` 的結果；快取檔損壞時當作沒命中。

```bash
EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json .venv/bin/python -m expense categorize --expenses expenses.jsonl --employees employees.csv --rates rates.csv --out /tmp/a.jsonl --cache-dir /tmp/expense-cache
```

第一次 `"llm_calls":16`，第二次 `"llm_calls":6`（8 筆 llm 結果命中；C0010、C0015 是 fallback 不快取，各再呼叫 3 次），兩次輸出檔逐位元組相同，stdout 只差 `llm_calls`。

**B3**：`ThreadPoolExecutor` 平行處理，結果依 claim_id 順序收集後才寫檔；mock 每個 claim_id 各自計位置並有鎖，所以任何 N 的結果都和 N=1 相同。

**B4**：逐行讀 binary；自身有效的 `claim_id` 最多 10,000 種（`^C\d{4}$`），去重時每個 claim_id 只保留目前最大版本的那一組（其餘成員只存行號與內容雜湊）；被拒紀錄當下序列化寫進暫存檔，最後依行號與去重結果合併、串流寫到 stdout。

```bash
.venv/bin/python scripts/bench_big.py "$(mktemp -d)" 1000000
```

**B5**：

```bash
docker build -t expense .
docker run --rm -p 18080:18080 expense
```

容器以 `--host 0.0.0.0 --port 18080` 明確啟動，預設 mock 模式（官方 `mock-llm.json`）；真實模式加 `-e EXPENSE_LLM= -e LLM_API_KEY=... -e LLM_MODEL=...`。主機上 `curl http://127.0.0.1:18080/health`。

## 8. 已知限制

- 題目沒有定義 `rates.rejected[]` 元素的欄位，本實作只輸出 `{"row","errors"}`（`employees.rejected[]` 才有題目定義的 `employee_id`）。
- `categorize --out` 與任一輸入檔（含 mock 檔）是同一個檔時，回 `OUTPUT_UNWRITABLE`，避免覆寫輸入檔（題目規定輸入檔不得被修改）。
- 年份接近 9999 時，換算時區或加 30 天可能超出日期範圍：當地日期視為不早於 `spent_on`、期限視為不晚交，不會崩潰。
- JSON 巢狀超過約 990 層時，Python 的 JSON 解析器達到遞迴上限，該行判為 `INVALID_JSON`（LLM 回應判為 `NOT_JSON`）。刻意不放寬遞迴上限：放寬後在 serve 的執行緒裡可能讓程序崩潰。
- `EXPENSE_MOCK_FILE` 有設定但是空字串時，視為「mock 檔不存在」→ 結束碼 1 `MOCK_INVALID`（題目只把「未設定」列為 `LLM_CONFIG_MISSING`）。
- HTTP：`Content-Type` 的參數段必須是 `charset=utf-8`；空段（例如結尾多一個 `;`）視為不支援（415）。body 讀不滿 `Content-Length` 時回 400 `INVALID_JSON`（不記冪等）。

## 9. 使用了哪些 AI 工具，以及用在哪些部分

| 工具 | 用在哪裡 |
|---|---|
| Claude Code（Claude Opus 5.5） | 讀題、拆需求、決定架構與介面、**先寫全部測試**（含官方資料的逐行預期輸出、自備 mock 與輸入）、寫任務單、審查 Codex 的 diff、親自跑全部測試（含 serve 與真實 API）、README、sample-output、打包 |
| Codex CLI（`codex exec`，workspace-write 沙箱） | 依任務單寫 `expense/` 實作讓測試變綠；不改測試、不 commit |
| 執行期 LLM（OpenRouter，`anthropic/claude-haiku-5.5`） | `categorize`／`serve` 的真實模式分類 |

流程：每條需求 Claude 先寫測試並確認紅燈（commit）→ 任務單交給 Codex → Claude 審查、跑全部測試 → 綠燈 commit。紅綠燈證據在 `logs/test-*-red.txt`、`logs/test-*-green.txt`，commit 時序在 `logs/git-log.txt`。

| 任務 | 需求 | 紅燈 | 綠燈 | 審查抓到並修正的問題 |
|---|---|---|---|---|
| 01 | 通用規則＋validate | 143 失敗 | 143 通過 | — |
| 02 | categorize | 73 失敗 | 217 通過 | `LLM_PROVIDER` 空字串會讓真實呼叫全失敗；輸出檔權限變 0600（在任務 03 修正） |
| 03 | audit | 45 失敗 | 276 通過 | 年份 9999 換時區／加 30 天溢位崩潰（先補測試再修） |
| 04 | serve | 60 失敗 | 336 通過 | 409 衝突也要帶 `Idempotent-Replayed: false`（派工前補進測試）；listen backlog 預設 5，並行 20 連線被 RST（退回修正為 128） |
