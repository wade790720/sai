# 「最終理想 Sai — Architecture Atlas」審閱

**狀態標籤：** 審閱紀錄，2026-10-29，Fable。對象是桌面的 `Sai-Ideal-Architecture-Atlas.html`（Codex 2026-10-29 匯出；它自述以 7bc5f1a 盤點、以 cce4d63 核對版本規劃，不改 SPEC 與 ROADMAP）。比對基準：origin/main cce4d63、SPEC 0.20、ROADMAP 66 個節點。

## 一句話

這張圖對「現在有什麼」說得誠實，對「理想長什麼樣」畫得太多層。已實作支點的說法全部成立；架構方向合理；真正的問題是它用了五套分類法描述同一個系統，而最該寫下的兩條工程原則（一個假說型別、一個授權原語）它沒寫。

## 1. 已實作支點核對

抽查它標綠的「已有實作支點」，逐一對程式與 SPEC：

| 它說 | 程式或規格 | 成立 |
|---|---|---|
| UI → HTTP → SaiCore.chat；client_turn_id、指紋與持久化回合控制重送 | `sai/runtime/turns.py`、SPEC `runtime_turn_durability` | 成立 |
| PERSONAL / WORLD 分流、有界情境組裝、Bounded Librarian | `question_type.py`、`context.py`、`librarian.py` | 成立 |
| 匯入、架位、來源頁、別名、整理提案、證據標記、Library Jobs 已進 main | SPEC `knowledge_intake_collections`、`knowledge_library`、`library_reorg`、`essence_evidence`、`library_jobs`；`library.py`、`library_reorg.py`、`library_jobs.py` | 成立 |
| 改顯示名、舊名保留別名 | `library.py` `rename()` 與 `_alias_map()` | 成立 |
| Provider 嚴格鎖定、only_providers | `routing.py` `allow_fallback`、`only_providers`（#25） | 成立 |
| Provider 內模型鏈、配額、到期、cooldown | MODEL-CHAIN-001、`routing.py` | 成立 |
| Skills 只提供指令，沒有工具執行權 | `skills.py` 的限制文字 | 成立 |
| Essence 有界、處理版本變動顯示過時 | `essence.py` `PIPELINE_VERSION = "essence/3"` | 成立 |
| Library Jobs：限期 grant、預算在送出前檢查、結果不明不重送 | `library_jobs.py`（24 小時到期、token 與金額預算） | 成立 |
| 一般對話 growth 預設關 | ADR-064、SPEC `knowledge_growth` | 成立 |
| 工具迴圈、提案 executor、行動收據未接入 | ROADMAP `tool-loop`、`action-receipts` 皆 future | 成立 |
| Reflex 是旁路 shadow | SPEC `reflex_shadow`、節點 `reflex` live_pending | 成立 |

它標藍的「既有規劃／未完成」也對得上 ROADMAP：分層 Self、預測帳本、認識論引擎、持久對話記憶、每週回顧、情境喚回、工具迴圈、安裝版、SaaS、團隊 Workspace 都是 v2 到 v4 的節點。一處需要注意：World Model 的「人物、專案、環境與事件關係」在 ROADMAP 沒有節點，圖上卻標成「既有規劃」。那是 SPEC `four_models` 的設計文字，不是規劃中的工作。

它自己也寫明：「本圖僅供這個 session 討論；Repo 與 Docs 尚未改動」、「LIB-IDEAL-001～010 是未來工單」。後者已經過時：LIB-IDEAL 系列 2026-10-29 已在跑（Owner 授權真模型），001 的基準測試集在分支上。

## 2. 架構合不合理

合理的部分，而且是這張圖最有價值的三句話：

- 「四模型描述認知責任；不代表四個新增服務或四份互相複製的資料庫。」
- 「用邊界、責任與操作閘門；不是把所有線都導向 Guardian。」
- 「模型輸出不是授權，文件文字不是 grant。」

這三句與現在的程式一致，也該變成規則。

不合理的部分，不在內容，在形式：

- **五套分類法疊在一起。** 九個系統、四個模型、理解的四層、記憶的一條鏈、圖書館的七環節，加上 L0／L1／L2 三個視角。同一件事（例如「候選要人確認」）在五處各出現一次，用五種名字。讀者得自己對應。
- **紫色「理想整合」沒有強制力。** 每張卡都有一段「待設計」，但沒有說哪一條不變量在守它。沒有不變量，理想只是形容詞。
- **它與 ROADMAP 分家。** 它建議「Atlas 與 Roadmap 共用能力 id」，自己卻是另一份手工 HTML，盤點基準還停在 7bc5f1a。這會漂移。

