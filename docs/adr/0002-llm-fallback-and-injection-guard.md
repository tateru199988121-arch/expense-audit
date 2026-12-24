# ADR-0002：LLM 嚴格驗證、錯誤分類退避重試與語意交叉檢核

- 狀態：已採用
- 日期：2026-12-22

## 背景

費用分類直接決定後續稽核適用的金額上限（例如 `meal` 每日上限 1,500 元，而 `software` 單筆上限 10,000 元）。LLM 本身可能回傳非 JSON、缺漏欄位、遭遇暫時性限流，或被申請描述中的 Prompt 注入誘導至更高限額的類別。

## 決策

1. **啟動期供應商驗證**：`make_llm`／`RealLLM.__init__` 立即驗證 `LLM_PROVIDER in ("openai", "anthropic")`，避免設定拼錯時靜默全量降級。
2. **錯誤分類與指數退避**：區分永久認證錯誤（401／403，不重試立即降級）與可重試暫時性錯誤（429／5xx／逾時），重試間加入指數退避與抖動（jitter）。
3. **Token／成本／延遲觀測**：每次呼叫擷取 `input_tokens`、`output_tokens`、`latency_ms` 與估算 `cost_usd`，可透過 `categorize --log <檔>` 輸出結構化 JSONL 供追蹤。
4. **語意交叉檢核（Prompt 注入提額防護）**：當 LLM 通過 JSON Schema 驗證但分類結果與 `description`／`merchant` 的規則語意衝突、且將類別從低限額提升至高限額（如 `meal → software`、`office → lodging`）時，強制將 `needs_review` 設為 `true` 交由人工覆核。
5. **離線模擬評測集**：以 `eval/dataset.jsonl`（LLM 回應為預先寫好，未呼叫真實模型）與 `eval/run_eval.py` 回歸驗證後處理規則；真實模型的準確率與攔截率尚未量測。

## 影響

- 防止單靠 Prompt 指令防禦失效所造成的財務上限繞過。
- 成本估算表為本地靜態估算值，隨供應商定價調整須定期維護；交叉檢核採保守策略，在混合描述下可能略微提高人工覆核率。
