# docs 全盤檢視（2026-10-26）

**狀態標籤：** 檢視紀錄。Fable 依 Owner 四點指示做：跨檔一致性、架構圖太小、全檔重要度、v1 之後的路線。兩個唯讀掃描跑完後，修正直接套在 main 的工作目錄，由 Owner 逐檔檢視後提交。

## 1. 跨檔矛盾：找到什麼、改了什麼

掃描範圍：`docs/handbook/**`、`docs/README.md`、`docs/source/{SPEC.yaml, ROADMAP.yaml, CURRENT_STATE.json, DECISIONS.json}`、`docs/reports/*.md` 前 40 行、根目錄 `AGENTS.md` 與 `README.md`。相對連結 58 條，0 條斷鏈。

| # | 矛盾 | 哪個對 | 做了什麼 |
|---|---|---|---|
| 1 | 八處說手冊在 `/docs`、狀態在 `/docs/state`、地圖在 `/docs/roadmap` | SPEC：文件入口只有開發版的 `/next?view=docs` | 八處全改：docs/README.md、AGENTS.md、根 README.md、working-with-docs、strategy、architecture、index.yaml |
| 2 | ROADMAP v3 用 fable_verified 把九個節點標 shipped；SPEC 與 ADR-078 只承認 Owner 或 live 驗收 | ROADMAP 是 Owner 指示的重設計，但規則沒補 | 新增 **ADR-079**（修訂 ADR-078 第 4 點，定義 fable_verified 與 live_pending）；SPEC `roadmap_v2.shipped`、`node_fields` 同步 |
| 3 | CURRENT_STATE 各 key 寫「ACCEPTED by Fable」，`next_priorities` 卻寫同一批票還在等 Owner；SPEC 0.17 change_note 也寫 pending | 各 key 對 | `next_priorities` 兩條改寫；change_note 改「Fable 代驗 2026-10-25」 |
| 4 | 3D 知識宇宙：ROADMAP、glossary、strategy 說退役；SPEC、CURRENT_STATE、AGENTS.md、legacy.md 說 prototype／現行 | Owner 2026-10-26 的決定 | 新增 **ADR-080**；SPEC `knowledge_lens` 改 retired、`knowledge_universe` 註明只描述資料模型；CURRENT_STATE `knowledge-lens-3d` 改 legacy；AGENTS.md 與 legacy.md 改寫 |
| 5 | 檔案是 ROADMAP v3；SPEC、AGENTS.md、三個手冊頁、CURRENT_STATE 兩處寫 v2 | v3 | 全改；SPEC change_note 補 v3 一句 |
| 6 | v0.1 Universe：SPEC 原則與 `universes:` 沒標 legacy；根 README 把 v0.1 路由寫成現況 | ROADMAP 與手冊（退役） | SPEC 原則 summary 補說明、`universes:` 加 legacy 註解；根 README 整頁重寫 |
| 7 | 根 README 是 v0.1 文字（UI 未串接、sqlite Memory DB） | CURRENT_STATE 與手冊 | 重寫成現行：先讀什麼、怎麼啟動、怎麼測、資料在哪、倉庫地圖 |
| 8 | AGENTS.md 說 Workspace 只是概念；ADR-062 後擁有權已在 runtime | 手冊與 ROADMAP | AGENTS.md 兩段改寫 |
| 9 | 入口函式：三頁寫 `SaiCore.handle`，架構頁與 CURRENT_STATE 寫 `SaiCore.chat` | 兩個都在：chat 是 HTTP 入口，handle 是一輪的核心 | 統一寫成「`SaiCore.chat`（HTTP 入口）→ `SaiCore.handle`（一輪的核心）」 |
| 10 | 小錯：ROADMAP `last_updated` 落後一天；CURRENT_STATE 說手冊 23 頁且 prune 未合併；memory-learning 引錯 ADR-033；data-boundaries 漏 PROCEDURE；core-charter 把退役的 Decision Orchestrator 列為 PARTIAL；knowledge.md 漏「WORLD 強命中自動跑 Librarian」與旗標預設 | 見各列 | 全修 |
| 11 | docs/README.md 漏連 cognitive-loop、architecture、google-drive-setup | 漏列 | 補上 |
| 12 | glossary 缺 Personal Universe、Domain、Concept，且 SPEC 的 Knowledge Universe 與產品語彙的知識宇宙是兩個意思 | glossary 是指定的單一定義 | 加四列 |

連帶：validate_docs 的系統狀態清單加入 `legacy`（docs/README.md 本來就定義 LEGACY 標籤），讓退役模組能誠實標記。

沒改的：SPEC `ui.routes` 只加註解（`/` 切換是決策 D，要它自己的 ADR）；CURRENT_STATE 裡 v0.1 其餘模組的 status 沒動（只改了 decision-orchestrator 與 knowledge-lens-3d；universe-router、interrupt-manager 若仍是 partial 也已改 legacy）；各頁的「最後對照程式碼」只補了 architecture.md，其他純敘事頁不加。

