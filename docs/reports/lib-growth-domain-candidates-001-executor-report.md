# LIB-GROWTH-DOMAIN-CANDIDATES-001 執行報告

分支：`fix/lib-growth-domain-candidates-001`（worktree）。Rebase 於 main `8d1951e`。未碰 Owner runtime `:8787`、未寫真實 `data/`。

## 做了

- 成長（`evaluate_source_growth`）只寫 DomainSignal 候選（`kind=candidate` / `origin=growth`），不建正式 DomainCandidate、不佔 `MAX_DOMAINS`。
- 整理讀候選進 prompt；可從候選提議正式架位；`needs_shelf` 候選有自己的 status、不佔位。
- 過渡 (b)：成長先前建出、未 Owner 確認的 domain 可提議改名／合併（「併入 X，原名 Y」），改名重用架號。

## 沒做

- 未調高 `MAX_DOMAINS`、未放寬金標／合併字數。
- 未跑真模型基準（第 6 輪等上 main）。
- 未改 ROADMAP / handbook `00`/`01`/`05-tester` / `validate_docs.py` / `dev-docs`。

## 需要決定

- 無。

## 修正回合 1（2026-11-01，Architect Review 退回）

1. **獨立性（ADR-086）搬到候選形成層**：新增 `DomainFormationService.form_from_growth_candidate`；成長只累積 signal，正式 DomainCandidate 由此（候選／整理晉升）用獨立性鍵計數——同一文件多版本算一份、要兩份文件才成立。三個紅測（`test_domain_formation_counts_one_document_once`、`test_domain_formation_needs_two_documents_not_two_versions`、`test_domain_groups_are_served_resolved_and_stored_raw`）改在該層驗同樣情境；`test_world_001b` 獨立性三測同步。
2. **過渡 (b) 拿不準就不合併**：拿掉 `_growth_rename_target` 的 `return renamable[0]`；只在概念鍵相同或核心字重疊（CAP-001 同門檻）時對「成長建的 DomainCandidate」提議改名，否則 `needs_shelf`。整理建的／confirmed／Owner 架位不可改名。滿樹時優先對相關成長架改名，再才 nearest merge。`test_acceptance_2026_10_29_code_exhaustion` 恢復 needs_shelf；新增無關改名回歸測。

## 驗證

| 命令 | 結果 |
|---|---|
| 本票相關 pytest（candidates / cap / world_001b / intake independence / 10-29 acceptance） | 59 passed（修正後） |
| `pytest -q -m quick` | 491 passed, 1 skipped |
| `python scripts/validate_docs.py` | PASS |

## 測試指引

測試指引：無（無可見 UI 變更；行為在成長／整理後端）。
