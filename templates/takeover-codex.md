# Codex 全面接手（Claude 額度用完時）

你現在接手一場進行中的上機考試。Claude（原本負責思考、寫測試、審查、commit）已經不能用，從現在起由你一人完成全部工作，包括 commit。

## 先讀，再動手（照順序）

1. `CLAUDE.md`：工作規則。你現在同時是「思考」和「工人」：仍然**先寫測試、看到紅燈、再寫實作、綠燈後 commit**。
2. `todo.md`：開始鐘點、時間表、需求表、加分表、交件前檢查。最上方「目前狀態」那行就是做到哪裡。
3. `git log --oneline | head -30`：最近完成了什麼。
4. `ls -t handoff/ | head -5`：最新的任務單，看最後一張有沒有做完。
5. 題目原文：`data/raw/` 底下的 `.md` 檔。

讀完後先用 5 行以內回報：目前完成到哪、還剩什麼、你打算先做哪三件事、預計各花多久。等我回「開始」再動手。

## 規則（不可違反）

- 一律用 `.venv/bin/python`；不准 pip install 到全域、不准連網裝新套件（需要時先問我）。
- 不准改既有測試讓它變綠；不准依特定 id 或內文寫死答案。
- 每完成一個段落就：`.venv/bin/python -m pytest -q` 全綠 → 勾 `todo.md` → `git commit`（訊息格式照 `git log` 既有的 `test:`／`feat:`／`fix:`／`docs:`）。不 push。
- 需要綁 port 的測試（serve、web）在沙箱會失敗：向我申請在沙箱外執行（`on-request`），不要跳過、不要改測試。
- 不准使用 `--dangerously-bypass-approvals-and-sandbox`。
- 最後 8 分鐘不改程式；交件前只用 `NAME=tateru ./package.sh` 產生 zip，把完整路徑告訴我。
- 時間不夠時的優先順序：讓評審跑得起來（README 指令、package.sh PASS）> 必做功能正確 > 測試 > 加分項。做壞的加分項 10 分鐘內修不好就 `git revert`。
