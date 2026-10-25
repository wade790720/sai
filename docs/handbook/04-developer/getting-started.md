最後對照程式碼：2026-10-25，基線 8807db6

# 開發者上手

## 讀這四份再改程式

1. `AGENTS.md`
2. `docs/source/SPEC.yaml`
3. `docs/source/CURRENT_STATE.json`
4. 最近的 `docs/source/LOG.jsonl`

架構決策在 `docs/source/DECISIONS.json`。

## 本機常見指令

```bat
python scripts/validate_docs.py
python scripts/build_docs_bundle.py
python -m sai.runtime.server --live-prefer
cd ui && npm run dev
```

## 金鑰

1. 開啟 V4 首頁 `/next`。
2. 在 dock 點「設定」。
3. 在「模型金鑰」一節輸入金鑰。

runtime 把金鑰寫進 `.env.local`（gitignore）。瀏覽器不保存金鑰。你也可以直接編輯 `.env.local`。舊的 `/settings` 頁是 Legacy（見 [Legacy 路徑](../03-architecture/legacy.md)）。

## 文件入口

開發版的文件入口在 `/next?view=docs`（SPEC `dev_docs_portal`）。

## 完成工作時

IMPLEMENT → VERIFY → UPDATE CURRENT_STATE → APPEND LOG → VALIDATE DOCS → REPORT

詳見 AGENTS.md。
