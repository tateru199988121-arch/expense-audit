"""Self-contained, text-only UI for the single-claim HTTP endpoint."""


HTML = """<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>報銷申請分類</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 54rem; margin: 2rem auto;
       padding: 0 1rem; color: #172b3a; background: #f7f9fb; }
label { display: block; margin-top: 1rem; font-weight: bold; }
textarea, input, button { box-sizing: border-box; font: inherit; padding: .65rem; }
textarea { width: 100%; min-height: 20rem; font-family: monospace; }
input { width: 100%; } button { margin-top: 1rem; cursor: pointer; }
table { width: 100%; border-collapse: collapse; background: white; }
th, td { padding: .65rem; border: 1px solid #ccd5dd; text-align: left; }
td, pre, li, p { overflow-wrap: anywhere; white-space: pre-wrap; }
#result { margin-top: 1.5rem; } button:disabled { cursor: wait; }
</style>
</head>
<body>
<h1>報銷申請分類</h1>
<p>貼上單筆申請 JSON，送出後即可查看分類結果。</p>
<form id="claim-form">
<label for="claim">申請 JSON</label>
<textarea id="claim" spellcheck="false">{
  "claim_id": "C0001",
  "rev": 1,
  "employee_id": "E001",
  "spent_on": "2026-11-02",
  "submitted_at": "2026-11-03T09:00:00+08:00",
  "amount": "100",
  "currency": "TWD",
  "description": "午餐",
  "receipt_no": null
}</textarea>
<label for="idempotency-key">Idempotency-Key（選填）</label>
<input id="idempotency-key" type="text" autocomplete="off">
<button id="submit" type="submit">送出分類</button>
</form>
<section id="result" aria-live="polite" aria-busy="false"></section>
<script>
"use strict";
const form = document.getElementById("claim-form");
const textarea = document.getElementById("claim");
const keyInput = document.getElementById("idempotency-key");
const button = document.getElementById("submit");
const result = document.getElementById("result");

function asText(value) {
  if (value === null) return "null";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function append(parent, tag, value) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = asText(value);
  parent.appendChild(element);
  return element;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  result.replaceChildren();
  append(result, "p", "分類中…");
  result.setAttribute("aria-busy", "true");
  button.disabled = true;
  try {
    const headers = {"Content-Type": "application/json; charset=utf-8"};
    if (keyInput.value !== "") headers["Idempotency-Key"] = keyInput.value;
    const res = await fetch("/v1/categorize", {
      method: "POST", headers: headers, body: textarea.value
    });
    const raw = await res.text();
    let data;
    let parsed = false;
    try {
      data = JSON.parse(raw);
      parsed = true;
    } catch (error) {
      // Display the original response text below.
    }
    result.replaceChildren();
    append(result, "p", "狀態碼 " + res.status);
    const replayed = res.headers.get("Idempotent-Replayed");
    if (replayed !== null) append(result, "p", "Idempotent-Replayed: " + replayed);
    if (!parsed || data === null || typeof data !== "object" || Array.isArray(data)) {
      append(result, "pre", raw);
      return;
    }
    if (res.ok) {
      append(result, "p", "claim_id: " + asText(data.claim_id));
      append(result, "p", "attempts: " + asText(data.attempts));
      const table = append(result, "table");
      const heading = append(append(table, "thead"), "tr");
      const row = append(append(table, "tbody"), "tr");
      for (const field of ["category", "merchant", "confidence", "needs_review", "source", "failures"]) {
        append(heading, "th", field).scope = "col";
        const value = field === "failures" && Array.isArray(data.failures)
          ? (data.failures.length ? data.failures.join(", ") : "（無）") : data[field];
        append(row, "td", asText(value));
      }
    } else {
      append(result, "p", "error: " + asText(data.error));
      append(result, "p", "details:");
      const details = Array.isArray(data.details) ? data.details :
        (data.details === undefined || data.details === null ? [] : [data.details]);
      if (details.length) {
        const list = append(result, "ul");
        for (const detail of details) append(list, "li", asText(detail));
      } else {
        append(result, "p", "（無）");
      }
    }
  } catch (error) {
    result.replaceChildren();
    append(result, "p", "網路或回應處理錯誤: " + asText(error.message || error));
  } finally {
    button.disabled = false;
    result.setAttribute("aria-busy", "false");
  }
});
</script>
</body>
</html>
"""