## 3. 想法：從第一性原理看，能更簡單的地方

**3.1 一條脊椎，其他都是視角。** Sai 只有三個東西：Workspace 裡的物件（來源、主張、假說、經驗、目標、架位）、一條流程（取得 → 整理 → 理解 → 回答 → 行動 → 結果 → 修正）、一個治理原語（授權與收據）。九個系統、四模型、七環節都是這三個東西的投影，不該各自長出資料結構。

**3.2 一個假說型別，取代「Self 四層」與「Memory 學習鏈」兩套。** 圖上說這兩條鏈「不能直接畫成同一套 store」。相反，它們應該是同一個型別：`hypothesis { kind: self | method | world, claim, support[], counter[], scope, version, lifecycle: candidate | confirmed | corrected }`。Personal Context 的 INFERRED 條目、PATTERN 候選、Domain 候選，今天就是三種假說，用三套欄位名字。合成一種，候選 → 確認 → 更正的畫面只做一次，Owner 也只學一次。

**3.3 驗證先用隱性訊號，預測帳本只留給高風險決策。** 要人在行動前先寫預測，日常不會發生。便宜的驗證訊號已經有：每日想起的 USED／NOT_USED、本人更正（supersede）、Outcome 的有用／沒用。先把這三個訊號接到假說的 support／counter 上，就是「Validation 層」。預測帳本保留，但只在人主動標「這是重大決定」時才出現。

**3.4 認識論引擎縮成兩個數字。** 解釋力、預測力、因果支持三軸，對一個人的 Workspace 太重，而且沒有資料能校準。先用每個假說的「支持次數、反例次數、最後更新」，反例出現就降信心。三軸等資料量夠了再談。

**3.5 Maintain 閉環不需要依賴圖服務。** 衍生物（essence、摘要、關係）已經帶 `(來源 sha, 管線版本)`，不符就是過時，打開時懶重算。這就是圖上「依賴失效 → 增量重算」的全部。不要建一個追依賴的子系統；把衍生物當快取，正本只有來源與人的確認。

**3.6 一個授權原語，統一所有外送與行動。** Library Jobs 的 grant（目的、來源集合、一個 provider、預算、24 小時到期、收據式 checkpoint）就是正確形狀。Research、Essence、圖像、未來的工具迴圈都該用同一個 grant，而不是圖上寫的「各有實際閘門」。一個原語、一張同意卡、一種收據，治理才檢查得完。這條最值得立刻寫成 ADR。

**3.7 長期任務狀態不是 World Model。** 讓人每天用得下去的關鍵是「跨對話記得我在解什麼」。它只需要一個 Task 物件（問題、進度、決策、限制、待辦）掛在 Personal Context 的 PROJECT 上，加對話串連結。不要為此先建 World Model 的人物、組織、事件關係網。

**3.8 語意檢索先量再決定。** 圖上堅持詞彙檢索加別名加改寫、不用向量庫，這在 v1.x 是對的。但中英混雜的真資料會撞到天花板。LIB-IDEAL-001 的基準測試集正是用來量這件事的；數字出來前，不要先寫「跨語言語意檢索」進規劃。

**3.9 成本與評測是架構約束，圖上沒有。** 長文件理解、跨文件關係、認識論評估，每一項都是模型呼叫。一個人付費使用，每個功能要有預算帳本與「便宜路徑優先」規則，而且要先有基準再接模型。這比任何一層的圖都重要。

**3.10 衍生物越多，JSONL 越痛。** 七環節會讓衍生物數量暴增。若衍生物只是快取（3.5），JSONL 還撐得住；若它們變正本，SQLite 切換（現在排 v3.5）就要提前到 Maintain 之前。

## 4. 錯誤或不可行

