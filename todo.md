# TODO：AI 工程師實作考試

目前狀態：模擬考 expense 第二次驗收 98–99 分；正在修驗收問題（任務 08：macOS 埠衝突偵測、CSV 含 NUL／CR、單獨 surrogate）。

考試：2026/11/22（日）08:15–15:00，提早 10 分鐘到。工作規則見 CLAUDE.md。
做完一項立刻改成 `[x]`，並跟著那段改動一起 commit。

## 考前（11/17–11/21）

- [x] 寫好 CLAUDE.md 與 todo.md，建 git repo 並第一次 commit
- [x] 確認 Codex CLI 可用（`codex --version` → 0.169.0）
- [x] 試跑一次 `codex exec -C "$PWD" -s workspace-write -o logs/codex-test.md "回覆 OK"`，確認登入與額度（11/17 通過：gpt-6.1-sol，回覆 OK）
- [ ] Claude Code、Codex 用自己帳號登入，確認可用
- [x] 確認 `python3 --version`、`node -v`、`npm -v` 都有版本號（11/17：Python 3.9.6、node 26.13.0、npm 11.20.0）
- [x] 練一次：`python3 -m venv .venv` → `.venv/bin/pip install openai anthropic google-genai python-dotenv pytest`
- [x] 骨架備好：空白 `.env`（權限 600）、`data/raw/`、`logs/`、`handoff/`、`tests/`、`package.sh`、`templates/README-template.md`、`templates/codex-task-template.md`、`scripts/check_env.sh`、`scripts/smoke_llm.py`（11/18 用舊 Key 試跑成功）。`LLMClient` 介面看題目再寫（參考 tag `mock-actions-2026-11-17` 的 `actions/llm.py`）
- [x] 練一次接力（11/17 模擬考 `actions`，99／100，見 `檢討-2026-11-17-模擬考.md`）：Claude 寫測試（紅）→ 任務單 → Claude 用 `codex exec` 派工 → Codex 實作（綠）→ Claude 審查 → 勾 todo → commit
- [ ] 筆電 email 登入，確認能收信、下載附件（資料與 API Key 現場寄送）
- [x] 開考前封存模擬考產物（11/17 已封存到 git tag `mock-actions-2026-11-17`）（`actions/`、`tests/`、`README.md`、`mock/`、`sample-output/` 等），資料夾只留 CLAUDE.md、todo.md、檢討檔、package.sh；todo.md 的時間表、需求表、加分表重置成空白
- [x] `.env` 位置定案：專案根目錄 `.env`（已建空白範本，當天 `open -e .env` 直接填）
- [ ] 考前兩天不重度演練

## 考試當天早上

- [ ] 帶：身分證或健保卡、筆電、電源線、外套
- [ ] 確認 Claude Code 與 Codex 額度
- [ ] 手機熱點可用

## 考場時間表（以 120 分鐘計，實際時間不同就等比例縮放）

開始鐘點：`18:44`（11/18 grok 模擬考第二回 `expense`，時限 4 小時 → 22:44 交；時間表分鐘 ×2）

| 分鐘 | 動作 | 過關條件 | 完成 |
|---|---|---|---|
| 0–8 | 記開始鐘點；`.venv` 已備好（`.venv/bin/pip install -r requirements.txt` 確認）；讀信、資料存 `data/raw/`；`open -e .env` 填 Key → `scripts/check_env.sh` → `.venv/bin/python scripts/smoke_llm.py`（存 `logs/real-api-00.txt`）；讀題兩遍 | 真實呼叫成功，能不看題目講出每條必做項 | [x] |
| 8–12 | 題目全文貼給 Claude，核對需求表與架構選擇 | 需求表與題目逐條對上，架構已決定 | [x] |
| 12–40 | 逐條需求：Claude 寫測試（紅）→ commit → `codex exec` 派工 → Codex 實作（綠）→ Claude 審查 → 勾 todo → commit | L1：真實輸入跑出正確輸出 | [x] |
| 40–60 | 補齊必做與異常處理（同樣先測試），README 初版，跑 `package.sh` | L2：`package.sh` PASS | [x] |
| 60–65 | 第一次驗收（開新 Claude 對話，唯讀）；決定加分項順序（分高、省時先做） | 拿到問題清單 | [x] |
| 65–95 | 修阻斷問題，依序做加分項，每項先測試、通過就 commit | 每項有測試、README 有一列 | [x] |
| 95–105 | 凍結：真實 API 跑主流程、`--help` 全跑、README 定稿、第二次驗收 | L3 | [ ] |
| 105–112 | 只修會讓評審跑不起來的問題 | `package.sh` PASS | [ ] |
| 112–120 | 提交，確認成功，截圖 | 看到成功畫面 | [ ] |

