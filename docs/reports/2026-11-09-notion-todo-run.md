# Notion Todo 單（2026-11-09 上午）

Owner 要把 Notion 上四張 Todo 小單做完。每張單一個 worktree、一個 PR，CI 綠燈並通過獨立審查後 squash merge。決策紀錄在 `2026-11-09-notion-todo-decisions.tsv`。

## 開工前 Owner 決定的事

- SAI-342 的規則文字：核准草稿。
- 順序：先 342，再 347、346、348。
- 完成的定義：依每張單的驗收條件，加上 CI 綠燈、獨立審查、merge。
- Merge：由執行者 squash merge。

## 結果

| 單 | 結果 | PR | 重點 |
|---|---|---|---|
| SAI-342 | SUCCESS | [#135](https://github.com/wade790720/sai/pull/135) | 規則 3：PR 只改自己那張單的 ROADMAP 節點。規則 6：merge 後由架構師跑 Atlas 同步。兩條測試分支 rebase 無衝突。AGENTS.md 從 9039 bytes 變成 9038 bytes。 |
| SAI-347 | SUCCESS | [#136](https://github.com/wade790720/sai/pull/136) | 「其他」不再重複句首，英文句子文法正確，空白鍵可取消單選。第一輪審查 FAIL（找到三個輸入錯誤），修正後第二輪 PASS。 |
| SAI-346 | SUCCESS | [#137](https://github.com/wade790720/sai/pull/137) | 原因在 vite 自動啟動外掛：restart 碰上啟動中的迴圈，會留下一個沒人記得的 runtime。修正前 6/90 失敗，修正後 90/90 與 20/20 全過。故意不停 runtime 時 3/3 失敗。 |
| SAI-348 | SUCCESS（沒有 PR） | — | main 上的 `fd2a2084` 已改掉 Atlas 和 ROADMAP 的舊名稱。只改了 SAI-315 工單內文。 |

## 沒做與後續

- SAI-342：`docs/atlas/README.md:129` 仍寫要跑 `sync_progress.py`，沒寫由誰跑。本單禁止改 Atlas，所以留著。
- SAI-347：Firefox 的空白鍵行為沒驗證（Chromium 已用真的按鍵驗證）。按住空白鍵（重複按鍵）沒處理。
- SAI-346：restart 或切換資料量碰上迴圈的第二次嘗試時，回報可能和實際結果不同。已開 Backlog 單。

## 驗證方式

- 每個 PR 的 CI 三項（Python、UI、candidate-trace）在 merge 前的最後一個 commit 都是綠燈。
- 每個 PR 由另一個 opus 子代理做唯讀審查。審查意見與處理方式記在各 PR 的留言。
- 本機數字的出處寫在各 PR 的說明。