## 2. 架構圖太小

原因：手冊的 mermaid 容器把 SVG 縮到欄寬。寬圖（運作總覽 1,744 px）被縮到六成，字就讀不到。改法：`MermaidDiagram.tsx` 讀 SVG 的 viewBox 寬度，圖維持原尺寸、容器橫向捲動，上限 2,400 px。已在開發版看過運作總覽頁。

## 3. 全檔重要度

134 個檔案，9.8 MB（43 張 PNG 佔 8.4 MB）。

| 等級 | 數量 | 內容 |
|---|---:|---|
| 核心（程式或測試讀它） | 12 | `docs/source/*` 六個檔、`scenes/` 五個、`handbook/index.yaml` |
| 重要 | 22 | 手冊 21 頁（全部在 index.yaml，沒有孤兒）＋ `docs/README.md` |
| 紀錄 | 85 | `docs/reports/**` 的報告與截圖，無人引用，但是歷史 |
| 可疑 | 15 | 見下 |

可疑的 15 個，由最不重要排起：四份沒有標題的 `*finish-review.md` 評分表、三份一段話的 `*fix-verdict.md`／`scorecard.md`、一份 QA 前置計畫、一份外部參考比較、`sai-ux-20261012/design-comparison.html`（證據，違反證據不進 git）、一張 787 KB 的截圖、`reports/production-plan-approval.md`（回答欄空白）、被取代的首次發布報告、`reports/strategy-2026-09.md`（已收斂進 strategy.md）、`docs/source/創意池.md`（放在 canonical 資料夾但無人讀）。建議：7 份搬到桌面的證據封存、3 份併入同資料夾的報告、創意池搬到 `docs/reports/`。共省約 110 KB，不碰任何程式與測試。

**處理結果（2026-10-26）**：Owner 照建議核准。封存資料夾「sai 資料集」當天凌晨被刪到資源回收桶，已還原到桌面，1,068 個檔案的 SHA256 全部核對無誤；7 份審查底稿搬進封存（design-comparison.html 早已在封存裡，只改標記），SHA256SUMS 與 manifest 各加 6 列（共 1,074）；13 份報告裡的提及改成「已封存：reports-evidence-archive/…」；3 份裁決併入同資料夾報告；創意池移到 `docs/reports/idea-pool-2026-09.md`。倉庫裡不再有連結指向被封存的檔。

給新工程師的閱讀順序（12 份）：`AGENTS.md` → `docs/README.md` → what-is-sai → core-charter → overview → architecture → legacy → getting-started → SPEC.yaml → CURRENT_STATE.json → ROADMAP.yaml → DECISIONS.json → working-with-docs。`LOG.jsonl` 是查詢用，不從頭讀。

## 4. v1 之後的路線

寫成手冊新頁 [版本路線：從 v1 走到願景](../handbook/01-vision/roadmap.md)：用四個承諾、四個問題、策略的一個驗證問題當尺；v1 證明了迴圈通，沒證明編者、不問自來、從結果變強；v1.1 收尾 → v1.5 編者 → v2 不問自來 → v2.5 變強 → v3 動手 → v3.5 裝得起 → v4 多人與組織，每版一個證明、一個判準。核准後才改 ROADMAP.yaml（加 horizon 與四個新節點）。

## 5. 初始養分

Owner 加問的題目另寫一頁：[初始養分：歸零之後，Sai 怎麼吃、怎麼用](./initial-nutrition-design-2026-10-26.md)。結論：那一包 494 檔今天只吃得下 1 個；要補 HTML 與 PDF 來源型別、集合匯入、匯入分流；四個決定等 Owner。

## 6. 順手發現

- runtime 的 CORS 白名單允許 `127.0.0.1:5173` 與 `localhost:5173`，不允許字面上的 `[::1]:5173`。用 `localhost` 開介面就沒事；若有人直接開 `[::1]`，啟動畫面會說 Sai 無法啟動。可加進 OWNER-LIVE-ACCEPTANCE 之後的小修。

## 7. 檢查

- `python scripts/validate_docs.py`：PASS。
- `python scripts/build_docs_bundle.py`：PASS。
- 文件與 SPEC 相關 pytest：115 passed。
- 前端：vitest docs 與 dev-docs 特性；vite build。
- 兩份掃描原稿（docs_consistency_scan.md、docs_inventory.md）在 Fable 的工作區，沒有進 git。

## 8. 要 Owner 決定的事

1. 可疑 15 個檔案照建議處理（7 搬封存、3 併入、創意池搬 reports）？
2. 版本路線那一頁核准後，ROADMAP.yaml 加 horizon 與四個新節點。
3. 初始養分那頁的四個問題。
4. ADR-079 與 ADR-080 是把你已經做的決定寫成紀錄；提交即核准。
