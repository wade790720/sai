# 交接報告：SAI 工程開發收尾，工程開發轉給 Cursor（2026-10-31）

給 Owner。一頁，三件事：現在在哪裡、Cursor 接下來照什麼順序做、你要做什麼。

## 一、現在在哪裡

main：`5b369fd` 之後加這份報告與 ROADMAP 更新。SAI 工程開發（Claude）今天最後推上 main 的是 LIB-GROWTH-DOMAIN-CAP-001 與 WORLD-ROUTE-PROVIDER-BIND-001，交接文件 `docs/reports/handover-sai-engineering-2026-10-31.md` 一起上了。它的 worktree 與分支全部清掉，session 已封存。

這兩天上 main 的票（都 Done）：AUDIT-001 到 010（008 取消）、LIB-IDEAL-001、003、004、LIB-GRANT-CHAIN-001、GROWTH-PROVIDER-BIND-001、WORLD-ROUTE-PROVIDER-BIND-001、LIB-GROWTH-DOMAIN-CAP-001、TEST-TIMING-FLAKY-001、RESEARCH-ORIGIN-FALLBACK-001、REFLEX-SHADOW-DIR-001、PROVIDERS-HEALTH-001、LEGACY-ROUTES-001、002。

### 分支與 worktree

| 位置 | 分支 | 誰在用 | 狀態 |
|---|---|---|---|
| `Sai`（主 checkout） | fix/e2e-home-panel-001 | Cursor session1 | 進行中，從 468d780 開；下一次 commit 前先 rebase 到 main |
| `Sai-intake-oneflow-001` | feat/intake-oneflow-001 | Cursor A 線 | INTAKE-ONEFLOW-001 第一輪退回修四項，改動未提交；先 rebase 到 main |
| `Sai-proto-knowledge-home` | proto/knowledge-first-home | 10-23 的舊原型 | 不在任何票上；要留要刪你決定 |
| 本機 `main` | 已快轉到 origin/main | | |

origin 上只有 main 與 proto/knowledge-first-home。`.claude/worktrees/` 已空。

### ROADMAP 藍色節點（v1.5 = 全綠才 RESET）

| 節點 | 誰讓它變綠 | 條件 |
|---|---|---|
| knowledge-intake | Cursor A 線 | INTAKE-ONEFLOW-001 修完四項上 main |
| research | Cursor session2 | RESEARCH-GROUNDING-PARSE-001 上 main，第三次實機有引用 |
| providers | 你 | 設定頁對每一家按一次「測試連線」看到「可用」 |
| capture | 你 | 擴充在你的 Chrome 配對一次，畫一條線 |
| v4-home、knowledge-views | 你 | 用 / 當首頁幾天、看過 /?view=knowledge，說可以 |
| knowledge-library、essence-synthesis、semantic-extraction、knowledge-merge、triggered-discovery、source-alias-ui | Cursor B 線 → 你 | V1-5-ACCEPTANCE-PREP-001 跑出數字，你評分，Fable 改綠 |

reflex 今天已綠（你驗收）。

## 二、Cursor 的任務順序

四個 session，各自一條線，不互相疊分支。每張票：從 origin/main 開分支、先寫會失敗的測試、四個檢查、報告寫在 Notion 票頁尾、Status 改 Review、Fable 審、推 main 前你在該 session 說可以。

| session | 順序 | 開工條件 | 提示詞 |
|---|---|---|---|
| session1（UI） | E2E-HOME-PANEL-001（進行中）→ RUNTIME-SHUTDOWN-DEV-ONLY-001 | 無 | 10-30 那份 |
| A 線（匯入） | INTAKE-ONEFLOW-001 修四項（ADR 改 089、改判個人要真的下架、Playwright 實跑、提交 rebase） | 無 | 票頁尾的修正清單 |
| session2（實機） | RESEARCH-GROUNDING-PARSE-001 → 第三次實機 research | 無 | 票頁 |
| B 線（驗收） | V1-5-ACCEPTANCE-PREP-001 | 無 | 票頁 |
| **session3（圖書館與成長，新開）** | LIB-ACTIVATE-GROWTH-GRANT-001 → LIB-GROWTH-DOMAIN-CANDIDATES-001 → MODEL-CHAIN-002 → LIB-IDEAL-004-CONTRAST-001 → JOB-RETRY-TIMEOUT-001 → 四張 FOLLOWUP（P3） | 先讀 `handover-sai-engineering-2026-10-31.md` | `docs/reports/cursor-executor-prompt-library-2026-10-31.md` |

先不動的：LIB-IDEAL-005 到 010（圖書館理想系列，各半天到一天以上，不在藍色節點上）。等 RESET 與 v1.5 驗收後再開。

## 三、你要做的

1. 開一個新的 Cursor session（session3），貼 `docs/reports/cursor-executor-prompt-library-2026-10-31.md` 整段，叫它先讀交接文件。
2. 推送授權逐票在 Cursor 的 session 裡給：session3 的五張都還沒有授權；MODEL-CHAIN-002 改 SPEC，推前特別看一眼。
3. 三件只有你能做的驗收：providers 測試連線、capture 配對、首頁與知識視圖看一眼。做完說一聲，Fable 改綠。
4. V1-5-ACCEPTANCE-PREP-001 的數字出來後評分。
5. 全綠之後說「開始 RESET」，Fable 走 RESET-ZERO-001。

## 四、這幾天定下的規則（Cursor 要照）

- 授權綁一個服務與它的鏈；timeout 停下不換模型（付費邊界）；任何路徑不落 mock 代答。
- 聊天回合的成長與 world routing 綁回答那一家。
- 拿不準就不合併；樹滿了標「需要架位」。
- 兩個標籤只降不升，ENTAILED 只來自同意過的模型。
- 每張票最多兩輪獨立驗證，剩的切後續票。
- worktree 工作、junction 先拆再刪、早 commit 多 commit。
