# 倉庫地圖

| 路徑 | 用途 |
|------|------|
| `sai/runtime/` | SaiCore、事件、PC、learning、review、proposal |
| `sai/models/` | ModelRouter、Providers、secrets |
| `sai/knowledge/` | Knowledge 模型與 ingest |
| `sai/core/` | 較舊核心元件；部分 **LEGACY** |
| `config/` | `sai.yaml`、`models.yaml`（無密鑰） |
| `data/` | 執行期資料（多半 gitignore） |
| `ui/` | React 介面 |
| `docs/source/` | **Canonical** 機器文件 |
| `docs/handbook/` | 人類可讀手冊（本目錄） |
| `docs/content/` | 短敘事（舊／補充） |
| `docs/legacy/` | 遷移後舊 MD，非權威 |
| `scripts/` | validate / bundle / devlog / ingest… |
| `tests/` | pytest |

改行為前先確認：你碰的是 runtime 主路徑還是 LEGACY。
