# 倉庫地圖

| 路徑 | 用途 |
|------|------|
| `sai/runtime/` | SaiCore、事件、Personal Context、Outcome、每週回顧 |
| `sai/models/` | ModelRouter、Providers、secrets |
| `sai/knowledge/` | Knowledge 模型與 ingest |
| `sai/core/` | 較舊核心元件，部分 **LEGACY** |
| `config/` | `sai.yaml`、`models.yaml`（無金鑰） |
| `data/` | 執行期資料（多半 gitignore） |
| `ui/` | React 介面 |
| `docs/source/` | **Canonical** 機器文件 |
| `docs/handbook/` | 人類可讀手冊（本目錄） |
| `docs/reports/` | 工作報告、設計稿、計畫，證據不放這裡（見[如何改文件](working-with-docs.md)） |
| `scripts/` | validate / bundle / devlog / ingest… |
| `tests/` | pytest |

改行為前先確認：你碰的是 runtime 主路徑還是 LEGACY。

## Router 呼叫契約

`generate_request(request, provider="X", allow_fallback=False)` 只可呼叫 X，`generate()` 包裝與 SaiCore 開發模式補救也要遵守。`only_providers` 是額外白名單，不能覆蓋隱私篩選或擴大 pin。指定服務不可用時處理既有錯誤，不另找服務。Library Reorg 與 Jobs 繼續傳入各自的 `only_providers`，並先檢查 consent / grant。

回歸：`python -m pytest tests/test_router_provider_pinning_25.py tests/test_model_chain_001.py tests/knowledge/test_library_reorg.py tests/knowledge/test_library_jobs.py -q`。測試用合成 adapter 記錄實際呼叫，並保留 suite 的暫存 SAI_ROOT、移除金鑰與禁止外連防護。契約：SPEC `model_chain.allow_fallback`、ADR-077。Owner 決定：OQ-035 / SAI-ROUTER-PINNING-025。