- 「LIB-IDEAL-001～010 是未來工單」：已在執行。圖要更新，或註明快照日期。
- World Model 標「既有規劃」：沒有節點；要嘛開 v2 節點，要嘛改標「設計方向」。
- 「Library 搜尋與 Runtime query rewrite 要分開」：分開的理由沒寫。兩者都是「把問題變成能命中來源的詞」，共用詞彙與別名表更省；分開只在授權不同時成立（改寫會送模型，搜尋不會）。
- 「每個動作可逆則保留回退、不可逆則事前批准」：對，但圖沒說誰判定可逆。這要在 grant 裡宣告，不能交給模型。
- 十張 LIB-IDEAL 票把七環節一次做完：範圍風險最大。建議先只做 Capture／Classify／Retrieve 的量測與 Maintain 的懶重算（3.5），Understand 與 Connect 等基準數字。

## 5. 建議的落地

1. 把 Atlas 的紫色項目收斂成不超過六個 ROADMAP 改動：新增 `hypothesis-model`（v2，取代 self-model 與 epistemic-engine 的一半）、`task-continuity`（v2，取代 conversation-memory 的一半）、`grant-primitive`（v2.5，tool-loop 與 action-receipts 的前置）；`epistemic-engine` 改成「兩個計數」；`prediction-ledger` 標「只給重大決定」；World Model 不開節點。
2. 兩條 ADR 提案：「一個假說型別」與「一個授權原語」。
3. Atlas 改由 docs bundle 生成，放進開發版文件入口，與 ROADMAP 共用節點 id；手工 HTML 只當這次討論的快照保存。
4. LIB-IDEAL 系列在 001 基準數字出來前，不開 Understand 與 Connect 的真模型工作。

## 6. 圖版 v2 收斂（2026-10-29 晚）

對象是桌面的 `Sai-Ideal-Architecture-Atlas-v2.html`。核對基準：origin/main 1a03fce。它列出的 46 個能力 id 全部是 ROADMAP 節點，47 條程式路徑全部存在，七個版本目標與 ROADMAP horizons 逐字相同。

v2 採納了第 3 節的主幹（一條脊椎、Task 先於 World Model、量測先行、grant／checkpoint／receipt 三分、便宜訊號先接）。它多出一條本審閱沒有的好規則：衍生物分成「可重建的快取」與「人採納或引用過的紀錄」，後者不能被無聲覆蓋。這條採納。

### 6.1 只需更新事實

- LIB-IDEAL 快照：002 已 Done（main 1a03fce），003 已 In Progress；不是「001／002 執行中，其餘 Todo」。
- 頁尾基準「7bc5f1a 盤點、cce4d63 規劃」落後兩次推送。

### 6.2 仍要 Owner 決定

1. **假說。** v2 說「共用欄位，不先宣告同一種資料」。可以收斂成：一份共用契約（claim、scope、support、counter、version、lifecycle），一個審查畫面，各類仍各自儲存。ADR 名稱改為「假說共用契約」。
2. **認識論引擎。** v2 保留解釋、預測、因果三個問題；本審閱主張先只算支持與反例。兩者相容：計數是資料，三個問題是審查時問人的話，不算分數。v2.5 節點說明照此改。
3. **預測怎麼產生。** v2 說 Sai 在適當情境自己提出少量預測；本審閱說只在人標「重大決定」時出現。差異是觸發點與模型成本。建議：預測只在既有會呼叫模型的流程裡順帶產生（每日想起、每週回顧），不開新觸發，每週有上限；人標重大決定才進帳本。
4. **授權原語。** v2 說「是否共用資料型別，要逐一證明語意相容」。證明可以寫進 ADR 本身：把 Research 搜尋同意、Library grant、growth 開關三者對到同一組必填欄位（目的、範圍、Provider 或工具、預算、到期、撤銷、授權人與途徑），用途差異放在 profile 區塊。
5. **Task 掛在哪。** v2 留白。建議：Task 是 Personal Context 的物件，PROJECT 可選，對話串以 id 連結；欄位留給工單。
6. **執行順序。** v2 與本審閱都寫「量測先行」，但 003（Understand）已在 001 基準數字出來前開跑。要嘛放寬原則（002 是基礎建設可先做，003 不行），要嘛 003 等 001 的報告。這條最急。

### 6.3 不再討論

- World Model：設計方向，不開節點（v2 已改）。
- Atlas id 與 ROADMAP id：九個系統是分組，節點 id 照 ROADMAP；將來由 docs bundle 投影時自然對齊。

### 6.4 決定（2026-10-29，Owner：照建議定）

