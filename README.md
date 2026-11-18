# expense：費用報銷稽核工具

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

（待填）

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

## 7. 完成的加分項

（待填）

## 8. 已知限制

- 題目沒有定義 `rates.rejected[]` 元素的欄位，本實作只輸出 `{"row","errors"}`（`employees.rejected[]` 才有題目定義的 `employee_id`）。
- `categorize --out` 與任一輸入檔（含 mock 檔）是同一個檔時，回 `OUTPUT_UNWRITABLE`，避免覆寫輸入檔（題目規定輸入檔不得被修改）。
- 年份接近 9999 時，換算時區或加 30 天可能超出日期範圍：當地日期視為不早於 `spent_on`、期限視為不晚交，不會崩潰。
- HTTP：`Content-Type` 的參數段必須是 `charset=utf-8`；空段（例如結尾多一個 `;`）視為不支援（415）。body 讀不滿 `Content-Length` 時回 400 `INVALID_JSON`（不記冪等）。

## 9. 使用了哪些 AI 工具，以及用在哪些部分

（待填）
