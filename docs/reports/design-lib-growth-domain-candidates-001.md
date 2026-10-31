# 設計草稿：LIB-GROWTH-DOMAIN-CANDIDATES-001

**狀態：** 已實作於分支 `fix/lib-growth-domain-candidates-001`（成長只建候選；整理定正式 domain）。  
**Worktree：** `Sai-worktrees/lib-growth-domain-candidates-001` · 分支 `fix/lib-growth-domain-candidates-001`（目前仍追 origin/main）。  
**作者：** Cursor session3 · 2026-10-31

GateGuard facts for this new file:
1. Callers: none in code. Human/agent read-only draft before implementation; same role as other `docs/reports/*` design/handover notes. Implementation will start from Notion ticket + this draft.
2. Search: no prior `design*lib*growth*candidates*` or `design-lib-*.md` in this worktree `docs/reports`.
3. Data: none. Markdown prose only; no JSONL/YAML reads or writes.
4. User instruction: 「CANDIDATES-001 可以先開 worktree 讀資料、寫設計，本票上 main 前不要 commit 程式。」

## 問題（票）

CAP-001 後 `MAX_DOMAINS=8` 算全部 active domain。診斷基準成長 68/98 時，成長用 concept 標題先建滿 8 個 domain，整理的 40 個大分類有 31 個只能「需要架位」，64 份來源未分類。誰先長 domain 誰佔位。

## 裁定複述

- **(a)** 成長不建正式 domain，只建「候選」（concept 標題的 domain 訊號）。正式 8 個只由整理決定；整理可拿候選當材料。
- **(b)** 過渡：成長先前已建的正式 domain，整理可提議合併／改名騰位（「併入 X，原名 Y」）。
- Owner 確認過的 domain／架位不自動動；不調高 MAX_DOMAINS；不放寬合併門檻。

## 現況地圖

| 元件 | 路徑 | 現況 |
|---|---|---|
| 上限 | `library_reorg.MAX_DOMAINS = 8` | 全部 active domain 一個數字 |
| 成長建架 | `domain_formation.evaluate_source_growth` → `_form` | concept 標題 → `existing_domain_label` → 樹未滿就建 **正式** domain／signal |
| 訊號 | `domain_signal.DomainSignalStore` | 已有訊號列；形成路徑仍會落成 shelf domain |
| 整理 | `library_reorg._nearest_shelf` / accept | 超限 → `needs_shelf`；合併條件同 CAP（同 key 或核心字全含且 ≥2 字） |
| 合併門檻 | `lexical_bridge.core_overlap` + `GENERIC_HEAD_WORDS` | 「拿不準就不合併」；兩字門檻代價已接受 |

切入點：`evaluate_source_growth`（約 195）與 `_form`（約 406）在成長路徑上**停止寫正式 shelf domain**，改只寫候選訊號；整理側讀候選出正式 domain 提議。聊天回合成長（`evaluate_turn`）應一併只建候選。

## 建議資料形狀

候選不是新的 Knowledge 節點，而是 domain 訊號的一種狀態／來源：

- 成長寫入：`DomainSignal`（或同 store 的 row）標 `kind=candidate` / `origin=growth`，**不**呼叫給 domain code 的路徑、**不**佔 `MAX_DOMAINS` 名額。
- 整理讀取：catalogue／prompt 可列候選 label（有次數／來源數更好），模型或本地規則提議正式 domain；接受時才占碼。
- `needs_shelf`：候選本身可標「需要架位」狀態，仍不佔位（票驗收原文）。
- 過渡 (b)：既有成長建出的 **正式** domain（非 Owner 確認）可進 reorg 提議 `merged_from`／改名；Owner 確認過的不動。

開放點（實作前跟 Fable 確認一次）：

1. 候選存在哪：沿用 `domain_signals` 加欄位，還是獨立 `domain_candidates.jsonl`？傾向沿用 store + 狀態欄。
2. 基準驗收「未分類降到個位數」依賴 GRANT-001 上 main 後真成長；設計階段不跑 Qwen。

## 測試計畫（實作時先寫會失敗的）

1. 成長後：無新正式 domain code；有候選訊號；`MAX_DOMAINS` 名額不變。
2. 樹已有 8 個正式 domain 時成長：仍可累積候選，不擋成長本身。
3. 整理可從候選提出正式 domain；接受後占一碼。
4. 成長舊正式 domain：可提議併入／改名；Owner 架位拒絕自動動。
5. 合併門檻不倒退（單字重疊 → 需要架位）。

## 不做

- 不調 `MAX_DOMAINS`、不放寬金標／合併字數。
- 本檔先留在 worktree；ACTIVATE 上 main 前不 commit 任何程式。設計稿若要進 repo，等實作票一起或 Owner 點頭再加。

## 下一步

1. ACTIVATE 合 main。  
2. rebase `fix/lib-growth-domain-candidates-001`。  
3. 先測後改 `domain_formation` + `library_reorg` 讀候選。  
4. mock 綠後再跑基準 classify（Qwen 免費額度）。
