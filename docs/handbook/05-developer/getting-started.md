# 開發者上手

## 讀這四份再改程式

1. `AGENTS.md`  
2. `docs/source/SPEC.yaml`  
3. `docs/source/CURRENT_STATE.json`  
4. 最近 `docs/source/LOG.jsonl`  

架構決策：`docs/source/DECISIONS.json`。

## 本機常見指令

```bat
python scripts/validate_docs.py
python scripts/build_docs_bundle.py
python -m sai.runtime.server --live-prefer
cd ui && npm run dev
```

金鑰：`/settings` 或 `.env.local`（gitignore）。

## 完成工作時

IMPLEMENT → VERIFY → UPDATE CURRENT_STATE → APPEND LOG → VALIDATE DOCS → REPORT

詳見 AGENTS.md。
