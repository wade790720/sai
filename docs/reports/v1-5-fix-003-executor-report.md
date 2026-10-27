# V1-5-FIX-003 執行者報告

分支：`fix/v1-5-fix-003`（自 `docs/e2e-full-2026-10-27` 的 `45d84a9` 開出）。這張票單獨一個 commit，不推送，也不進 `main`。

## 做了什麼

兩件都照 Owner 2026-10-27 的做法 A。

1. 「跟你有關」和劃線分開。`UsedLine` 不再因為有 relate 就把劃線清空。`relateView`：有結果是清單；自動跑而沒有結果（含 `invalid_json`、`empty_catalogue`）是 hidden；手動跑而且有 reason 顯示既有的 `relate.error`；手動跑沒有 reason 顯示 `relate.none`。`relate.none` 改成 zh-TW「沒有找到其他跟你有關的資料。」、en「Nothing else in your data relates to this.」。WORLD 還沒跑仍是詢問按鈕。
2. `KnowledgeInspector` 的 `MergeInto`：prop `keep` 改成 `current`，送出 `runtimeKnowledgeMerge(選到的那個, [目前這個])`。成功後先 `onChanged()`，再 `onReveal(選到的那個)`。標籤仍是「合併到…」／「Merge into…」。

瀏覽器（隔離的 `127.0.0.1:5173` 對 `8795`）：從 AlphaFix003 的面板選「合併到… BetaFix003」。面板標題變成 BetaFix003。候選檔最新一列 Alpha 的 `merged_into` 指向 Beta（`cand_c7b5a7b41f54` → `cand_e4974b1f3397`）。查 Alpha 的 id 會導到 Beta。

`CURRENT_STATE` 的 `answer_then_relate.status` 與 `knowledge-candidates.note` 各補一句。狀態沒改。沒有新增 system 鍵。

## 沒做什麼

- 沒有改 Librarian 後端，也沒有改 PERSONAL 自動跑的規則。
- 沒有新的 UI 元件，沒有確認對話，沒有改合併建議清單。
- 沒有改 `POST /v1/knowledge/merge`。
- 沒有改 `m2-highlight.spec.ts`。這份規格在這個分支上是兩個測試（儲存後重載含釘選焦點、下一題顯示 Used 1），兩個都過。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有把票 8.2 的 commit 併進來。那兩個 xfail 仍在這條分支上。
- 沒有 commit 四個 CSS、`.claude/launch.json`、`docs.bundle.json`、`layout-hit-targets` 那條 LOG。
- 沒有在測試裡呼叫真模型。沒有寫真實 `data/`。沒有停、也沒有重開 8787。Playwright 之前那支隔離 runtime 是 10 月 26 日留下的，對候選合併回 404；已換一支現行程式的隔離 runtime 在 8795，瀏覽器合併打的是這一支。
- 沒有 push。沒有開始票 9。

## 要人決定什麼

這張票沒有留下要人決定的事。兩件都按已選的做法 A 做完。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q`：3215 passed，1 skipped，2 xfailed，1089.01s。那兩個 xfail 是 `test_a_verified_quote_is_kept_on_the_candidate` 與 `test_a_personal_question_hints_at_the_other_domain`，屬於票 8.2，這張票沒有動。
- `npx vitest run --dir src`（ui）：36 files，201 passed。裸的 `npx vitest run` 會把 Playwright 的 e2e 規格也載進來，所以這次用 `--dir src`，和 `package.json` 的 `test` 一樣。
- `npx vite build`（ui）：成功，1.99s。既有的 500 kB chunk 警告還在。

Playwright（隔離 runtime，沒有打 8787）：`m2-highlight.spec.ts` 兩個測試與 `m7-sandbox.spec.ts` 共 3 passed，47.8s。m7 在有結果時同時看到「Related to you (n)」和「Used n of your highlights」。
