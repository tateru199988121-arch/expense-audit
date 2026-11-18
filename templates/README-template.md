# <工具名稱>：<一句話說明>

<!-- 開考後複製成根目錄 README.md。章節順序以題目「交付要求」為準，下面是模擬考的順序，題目不同就照題目改。
     每個指令都要原樣執行過；每個引用的檔案都要在 zip 裡。 -->

## 1. 執行方式

```
CMD = .venv/bin/python -m <套件>
```

一律在專案根目錄執行。stdout 只輸出題目規定的 JSON（UTF-8、中文不跳脫）；日誌與錯誤寫 stderr。

| 子指令 | 用途 | 結束碼 |
|---|---|---|
| `CMD <子指令> ...` | | |

## 2. 環境需求

- Python 3.9 以上（開發與測試：macOS、Python <版本>）。
- 測試與 mock 模式完全離線；只有真實模式需要網路與金鑰。
- 依賴固定版本列在 `requirements.txt`。

## 3. 安裝步驟（從乾淨環境開始）

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

真實 LLM 設定（可選）：`cp .env.example .env` 後填值。程式只讀目前工作目錄的 `.env`。

| 變數 | 說明 |
|---|---|
| `LLM_API_KEY` | 金鑰 |
| `LLM_MODEL` | 模型名稱 |
| `LLM_PROVIDER` | `anthropic`（預設）或 `openai`（也適用 OpenAI 相容端點） |
| `LLM_BASE_URL` | 自訂端點，通常留空 |

## 4. 功能的指令範例與實際輸出

### 需求對照表

| 需求（題目原文） | 實作 | 測試 | 實際輸出 |
|---|---|---|---|
| | | | `sample-output/...` |

### 功能 1

```bash
<指令>
```

```json
<實際輸出，從 sample-output 複製>
```

**真實 API 主流程**（凍結前執行；<端點>、模型 `<model>`、約 <N> 秒）：

```json
<實際輸出>
```

## 5. mock 模式用法

## 6. 跑測試的單一指令

```bash
.venv/bin/python -m pytest -q
```

不需網路與金鑰。目前結果：`<N> passed`（見 `logs/test-*.txt`）。

| 測試檔 | 涵蓋 |
|---|---|
| | |

## 7. 完成的加分項

| 編號 | 內容 | 用法 | 證據 |
|---|---|---|---|
| | | | `sample-output/bonus/...` |

## 8. 已知限制

- <題目沒講清楚、實作做了選擇的地方，逐條寫>
- <未完成的項目老實寫「未完成」>

## 9. 使用的 AI 工具與用途

| 角色 | 工具 | 做了什麼 |
|---|---|---|
| 規劃、測試與審查 | Claude Code | 拆需求、決定架構與介面、先寫全部測試（紅燈）、寫任務單、審查 diff、親自重跑測試、README、打包；另開唯讀 agent 做兩次獨立驗收 |
| 實作 | Codex CLI（`codex exec`，workspace-write 沙箱） | 依任務單實作產品程式碼讓測試變綠，不改測試 |

**設計（<Pipeline／MVC／…>）**：<為什麼選這個架構，一句話>

```
<資料流程圖>
```

**紅綠燈紀錄**（commit 歷史見 `logs/git-log.txt`）：

| 需求 | 紅燈 commit | 綠燈 commit | 證據 |
|---|---|---|---|
| | | | `logs/test-NN-red.txt`、`logs/test-NN-green.txt` |

**驗收抓到的問題**：
