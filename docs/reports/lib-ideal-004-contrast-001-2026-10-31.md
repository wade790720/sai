# LIB-IDEAL-004-CONTRAST-001 執行報告（2026-10-31）

## 做了什麼

- 選定方向 **(1) 本機對比子句標記**：讀過 `sai/runtime/support.py` 後，不用改提示詞。
- 引文經 `_parts` 分出 contrast（「不是 Y」／「而不是 Y」／`not Y`），且主張每一子句都對到 kept（kind K，說的是 X）時，`local_checks` 加上 `quote_contrast_x` 標記（`result=pass`，本身不是失敗）。
- `combine`：模型給 CONTRADICTED、本機無確定失敗、且有 `quote_contrast_x` 時，改為 NEUTRAL，`set_by=contrast`。本機檢查仍只降不升；不會產生新的 ENTAILED。
- `SUPPORT_VERSION`：`support/3` → `support/4`（讀舊結果會重跑本機檢查與合併）。
- 單元測試：P66／P67／英文 correction 的 X 主張；Y 主張仍為確定 CONTRADICTED。

## 沒做

- 未改提示詞（方向 2）。
- 未改「本機檢查只降不升」原則，未新增 ENTAILED 路徑。
- 未跑真模型 `eval_support --live --spawn`（需驗證者；避免動 Owner :8787 與真實 `data/`，且不占用 Qwen 額度）。
- 未改 UI、SPEC、ROADMAP、handbook 05-tester。

## 需要決定／驗證者

- 真模型量測：`python scripts/eval_support.py --live --spawn --env-file <.env.local>`，確認 P66／P67 最後不是 CONTRADICTED、非 ENTAILED 金標不變成 ENTAILED、錯誤率不大於約 9.8%。
- 完整 pytest（xdist）與 UI build：本票無 UI；執行者跑了 support 單測與 `pytest -q -m quick`。

## 驗證

| 指令 | 結果 |
|---|---|
| `pytest -q tests/knowledge/test_lib_ideal_004_support.py` | 54 passed |
| `python scripts/eval_support.py`（本機） | 15／102 = 0.147；gold ENTAILED→CONTRADICTED：0（與 support/3 相同） |
| `pytest -q -m quick` | 470 passed, 11 skipped, 3750 deselected；1 failed = `tests/ui/test_attachment_composer_003d.py`（worktree 缺 `typescript` 套件，與本票無關） |
| `python scripts/validate_docs.py` | PASS |
| vitest / vite build | 未跑（本票無 UI） |

### Mock 行為（P66／P67）

- 本機：UNCHECKED
- 模型 CONTRADICTED → 最後 NEUTRAL，`set_by=contrast`
- 模型 ENTAILED → 仍 ENTAILED
- P72（Y 主張）：仍 CONTRADICTED（無 `quote_contrast_x`；本機 negation 確定失敗）

## 測試指引：無