1. 假說：一份共用契約（claim、scope、support、counter、version、lifecycle），一個審查畫面，各類各自儲存。ADR 名稱「假說共用契約」。
2. 認識論引擎（v2.5）：只算支持與反例；解釋、預測、因果是審查時問人的三個問題，不算分數。
3. 預測：只在既有會呼叫模型的流程裡順帶產生（每日想起、每週回顧），不開新觸發，每週有上限；人標「重大決定」才進預測帳本。
4. 授權原語：一組必填欄位（目的、範圍、Provider 或工具、預算、到期、撤銷、授權人與途徑）加用途 profile。ADR 內把 Research 搜尋同意、Library grant、growth 開關三者對到這組欄位，作為語意相容的證明。
5. Task：Personal Context 的物件，PROJECT 可選，對話串以 id 連結；欄位留給工單。
6. 執行順序：002 屬基礎建設，先做成立。003 可以繼續做分段、彙整流程與固定資料測試；它的真模型量測等 001 的基準報告出來才跑。Connect（004、006）同樣規則。

落進 ROADMAP 與 ADR 的時間，等 Owner 另行指示。

### 6.5 定案

桌面的 `Sai-Ideal-Architecture-Atlas-v3.html`（Codex 依 14 條修改清單改出）是現階段的定案版本（2026-10-29，Owner：「定案，不補」）。核對：14 條全部落實；引用的 13 條測試在 origin/main 1a03fce 上存在；工單快照的狀態對應正確。已知未補：Notion 的 005、006 已改 Blocked，圖上仍標 Todo。

後續落進 ROADMAP 與 ADR 的依據是 6.4 與 v3，時間等 Owner 指示。

### 6.6 落地（2026-10-29，main 工作樹，未提交）

- `docs/source/ROADMAP.yaml`：新增 hypothesis-contract（v2）、task-continuity（v2）、grant-primitive（v2.5）三個節點；epistemic-engine 改成只算支持與反例；prediction-ledger 加觸發規則；self-model、tool-loop、action-receipts 加相依。節點 66 → 69。
- `docs/source/DECISIONS.json`：ADR-084 假說共用契約、ADR-085 授權原語。
- `docs/handbook/01-vision/roadmap.md`：v2、v2.5、v3 各補一句，與節點一致。
- `ui/src/generated/docs.bundle.json`：重建。
- 檢查：validate_docs PASS；docs pytest 27 passed；dev-docs vitest 23 passed；地圖在 localhost:5173 看得到三個新節點。
- 沒做：LOG.jsonl 沒加（origin 已多九行，本機再加會在 pull 時衝突）；SPEC 沒加區塊（等工單）；本機 main 仍在 7bc5f1a，origin 在 1a03fce。

### 6.7 Owner 四題（2026-10-29 晚）

1. 新 Roadmap：已經在你的畫面上（規劃中 5 → 8）。三個新節點在規劃中那一列，「它想起我忘的」與「每句話有來源」兩欄；按 v2 或 v2.5 只看那一版。
2. 記憶頁：10-28 寫進 `memory-learning.md` 的「個人理解引擎」內容屬於 Personal Context。已還原記憶頁到 71da82d（Fable 最後一版），只留你寫的「記憶形成與動態更新」一節；理解的內容搬到 `personal-context.md` 的「目標：理解一個人」，英文版搬到 `en/personal-context.md`，英文切換跟著搬（focusedDocs.ts 與 flowModel.test.ts）。`data/memory/records/records.jsonl` 只有五筆系統產生的 CASE／PATTERN，沒有手寫資料，不動。
3. v3 圖譜進 docs：建議改寫成手冊頁，不嵌 HTML（見正文）。
4. 側欄「架構」改成「Roadmap」（zh-TW 與 en 的 docs.json）。

檢查：validate_docs PASS；docs pytest 27 passed；docs／dev-docs vitest 29 passed；兩頁與側欄在 localhost:5173 看過。

### 6.8 推送與撤回（2026-10-30）

- 推送：7bc5f1a 的本機改動 rebase 到 origin/main 1a03fce 之後，推成 2bca7fa（來源）與 289c383（bundle）。
- 「理想架構圖譜」手冊頁做了兩版（文字版、ATLAS.yaml 加 AtlasFlow 元件版），Owner 2026-10-30 決定不要這頁，全部撤掉，未提交過。保留的只有架構圖頁把「架構」改成「Roadmap」。v3 的 HTML 留在桌面。
