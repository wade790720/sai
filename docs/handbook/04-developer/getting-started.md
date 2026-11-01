最後對照程式碼：2026-10-25，基線 8807db6

# 開發者上手

## 開工先讀兩份

1. `AGENTS.md`
2. `docs/source/BRIEF.md`（自動產生的摘要：版本、階段、優先事項、系統狀態、各份文件在哪）

SPEC、CURRENT_STATE、DECISIONS 已拆成一個部分一個檔（`docs/source/spec/`、`state/`、`decisions/`），原檔名只是索引。不要整份讀，只讀這張票要的部分：

```bat
python scripts/ctx.py spec <key>
python scripts/ctx.py state <key>
python scripts/ctx.py adr <id>
python scripts/ctx.py log --task <id> --n 5
```

## 本機常見指令

```bat
python scripts/validate_docs.py
python scripts/build_docs_bundle.py
python -m sai.runtime.server --live-prefer
cd ui && npm run dev
```

## 金鑰

1. 開啟 V4 首頁 `/`。
2. 在 dock 點「設定」。
3. 在「模型金鑰」一節輸入金鑰。

runtime 把金鑰寫進 `.env.local`（gitignore）。瀏覽器不保存金鑰。你也可以直接編輯 `.env.local`。舊的設定頁已移除（見 [Legacy 路徑](../03-architecture/legacy.md)）。

## 文件入口

開發版的文件入口在 `/?view=docs`。`/next` 會轉回 `/`，並保留查詢字串。

## 完成工作時

IMPLEMENT → VERIFY → UPDATE CURRENT_STATE → APPEND LOG → VALIDATE DOCS → REPORT

詳見 AGENTS.md。