## 需求表（開考後由 Claude 填）

架構：Pipeline（讀檔→驗證→去重→LLM 分類→換匯稽核→輸出）＋ serve 用 MVC（路由只判定狀態碼，邏輯在核心）。Python 3.9 標準庫（http.server、decimal、zoneinfo）＋ 固定版本 tzdata；LLMClient 介面（real／mock）由建構子注入。
`.env` 位置：專案根目錄 `.env`（程式不自動載入；README 用 `set -a; . ./.env; set +a`）
真實 API：OpenRouter（openai 相容），`logs/real-api-00.txt` 18:48 通過；`.env` 從 ~/Documents/ai工程師/exam-workspace/.env 複製

| # | 需求（照抄題目） | 測試檔 | 紅燈 | 綠燈 | commit |
|---|---|---|---|---|---|
| 0 | G1–G11 通用（參數 exit 2、stdout/stderr、G4 JSON、G5 正規化、G6/G7 讀檔、G9 錯誤碼） | tests/test_common.py | [x] | [x] | [x] |
| 1 | 功能 1：`validate --expenses --employees --rates`（共用規則 A/B/C、去重） | tests/test_validate.py | [x] | [x] | [x] |
| 2 | 功能 2：`categorize ... --out`（LLM 驗證、重試 3 次、規則降級、mock） | tests/test_categorize.py | [x] | [x] | [x] |
| 3 | 功能 3：`audit ... --categories`（換匯四捨五入、三種違規、排序） | tests/test_audit.py | [x] | [x] | [x] |
| 4 | 功能 4：`serve --port --employees --rates [--host]`（狀態碼順序、冪等） | tests/test_serve.py | [x] | [x] | [x] |
| 5 | 交付：README 9 節、`.env.example`、資料檔、`mock/extra-mock.json`＋輸入、`sample-output/` 5 檔 | tests/test_delivery.py | [x] | [x] | [x] |

## 加分項（必做全綠後才開始）

| # | 加分項 | 分數 | 預估時間 | 測試 | 完成 |
|---|---|---|---|---|---|
| B1 | 網頁介面 `GET /` | 5 | 20 分 | tests/test_web.py | [x] |
| B3 | `--workers N` | 3 | 15 分 | tests/test_bonus.py | [x] |
| B2 | `--cache-dir` | 3 | 20 分 | tests/test_bonus.py | [x] |
| B4 | 大檔串流 validate | 3 | 20 分 | scripts/bench_big.py | [x] |
| B5 | Dockerfile | 2 | 10 分 | 手動 build/run | [ ] 已附，本機無 Docker 未實測 |

## 交件前檢查（沒做到不准交）

- [x] 開始鐘點有記
- [x] 開考時真實 API 呼叫有存檔；凍結前真實主流程輸出已貼進 README
- [x] 每個子指令跑過 `--help`；README 每個指令原樣執行過
- [x] 全部測試一行跑完全綠，輸出存 `logs/`
- [x] 沒有 Key、沒有網路也能跑（fake 模式）
- [ ] README：需求對照表、設計 5 行 + 流程圖、加分項一節、AI 協作紀錄、未完成項老實寫
- [x] README 從零建 venv 的指令可用
- [ ] 交付包只用 `package.sh` 產生；不含 `.venv/`、`.env`、CLAUDE.md、todo.md、`handoff/`
- [ ] `git status` 乾淨，todo.md 已勾到最新
- [ ] 最後 8 分鐘沒有改程式
