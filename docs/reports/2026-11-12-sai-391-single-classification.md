# SAI-391 單一分類設計：檔案庫與星圖共用一套分類

- 工單：SAI-391（Spike，P0，v2 知識關係治理）
- 日期：2026-11-12
- 基準：`main` 75bf9883
- 範圍：只盤點與設計。本單不改程式、規格、ADR、翻譯檔。

## 0. 結論先講

建議採用做法甲，並修正一處：分類只存一份，就是區域（`DomainCandidate`）與歸屬（`DomainPlacement`）。檔案庫不再存領域與主題，來源屬於哪個區域在讀取時推導。

Fable 的初步看法是做法乙。盤點結果支持它的一半，推翻另一半：

- 支持：乙要刪的程式確實比較少。
- 推翻：乙仍然存兩份分類。書架列記錄 `domain_id`，`DomainPlacement` 也記錄來源與區域的關係，兩者還是會分開漂移。
- 推翻：現有書架主題大多是匯入資料夾名稱或檔案類型（`影片`、`網址`、`檔案`），不是 Sai 的產出。拿它當星群，違反「星圖只畫 Sai 的產出」。
- 推翻：`tpc_` 只在主張連到主題時才建立。3m 測試資料有 40 個書架主題，只有 6 個有 `tpc_`。

整理提案流程本身就是第二套分類器。它請模型自由命名領域，與區域形成各自寫入。合併後，這個流程應刪除。

## 1. 現況：同一套分類存了兩份

### 1.1 兩份資料怎麼來

| 資料 | 存放 | 誰寫入 |
|---|---|---|
| 書架列：`{source_id, domain, topic, by, at}`，領域與主題都是名稱字串 | `data/.../library/shelves.jsonl`（`sai/knowledge/library.py:161`） | Sai 自動上架（`library.py:254-268`）、主人移架（`library.py:281-305`）、接受整理提案（`library.py:404-416`） |
| 區域：`DomainCandidate`，`dom_` ID，`label` 是穩定鍵，`display_name` 是顯示名稱 | `domain_candidates.jsonl`（`sai/runtime/domain_candidate.py:208-209`） | 區域形成（`sai/runtime/domain_formation.py:432-489`） |
| 歸屬：`DomainPlacement`，知識（概念或來源）對區域，多對多 | `domain_placements.jsonl`（`sai/runtime/domain_placement.py:144-145`） | 區域形成（`domain_formation.py:305-360`）、主人手動掛上或拿下（`domain_placement.py:243-280`） |

兩份資料只在一個地方接觸。Sai 自動上架時，`Library.domain_name` 找到來源或它的概念的最新一筆歸屬，再把區域的顯示名稱抄成字串（`library.py:786-806`、`library.py:808-822`）。抄完以後，兩邊各自改動，不再同步。

### 1.2 隔離資料的實測：名稱對得上幾個

本節的數字都來自下列兩次執行。兩次都用暫存的 `SAI_ROOT`，不碰 Owner 的 `data/`，也不呼叫模型。

**第一次：`scripts/ui_fixtures.py` 的 1m 與 3m 情境。**

```bash
SAI_ROOT=<scratch>/fx-3m python scripts/ui_fixtures.py --scenario 3m --root <scratch>/fx-3m --as-of 2026-11-12T00:00:00+08:00
SAI_ROOT=<scratch>/fx-3m python -I -X utf8 <scratch>/count_domains.py <repo>
```

`count_domains.py` 的內容在附錄 A。它讀現行書架列與現行區域。比對方法是 `normalize_label`，比對對象是區域的 `label`、`display_name` 與 `aliases`。

| 情境 | 書架上的來源 | 書架領域 | 對得上區域 | 對不上 | `domain_name()` 重新推導後與書架相同 | 書架主題 | `tpc_` 列 |
|---|---|---|---|---|---|---|---|
| 1m | 30 | 3 | 3 | 0 | 0／30（全部推導為 `未分類`） | 15 | 3 |
| 3m | 100 | 8 | 8 | 0 | 0／100（全部推導為 `未分類`） | 40 | 6 |

這個結果要小心讀：

- 名稱全部對得上，是測試資料造成的。`ui_fixtures.py` 用同一個 `_domain_names()` 命名書架與區域（`scripts/ui_fixtures.py:167-168`、`:338`、`:549`）。所以「8 個全中」不代表真實資料也一樣。
- 重新推導全部落空，原因也一樣。測試資料的概念沒有 `source_refs`（`ui_fixtures.py:356-358`），所以沒有任何歸屬能把來源連到區域。書架上的名稱是寫進去的，不是推導出來的。這說明兩份資料之間沒有資料上的連結，只有名稱剛好相同。
- `tpc_` 列很少：40 個主題只有 6 列。原因是主題 ID 只在主張連結時建立（`sai/knowledge/claims.py:538-545`，`create=True`）。檔案庫樹只查不建（`library.py:485-487`）。

**第二次：逐一走過每條寫入路徑。**

測試資料沒有走真實路徑，所以另寫一個腳本，用真實的 store 各跑一次（附錄 B）。

```bash
SAI_ROOT=<scratch>/drift python -I -X utf8 <scratch>/drift_paths.py <repo> <scratch>/drift
```

| 來源 | 步驟 | 書架領域 | 寫入者 | 書架領域是區域名稱嗎 | 現在推導的區域名稱 | 依歸屬算出的區域數 |
|---|---|---|---|---|---|---|
| A | Sai 自動上架 | 定價 | sai | 是 | 定價 | 1 |
| B | 上架後，區域顯示名稱改成「成長策略」 | 成長 | sai | 是（舊 `label`） | 成長策略 | 1 |
| C | 主人移到自己打的領域「我的專案」 | 我的專案 | owner | 否 | 定價 | 1 |
| D | 接受整理提案，模型提的領域「行銷」 | 行銷 | owner | 否 | 定價 | 1 |
| E | 一份來源在兩個區域都有歸屬 | 定價 | sai | 是 | 定價 | 2 |

結果：4 個書架領域中，2 個對得上區域，2 個對不上。每一條寫入路徑都會造成漂移：

- B：名稱比對還會成功，因為 `label` 是穩定鍵。可是畫面上，檔案庫寫「成長」，星圖寫「成長策略」。只用名稱比對，看不出這種漂移。
- C 與 D：主人移架和整理提案寫入的領域，星圖沒有對應的區域。前端的 `mapSkeleton` 只好為它們造一個沒有 `dom_` ID 的假區域（`ui/src/features/v84/library/model.ts:167-175`）。
- E：歸屬是多對多，書架只能放一個。檔案庫選了最晚觀察到的那一筆（`library.py:821-822`）。

## 2. 盤點表

標記的意思：

- 保留：合併後照舊。
- 修改：留下，但要改成讀同一份分類。
- 刪除：合併後沒有用途。

除非另外註明，這張表是依做法甲（建議做法）標記的。

### 2.1 後端模組

| # | 項目 | 位置 | 現在做什麼 | 標記 | 理由 |
|---|---|---|---|---|---|
| B1 | 書架列格式與寫入 `_append` | `sai/knowledge/library.py:1013-1029` | 每次上架附加一列，含 `domain`、`topic` | 修改 | 只留來源本身的資料：主人改的顯示名稱、`withdrawn`。不再寫 `domain`／`topic`。 |
| B2 | 自動上架 `shelve`／`_shelve_locked`、`on_staged`、`on_promoted` | `library.py:189-268` | 匯入或啟用時抄區域名稱上架 | 刪除 | 區域在讀取時推導，不用抄。 |
| B3 | `domain_name`、`_placement_domain`、`_linked_candidates` | `library.py:786-838` | 從歸屬推導區域名稱 | 修改 | 改成「主區域」推導（見 4.1），回傳 `dom_` ID，不回傳字串。這是唯一保留的連結點。 |
| B4 | `topic_for`、`kind_topic` | `library.py:98-129` | 從匯入路徑或檔案類型算出主題 | 刪除（分類用途） | 匯入路徑是原件的事實，改成來源欄位「來源資料夾」顯示，不再當分類。 |
| B5 | 主人移架 `reshelve` | `library.py:281-305` | 主人改書架列 | 刪除 | 換成「移到區域」，寫一筆歸屬（B13）。 |
| B6 | 排序 `set_order`、`_orders`、`_topic_names`、`_shelf_ids`、`order.jsonl` | `library.py:163`、`:307-370` | 主人排主題與來源的順序 | 刪除 | 沒有書架就沒有書架順序。是否保留區域順序，見決定 6。 |
| B7 | 接受提案 `place` | `library.py:404-416` | 一次寫書架與顯示名稱 | 刪除 | 隨整理提案一起刪（B11）。 |
| B8 | 檔案庫樹 `tree`、`_shelved_order` | `library.py:451-541` | 領域 > 主題 > 來源 的樹與計數 | 修改 | 改成「區域 > 來源」的分組，加一組「未歸屬」。 |
| B9 | `list_sources(domain, topic)` | `library.py:549-592` | 依書架篩選來源 | 修改 | 篩選條件改成 `region_id`。搜尋不變。 |
| B10 | 主題登記簿 `TopicRegistry`、`topics.jsonl` | `sai/knowledge/topics.py:1-133` | 每個（領域名稱, 主題名稱）一個 `tpc_` | 刪除 | 沒有主題層。星群之後另設計成 Sai 的產出。 |
| B11 | 整理提案 `LibraryReorg`、`proposals.jsonl` | `sai/knowledge/library_reorg.py:1-722` | 模型提出「領域 / 主題 / 名稱」，主人接受後寫書架 | 刪除 | 這是第二套分類器。它自由命名領域（`library_reorg.py:62-73`），還會改名區域（`:505-555`）。只留 `consented_models`（`:88-101`），移到別處，因為 `refine.py:30` 與 `library_jobs.py:41` 會用到。 |
| B12 | 書架上限 `MAX_DOMAINS=8`、`MAX_TOPICS=9`、`shelf_full` | `library_reorg.py:35-36`、`:123-138` | 書架數量上限 | 修改 | `MAX_DOMAINS` 移到 `domain_formation`，它已經在用（`domain_formation.py:534-542`）。`MAX_TOPICS` 刪除。 |
| B13 | 歸屬 `DomainPlacementStore.attach`／`detach` | `sai/runtime/domain_placement.py:243-280` | 主人掛上或拿下歸屬 | 保留 | 「移到區域」就是一筆主人歸屬。 |
| B14 | 區域 `DomainCandidateStore` | `sai/runtime/domain_candidate.py:187-518` | 區域本身、改名（`:442`）、顯示名稱（`:476`）、拒絕（`:405`）、確認（`:423`） | 保留 | 唯一的分類。合併區域的功能目前沒有，見決定 8。 |
| B15 | 區域形成 | `sai/runtime/domain_formation.py:124-560` | 從訊號與來源成長形成區域、寫歸屬 | 保留 | 唯一的區域寫入者。只改 `MAX_DOMAINS` 的來源（B12）。 |
| B16 | 星圖投影 `PersonalWorldGraphService` | `sai/runtime/world_graph.py:40-128` | 讀區域、概念、歸屬 | 修改 | 加上每個來源的主區域，讓檔案庫與星圖讀同一個結果。 |
| B17 | 主張的主題連結 `ClaimTopic`、`_topic_of` | `sai/knowledge/claims.py:149-153`、`:318-322`、`:516-545` | 建立主張時，把證據來源的書架主題寫成連結 | 刪除（寫入） | 主張的區域改在讀取時，從證據來源的主區域推導（4.5）。 |
| B18 | 精華的目標鍵 `topic:<名稱>` | `sai/runtime/essence.py:604-672`、`:734-785` | 依主題名稱找成員並存結果 | 修改 | 改成 `region:<dom_id>` 與 `sources:<ids>`。現況有個問題：`list_sources(topic=名稱)` 不看領域（`essence.py:622-623`、`library.py:572-575`），兩個領域有同名主題時，成員會混在一起。 |
| B19 | 提煉計數 `topic_counts` | `sai/runtime/refine.py:478-491` | 每個（領域, 主題）已提煉幾份 | 修改 | 改成每個區域。 |
| B20 | 提煉稿 `refine` 其他部分 | `refine.py:1-477` | 一份來源一份提煉稿 | 保留 | 提煉稿掛在來源上，跟分類無關。 |
| B21 | 資料夾匯出 `ArchiveExport._planned`、`_add_group` | `sai/knowledge/archive_export.py:235-258`、`:325-336` | 依檔案庫樹寫 `NN_領域/NN_主題/檔名` | 修改 | 改成依主區域寫，見 4.7。 |
| B22 | 背景工作 `library_jobs` 的整理提案種類 | `sai/knowledge/library_jobs.py:41`、`:176-203`、`:551-559`、`:650`、`:762-817` | 在授權下跑整理提案 | 修改 | 刪掉整理提案種類，保留 `activate_growth` 種類（`:172`、`:274`、`:470`）。 |
| B23 | 啟用時成長 `activate_growth` | `sai/knowledge/activate_growth.py:23` | 只借用 `ReorgError` | 修改 | 錯誤類別移到別處。 |
| B24 | 區域報告 | `sai/knowledge/domain_report.py:509`、`:542` | 以 `dom_` 為鍵，只借用 `ReorgError` | 修改 | 同 B23。 |
| B25 | 區域訊號 `needs_shelf` 狀態 | `sai/runtime/domain_signal.py:111`、`:127` | 整理提案超過上限時標記 | 修改 | 只剩區域形成會用；名稱改成不帶「架」字（見第 6 節）。 |

### 2.2 伺服器 API

| # | 端點 | 位置 | 標記 | 理由 |
|---|---|---|---|---|
| A1 | `GET /v1/library`（檔案庫樹與提煉計數） | `sai/runtime/server.py:1148-1157` | 修改 | 回傳區域分組。 |
| A2 | `GET /v1/library/sources`、`/sources/{id}` | `server.py:1191-1217`、`:1218` 起 | 修改 | 篩選改用 `region_id`，來源頁回傳主區域與其他區域。 |
| A3 | `POST /v1/library/sources/{id}/shelf` | `server.py:1223-1243` | 刪除 | 換成「移到區域」。可以直接用 A9，或加一個薄的檔案庫端點呼叫 B13。 |
| A4 | `POST /v1/library/sources/{id}/title`、`/aliases` | `server.py:1244-1265` | 保留 | 改來源顯示名稱，不是分類。 |
| A5 | `POST /v1/library/order` | `server.py:1172-1185` | 刪除 | 見 B6。 |
| A6 | `/v1/library/reorganize*`、`/v1/library/proposals*` | `server.py:1186-1190`、`:1441-1480` | 刪除 | 見 B11。 |
| A7 | `/v1/library/grants`、`/jobs`、`/retrieval`、`/activate-growth` | `server.py:1186-1187`、`:1449-1461` | 保留 | 授權與工作框架，跟分類無關。 |
| A8 | `GET /v1/library/archive`、`archive.zip` | `server.py:1122-1146` | 修改 | 結構改變，見 4.7。 |
| A9 | `POST /v1/world/placements`、`/v1/world/placements/{id}` | `server.py:3545`、`:3791` | 保留 | 掛上與拿下歸屬。 |
| A10 | `/v1/world/domains*`（改名、確認、拒絕、命名建議） | `server.py:2358-2385`、`:3525`、`:3750` | 保留 | 區域的整理動作已經在這裡。 |
| A11 | `GET /v1/world/graph` | `server.py:2386-2392` | 修改 | 加上來源的主區域（B16）。 |
| A12 | `GET/POST /v1/essence` | `server.py:2019`、`:3347` | 修改 | 目標鍵改用區域（B18）。 |
| A13 | `/v1/claims?topic_id=` | `server.py:2028`、`:2781` | 修改 | 改成 `?region_id=`，在讀取時推導（4.5）。 |
| A14 | `GET /v1/library/refined/{id}` | `server.py:1159-1170` | 保留 | 提煉稿依 ID 讀取。 |

### 2.3 儲存檔

全部在 `shelves.jsonl` 的資料夾裡，或在各 store 自己的檔案。

| 檔案 | 位置 | 標記 | 理由 |
|---|---|---|---|
| `shelves.jsonl` | `library.py:161` | 修改 | 只留來源的顯示名稱與 `withdrawn`；新格式加版本號。`data/` 是測試資料，不遷移。 |
| `order.jsonl` | `library.py:163` | 刪除 | 見 B6。 |
| `topics.jsonl` | `topics.py:22` | 刪除 | 見 B10。 |
| `proposals.jsonl` | `library_reorg.py:162` | 刪除 | 見 B11。 |
| `claims*.jsonl` 裡的 `claim_topics` 列 | `claims.py:149-153` | 刪除（寫入） | 見 B17。舊列可讀可略過。 |
| `essence.jsonl` | `essence.py:746-748` | 修改 | 新目標鍵。 |
| `domain_candidates.jsonl` | `domain_candidate.py:209` | 保留 | 唯一的分類。 |
| `domain_placements.jsonl` | `domain_placement.py:145` | 保留 | 唯一的歸屬。 |
| `refined.jsonl` | ADR-115（`docs/source/decisions/ADR-115.json:12`） | 保留 | 掛在來源上。 |
| 匯出帳本 | `archive_export.py:143-144` | 修改 | 路徑規則改變，舊帳本讓下一次同步搬檔（現有 `_rename_directories`，`:424`）。 |

### 2.4 介面

以下的畫面描述來自讀元件程式碼，不是截圖。

| # | 項目 | 位置 | 標記 | 理由 |
|---|---|---|---|---|
| U1 | 檔案庫首頁 `HomeScreen` | `ui/src/features/v84/library/LibraryScreens.tsx:104-255` | 修改 | 書架區塊改成區域分組，加「未歸屬」。拖曳排序主題（`:218-231`）刪除。 |
| U2 | 書架頁 `ShelfScreen` 與目錄 `Directory` | `LibraryScreens.tsx:256-562`、目錄 `:370-392` | 修改 | 換成「區域頁」：來源清單、精華、主張。移架的目錄換成區域選單。 |
| U3 | 來源頁 `SourceScreen` | `LibraryScreens.tsx:563-842` | 修改 | 頂端由「書架」改成「主區域」與「也出現在」。改名、別名、原件、提煉不變。 |
| U4 | 提煉稿頁 `RefinedScreen` | `LibraryScreens.tsx:846-924` | 保留 | 跟分類無關。 |
| U5 | 匯入頁 `IntakeScreen` 的假放置建議（MOCK） | `LibraryScreens.tsx:928-933`、`:981-999` | 刪除 | 假資料，建議放在書架編號。 |
| U6 | 整理提案頁 `ReorgScreen` | `LibraryScreens.tsx:1006-1194` | 刪除 | 見 B11。 |
| U7 | 主題摘要版本與主題主張 `TopicReview` | `ui/src/features/v84/library/TopicReview.tsx:16-47`、`:299-334` | 修改 | 鍵改成區域 ID。 |
| U8 | 檢索同意 `RetrievalConsent` | `ui/src/features/v84/library/RetrievalConsent.tsx:14-104` | 保留 | 跟分類無關。 |
| U9 | 書架與星圖的名稱合併 `mapSkeleton`、`mapDomainNames`、`pickConceptsForMap` | `ui/src/features/v84/library/model.ts:96-178` | 刪除 | 用名稱合併兩份資料；沒有 `dom_` 時造假區域 `d.<b64>`（`:167-175`）。 |
| U10 | `shelfKey`、`domainKey`、`findShelf` | `model.ts:41-47`、`:200-214` | 刪除 | 以 base64 名稱當鍵。改用 `dom_` ID。 |
| U11 | 星圖量體 `domainStock` | `ui/src/features/v84/replica/domainStock.ts:144-151`、`:168-173`、`:209-223` | 修改 | 來源與主張目前用名稱對到區域。改成讀 API 回傳的區域 ID。概念已經用 ID（`:87-116`）。 |
| U12 | 星圖與檔案庫互跳 | `ui/src/features/v84/SaiWorkspace.tsx:257-265`、`:323-327`、`:437-443`；`ui/src/features/v84/replica/engine.js:857` | 修改 | 用 ID 互跳，不比對名稱。 |
| U13 | 舊版檔案庫 `LibraryView`、`shelfGesture`、`OrderGrip` | `ui/src/features/sai-home/knowledge/library/LibraryView.tsx:1-1127`、`shelfGesture.ts:1-65`、`OrderGrip.tsx:1-56` | 刪除 | 第二個檔案庫畫面，整份都建在書架上。仍有路由：`KnowledgeView.tsx:297-300`、`/legacy`（`ui/src/App.tsx:18`）。新版只借用其中的型別、`OrderGrip`、`shelfGesture`、`OriginalMarkdown`（`LibraryScreens.tsx:14-21`）。 |
| U14 | `OriginalMarkdown` | `ui/src/features/sai-home/knowledge/library/OriginalMarkdown.tsx:1-81` | 保留 | 讀原件，跟分類無關。可搬到 v84 資料夾。 |
| U15 | 舊版型別 `LibraryDomain`、`LibraryTopic`、`LibrarySource` | `ui/src/features/sai-home/knowledge/library/model.ts:8-44` | 修改 | 改成區域分組的型別，`UNCLASSIFIED`（`:107`）改成未歸屬。 |
| U16 | 匯出設定 `ArchiveFolder` | `ui/src/features/sai-home/settings/ArchiveFolder.tsx:6`、`:42-46` | 保留 | 畫面不變，匯出內容改變。 |

## 3. 做法比較

### 3.1 做法甲：拿掉書架主題層，分類只剩區域

分類只有區域與歸屬。檔案庫在區域下平鋪來源。星群之後另做，那時它是 Sai 產出的資料，不是現在的書架主題。

**資料：**

- 刪除 `topics.jsonl`、`order.jsonl`、`proposals.jsonl`。
- `shelves.jsonl` 只留來源的顯示名稱與 `withdrawn`。
- 來源的主區域在讀取時，由歸屬推導（4.1）。

**刪改量。** 算法：整份刪除的檔案用 `wc -l`；部分改動用盤點表的函式行號範圍相加。數字是行數的上限，不是 diff 行數。測試只算碰到的檔案數，用 `grep -rlE` 在 `tests/` 與 `ui/src/` 找符號。

| 類別 | 刪除 | 改寫 |
|---|---|---|
| 後端 | 約 1,000 行：`topics.py` 133、`library_reorg.py` 約 706（722 減掉要搬走的 `consented_models` 16）、`library.py` 約 138（B4 33、B5 26、B6 65、B7 14）、`server.py` 路由約 80（A3、A5、A6） | 約 400 行：`library.py` 約 200（B2、B3、B8）、`claims.py` 約 50、`essence.py` 約 30、`refine.py` 14、`archive_export.py` 24、`library_jobs.py` 整理提案種類（未精算，推測 100 到 200 行） |
| 介面 | 約 1,500 行：`LibraryView.tsx` 1,127、`shelfGesture.ts` 65、`OrderGrip.tsx` 56、`ReorgScreen` 189、`mapSkeleton` 一帶 83（`model.ts:96-178`）、MOCK 匯入建議約 25 | 約 470 行：`HomeScreen` 書架區塊約 80、`ShelfScreen` 307 改成區域頁、`domainStock` 約 45、`TopicReview` 與互跳約 40 |
| 測試（碰到的檔案數） | 碰到 `TopicRegistry`／`topics.jsonl`／`tpc_`：7 個；碰到整理提案：28 個；碰到移架或排序：16 個；碰到 `mapSkeleton`：6 個。這些集合會重疊。 | — |

**畫面變化：**

- 檔案庫首頁：區域分組，每組列出來源，加一組「未歸屬」。
- 區域頁取代書架頁。
- 整理提案頁消失。
- 星圖只有兩層：區域 > 提煉稿與概念。

**風險：**

1. 使用者失去依匯入資料夾的分組。
   - 處理：「來源資料夾」改成來源欄位與篩選條件。
   - 匯出時，保留在區域資料夾下（4.7）。
2. 沒有啟用成長的來源沒有概念，所以沒有歸屬，會全部進「未歸屬」。這是真實狀態，不是錯誤，但「未歸屬」可能很長。3m 測試資料推導結果是 100／100 未歸屬，不過那是測試資料的概念沒有 `source_refs` 造成的。
3. 效能：現在的 `domain_name` 對每份來源掃 2,000 個候選（`library.py:824-838`）。檔案庫樹要改成一次建好索引，否則來源多時會慢。這一點是推論，沒有量測。
4. 刪掉整理提案，就沒有「Sai 幫我改來源顯示名稱」的功能。主人仍可手動改名（A4）。

### 3.2 做法乙：書架主題轉成星群，書架領域改存區域 ID

`tpc_` 變成星群。書架列的 `domain` 改存 `dom_` ID。整理提案流程保留。

**資料：**

- `shelves.jsonl` 存 `domain_id` 與 `topic_id`。
- `topics.jsonl` 改以（`domain_id`, 名稱）為鍵，並在上架時就建立 ID。這就是 SAI-382 的工作。
- `proposals.jsonl` 的目標改成 `dom_` ID。

**刪改量。** 算法同上。

| 類別 | 刪除 | 改寫 |
|---|---|---|
| 後端 | 約 0 行 | 約 800 行：`library.py` 約 300（同甲的範圍，但全部是改寫）、`topics.py` 133（改鍵、上架時建 ID）、`library_reorg.py` 約 250（`_write` `:323-472`、`accept` `:566-600`、改名區域 `:505-565`：模型提的名稱要對到 `dom_` 或新建區域）、`claims.py` 約 8、`essence.py` 約 30、`archive_export.py` 約 10、伺服器路由改 ID 約 50 |
| 介面 | 約 85 行（名稱合併的程式） | 約 400 行以上：`LibraryScreens` 全部的 `shelfKey` 改 ID、`mapSkeleton` 改用 ID 合併、`domainStock`、星圖把主題節點從 `rs_<shelfKey>` 改成 `tpc_`（`engine.js:27`）。舊版 `LibraryView` 要嘛同步改，要嘛一樣刪除。 |

**畫面變化：**

- 檔案庫幾乎不變。
- 星圖從一開始就有三層：區域 > 星群（現在的書架主題）> 提煉稿。

**風險：**

1. 仍然是兩份。書架列記錄來源的 `domain_id`，歸屬也記錄來源與概念對區域的關係。主人移架和區域形成會寫出不同答案，就是 1.2 表格的 C 列，只是從名稱換成 ID。
2. 星群不是 Sai 的產出。書架主題來自匯入資料夾路徑或檔案類型（`library.py:98-129`）。整理提案的規則本身也把 `檔案`、`影片`、`網址` 列為「不是主題」（`library_reorg.py:47-50`）。這違反 Owner 的決定：星圖只畫 Sai 的產出，星群由 Sai 生成。
3. 概念沒有主題。星群裡只會有提煉稿，概念掛在區域上、星群外，第三層並不完整。
4. 整理提案繼續是第二個區域寫入者。它請模型自由命名領域，並且在上限時改名區域（`library_reorg.py:383-401`、`:505-555`）。要保留它，就要把模型的名稱對到 `dom_`，或替它新建區域。這等於又接上一條兩套之間的同步，違反本單的限制。
5. `tpc_` 大多還不存在（3m：40 個主題只有 6 列），乙要先做完 SAI-382。

### 3.3 比較與建議

| 項目 | 甲 | 乙 |
|---|---|---|
| 分類存幾份 | 1 份：區域與歸屬 | 2 份：書架列與歸屬，改用 ID 對應 |
| 刪除行數（上限） | 約 2,500 | 約 85 |
| 改寫行數（上限） | 約 870 | 約 1,200 |
| 星圖層數 | 2 層，星群之後做 | 3 層，第三層是匯入資料夾 |
| 符合「星圖只畫 Sai 的產出」 | 是 | 否 |
| 符合「不設計同步」 | 是 | 否（整理提案要對到區域） |
| SAI-382 | 取消 | 必做 |

**建議：做法甲。** 乙改的行數其實比甲多，而且留下兩份資料，正是本單要消除的東西。乙「刪得少」是事實，但本單的目標是只留一份，所以刪得少不是優點。

## 4. 各問題的建議答案

### 4.1 一份來源屬於幾個區域；資料夾匯出用哪一個

**建議：在星圖上可以屬於多個區域，在檔案庫與匯出中只有一個「主區域」。主區域在讀取時推導，不另外儲存。**

推導規則，依序：

1. 這份來源有主人掛上的歸屬（`attach`，`support_kind = EXPLICIT_USER_NAMED`，觀察來源是 `manual:`，`domain_placement.py:250-255`）時，用最新的那一筆。
2. 否則，把來源本身與它的概念的有效歸屬，依區域加總 `observation_count`，取最多的區域。
3. 數量相同時，取建立最早的區域，讓匯出不會因為新觀察而來回搬檔。

理由：

- 歸屬本來就是多對多（`domain_placement.py:1-15`），星圖不必改。
- 匯出只能放一個位置。
- 現在的規則是「最晚觀察的一筆」（`library.py:821-822`），每次有新觀察，匯出的檔案就可能搬家。改成「支持最多」比較穩定。

來源頁在主區域旁，列出「也出現在」的其他區域。

### 4.2 沒有區域的來源放哪裡

**建議：放在「未歸屬」。** 它是一個顯示用的分組，不是一個區域，不占 `MAX_DOMAINS` 名額，也不存成任何資料。理由：

- 沒有歸屬就是沒有分類。造一個假區域，又會變成第二份資料。
- 現在的 `未分類` 是一個真的書架名稱（`library.py:27`），會被寫進 `shelves.jsonl`，合併後不再需要。

### 4.3 使用者的整理動作，以及每個動作改哪一筆資料

| 動作 | 建議 | 改的資料（只有一筆） |
|---|---|---|
| 搬移來源到另一個區域 | 有 | 一筆 `DomainPlacement`：來源對新區域的主人歸屬（`attach`，`domain_placement.py:243`）。如果舊的主區域也是主人掛的，再 `detach` 那一筆（`:266`）。這時改的是兩列，但都在同一份資料裡。 |
| 區域改名 | 有 | 一筆 `DomainCandidate`：`set_display_name`（`domain_candidate.py:476`）。檔案庫、星圖、匯出都讀它，所以一次改完。 |
| 合併兩個區域 | 先不做（決定 8） | 如果要做：在被併的區域寫一筆 `merged_into`，讀取時把它的歸屬算到目標區域。要新增欄位，現在沒有這個功能。 |
| 排序 | 不做（決定 6） | 無。檔案庫依來源數排序，星圖依版面排序。 |
| 改來源顯示名稱 | 有（照舊） | 一列來源記錄（`shelves.jsonl` 精簡後的版本）。不是分類。 |
| 拒絕或確認區域 | 有（照舊） | 一筆 `DomainCandidate`（`domain_candidate.py:405`、`:423`）。 |
| 刪除來源 | 新增（另開工單） | 一列來源記錄（`withdrawn`）。原件位元組不動，符合「原件不被修改」。現在只有內部改分類時會用到 `withdraw`（`server.py:1540`）；檔案庫畫面沒有刪除按鈕。 |

### 4.4 精華掛在哪一層

**建議：掛在區域，以及使用者選的一組來源。星群做好以後，再加上星群。**

- 目標鍵從 `topic:<名稱>` 改成 `region:<dom_id>`。原本的 `sources:<ids>` 保留（`essence.py:734-743`）。
- 成員是主區域等於該區域的來源。
- 區域可能比主題大。現有的分批讀取（每批 8 份，`essence.py:26`、`:425-476`）與呼叫上限（`essence.py:111`）可以處理，但花費會變多。這是推論，沒有量測。

理由：

- 用 ID 當鍵，改名不會讓存好的精華失效。
- 現在依名稱找成員，兩個領域有同名主題時會混在一起（B18），這個問題也一起消失。

### 4.5 主張的 `topic_ids` 改指向什麼；SAI-383 還剩什麼

**建議：主張不再存分類連結。主張的區域在讀取時推導，就是它所有證據來源的主區域（聯集）。**

- `ClaimTopic` 不再寫入（`claims.py:516-545`）。
- 讀取結果中的 `topic_ids` 換成推導出來的 `region_ids`。
- 舊的 `claim_topics` 列可以讀取並略過（`data/` 是測試資料，不遷移）。

理由：

- 證據本來就指向 `source_id`，來源的主區域又是推導出來的。從證據推導，就不必再存第三份分類。
- 來源搬到別的區域時，主張自然跟著走，不必寫任何主張資料。

SAI-383 原本要做「依證據來源的現行書架推導主題」。合併後，它剩下的工作是：依證據來源的主區域推導區域、提供 `GET /v1/claims?region_id=`、介面改用它。「建立時的 topic 保留為歷史」這一項不再需要。

### 4.6 檔案庫畫面的前後差異

前後都是依元件程式碼寫的描述，不是截圖。本單沒有在隔離環境啟動介面截圖。

| 畫面 | 現在（依程式碼描述） | 合併後 |
|---|---|---|
| 檔案庫首頁 | 日期、問候、統計列（來源／領域／主題／被引用）、搜尋、「需要你」清單、檢索同意、主張面板。之後是「書架」：每個領域一個區塊，標題列有名稱、數量、「在地圖上」連結，下面是主題列（拖曳把手、名稱、書背、精華標記、數量）與直接放在領域下的來源。最後是最近的來源（`LibraryScreens.tsx:104-255`）。 | 統計列改成來源／區域／未歸屬／被引用。「書架」改成「區域」：每個區域一個區塊，區塊內直接列出來源（名稱、類型、來源資料夾、已提煉狀態）。最後一組是「未歸屬」。沒有拖曳把手，也沒有主題列。 |
| 書架頁 → 區域頁 | 標題是主題或領域名稱，描述列有數量、啟用數、被引用數。之後是精華、摘要版本、主題主張、可拖曳的來源清單，以及「目錄」：所有領域與主題的清單，可以點選或拖曳來移架（`:256-562`）。 | 標題是區域名稱，旁邊是「在星圖上看」。之後是精華（區域層）、區域主張、來源清單。移動來源改成來源列上的「移到區域…」選單，只列出現有區域。沒有目錄。 |
| 來源頁 | 上方小標是「檔案庫 · 書架」。標題有改名鉛筆，描述列有類型、位置、日期、版本、被引用、啟用狀態。按鈕有開啟原件、問 Sai、提煉、開啟提煉稿。下面是摘要、原件、長出的概念、版本、別名、同書架的其他來源（`:563-842`）。 | 小標改成主區域（可點），旁邊是「也出現在」。新增「來源資料夾」欄位與「移到區域…」。「同書架的其他來源」改成「同區域的其他來源」。新增「刪除」（另開工單）。其他不變。 |
| 提煉稿頁 | 正文、可點的 `[n]` 引用、編者補充（目前是空的）、參考、省略的段落（`:846-924`）。 | 不變。 |
| 匯入頁 | 待啟用的列、一次啟用的同意，下面是寫死的 MOCK 放置建議（`:928-1002`）。 | 刪除 MOCK 區塊，其他不變。 |
| 整理提案頁 | 工作階段條、同意框、提案卡（從 領域／主題 → 到 領域／主題、改名、理由、接受或略過）、全部接受（`:1006-1194`）。 | 刪除。 |
| 舊版檔案庫（知識面板的「檔案庫」分頁、`/legacy`） | 三欄：左邊是領域與主題樹，中間是來源清單與整理提案，右邊是來源抽屜（`LibraryView.tsx`）。 | 刪除。知識面板的這個分頁改成連到新版檔案庫。 |

### 4.7 資料夾匯出與 zip 的結構（SAI-354）

現在的結構是 `NN_領域/NN_主題/檔名`，編號來自書架順序（`archive_export.py:241-248`）。直接放在領域下的來源，寫在 `NN_領域/檔名`。

**建議改成 `<區域顯示名稱>/<來源資料夾>/檔名`。**

- 「來源資料夾」就是原件匯入時的相對路徑（`collection_path` 的上層，`library.py:114-121`）。沒有資料夾的來源，直接放在區域資料夾下。
- 沒有區域的來源放在 `未歸屬/`。
- 拿掉 `NN_` 編號，因為已經沒有書架順序（決定 6）。
- zip 與資料夾用同一份規劃（`archive_export.py:181-190` 已經如此），所以兩者一起改。

理由：

- 區域來自唯一的分類。
- 資料夾路徑是原件本身的事實，不是第二套分類。
- 這樣使用者匯入的資料夾結構，在匯出時還在。

路徑改變後，現有的 `_rename_directories`（`archive_export.py:424`）與帳本會在下一次同步時搬檔，不會覆蓋使用者改過的檔案（`archive_export.py:1-7`）。

## 5. 受影響的 ADR 與規格

| 文件 | 相關規則 | 處理 |
|---|---|---|
| ADR-117（書架就是領域與主題） | `docs/source/decisions/ADR-117.json:9`：書架等於領域名稱與主題名稱；順序在 `order.jsonl`；上限 8 個領域、9 個主題；保留 `tpc_` | **取代。** 新 ADR 寫明：分類只有區域與歸屬，主區域在讀取時推導，未歸屬不是區域。 |
| ADR-112（主張存放） | `ADR-112.json:9` 第 1 點：主張經由證據來源的書架連到主題；`:10`：整理提案改名時帶走主題 ID | **修改** 第 1 點與 `:10`：主張的區域在讀取時推導。狀態、證據、計數不變。 |
| ADR-115（提煉稿） | `ADR-115.json:8`：檔案庫放原件，星圖放提煉稿；`:9` 第 5 點：星圖主題顯示 已提煉 x／y；`:12`：`refined.jsonl` 在書架旁 | **小修改。** 第 5 點的「主題」改成區域。原件與提煉稿分開的原則，已經符合本決定。 |
| ADR-116（單向匯出資料夾） | `ADR-116.json:9`：匯出是可見書架的投影；資料夾前綴來自書架順序 | **修改** 為 4.7 的結構。 |
| ADR-035（區域候選，已併入 ADR-036） | `ADR-035.json:8`：區域有自己的 store；依正規化名稱判斷相等；知識對區域多對多；顯示名稱；`:13`：區域與 galaxy 的關係仍未決 | **修改。** 加上主區域推導規則（4.1），並寫明檔案庫讀這個結果。galaxy 那一項由 SAI-387 處理。 |
| ADR-036 | 已在 2026-11-06 停用並併入 ADR-035（`docs/source/DECISIONS.json:37`） | 不用處理。詞彙表 `docs/handbook/00-start-here/glossary.md:39` 還引用它，由 SAI-390 修正。 |
| ADR-037、ADR-085、ADR-089、ADR-096 | 歸屬治理、授權檔位置、啟用寫書架、區域報告 | 不受影響。ADR-089 有一句「同一次書架寫入」（`ADR-089.json:10`），只需改用語。 |
| `docs/source/spec/topics.yaml` | `:6`：主題是一個領域下的一個名稱，ID 是 `tpc_`；`:8`：整理提案時 `carry`；`:9`：星圖改名只影響之後的上架，這句話等於承認有兩份 | **停用**（`python scripts/ctx.py retire`）。 |
| `docs/source/spec/claims.yaml` | `:8` 檔案位置；`:9` `claim_topics` 列；`:18` 反證連到反證來源的主題；`:21` 連結不跟著移架 | **修改** 主題連結的文字（4.5）。 |
| `docs/source/spec/refined_documents.yaml` | `:13` `GET /v1/library` 每個主題的提煉計數；`:14` 星圖主題顯示 已提煉 x／y | **修改** 成每個區域。 |
| `docs/source/spec/knowledge_library.yaml` | `:7` 領域 > 主題 > 來源；`:8` 每份來源都有書架；`:9` 主人優先；`:11` 自動上架抄區域名稱；`:12` 書架與排序路由；`:14` 排序 | **大幅改寫。** 刪 `:7-9`、`:11`、`:14`。保留 `:10`（原件不改）、`:13`（閱讀），以及 `:12`、`:16` 裡的匯入、刪除、匯出路由。 |
| `docs/source/spec/library_reorg.yaml` | `:10`–`:14`：命名規則、上限、改名區域、書架身分 | **停用**（若 Owner 同意刪除整理提案，決定 3）。 |
| `docs/source/spec/library_jobs.yaml` | `:7`：唯一的工作種類是 `library_reorg` | **修改。** 這句已經過時：程式裡另有 `activate_growth` 種類（`library_jobs.py:172`）。 |
| `docs/source/spec/knowledge_intake_collections.yaml` | `:12`：匯入後是 領域 > 主題 > 來源；`:14`：正式領域由整理提案決定，上限 8 | **修改：** 區域只由區域形成決定。 |
| `docs/source/spec/system.yaml` | `:51-61` 重述 ADR-116／117 | 加一個新版本條目，歷史不改。 |
| 手冊 `docs/handbook/02-how-sai-works/sources-library.md` | `:9-13` 檔案庫與星圖的分工表（已符合）；`:37`、`:82` 還寫書架「編號」 | 修改。這是保護路徑，由架構師改。 |

ADR-115 以外的這些修改，屬於架構變更。依 `AGENTS.md` 第 23 行，要先有 Owner 明確同意，再依序：升規格版本 → 改 SPEC → 新增 ADR → 記 LOG → 改 CURRENT_STATE。新增 ADR 前，要依「新增 ADR 之前」的規則，逐一比對生效中的 ADR。

## 6. 合併後的名詞表草稿

| 名詞 | 現在 | 合併後 | 取代成 |
|---|---|---|---|
| 檔案庫 | 匯入的原件，依書架排列 | 留下 | 原件清單：匯入、閱讀、刪除、匯出 |
| 星圖 | Sai 的產出 | 留下 | 不變 |
| 區域 | 星圖上的 `DomainCandidate` | 留下，唯一的分類名稱 | — |
| 領域 | 檔案庫的第一層（名稱字串） | **停用**（見決定 2） | 區域 |
| 主題 | 檔案庫的第二層（`tpc_`） | **停用** | 沒有直接替代。之後由 Sai 生成的那一層叫星群。 |
| 書架 | 一個（領域, 主題）位置 | **停用** | 主區域（一份來源在檔案庫中的位置） |
| 待歸架 | 檔案庫中還沒有位置的來源 | **停用** | 未歸屬 |
| 未歸屬 | 星圖上沒有區域的東西 | 留下，兩個畫面共用 | — |
| 未分類 | 程式裡的書架名稱 `UNCLASSIFIED`（`library.py:27`） | **停用** | 未歸屬 |
| 封存 | 整理提案用的封存書架（`library_reorg.py:34`） | **停用**（隨整理提案刪除） | 刪除來源 |
| 主區域 | 無 | **新增** | 一份來源在檔案庫與匯出中的那一個區域 |
| 來源資料夾 | 無（現在混在主題裡） | **新增** | 原件匯入時的相對資料夾，是原件的事實，不是分類 |
| 星群 | 尚未建造 | 留下 | Sai 生成的中間層，之後再做 |
| 提煉、已提煉、待提煉、提煉稿 | — | 留下 | 不變 |
| 精華 | 從書架主題抽取 | 留下 | 從區域或使用者選的來源抽取 |

英文識別字（`DomainCandidate`、`domain_ref`）不改名，這和 SAI-390 的原則相同。

## 7. 後續工單清單與順序

建議順序（後面的工單依賴前面的）：

1. **ADR 與規格。** 新 ADR 取代 ADR-117；修改 ADR-112、115、116、035；處理第 5 節列出的規格。由架構師撰寫，Owner 核准後才開始實作。
2. **後端：主區域與單一分類。**
   - 加入主區域推導（B3、B16），一次建好索引。
   - `tree` 與 `list_sources` 改成區域分組（B8、B9）。
   - 刪除自動上架、移架、排序、主題登記簿（B2、B4–B7、B10）。
   - `shelves.jsonl` 精簡成來源記錄並加版本號。
   - 「移到區域」改用歸屬（B13、A3）。
3. **後端：刪除整理提案。** 刪除 B11、B22 的整理提案種類，以及 A6；把 `consented_models`、`ReorgError`、`MAX_DOMAINS` 搬家。跟第 2 張都會改 `server.py` 與 `library.py`，所以排在第 2 張之後，不同時進行。
4. **主張、精華、提煉計數改讀區域。** 由 SAI-383 改寫而成：B17、B18、B19、A12、A13。
5. **介面：檔案庫畫面。**
   - 依 4.6 改檔案庫首頁、區域頁、來源頁（U1–U3、U5–U7、U15）。
   - 刪除整理提案頁與舊版 `LibraryView`（U6、U13），並把 `OriginalMarkdown` 搬到 v84 資料夾。
6. **介面：星圖只讀單一分類。** 由 SAI-389 改寫而成：刪除 `mapSkeleton` 的名稱合併（U9、U10），`domainStock` 與互跳改用 ID（U11、U12）。星圖節點改成提煉稿與概念。
7. **資料夾匯出新結構**（B21、A8），依 4.7。
8. **檔案庫刪除來源**（4.3 最後一列）。這是 Owner 要的新能力：匯入、刪除、匯出。可以在第 2 張之後的任何時間做。
9. **名詞統一。** SAI-390 保留，依第 6 節的名詞表執行，排在第 1 張之後。
10. **星群設計。** 另開一張 Spike：星群是 Sai 生成的資料，概念與提煉稿都能放進去。不從書架主題轉來。

既有的四張工單：

| 工單 | 處理 | 理由 |
|---|---|---|
| SAI-382 書架身分：領域與主題建立穩定 ID | **取消** | 沒有書架，就不需要書架 ID。它要解決的「區域對應改用 ID」，由主區域推導直接解決。 |
| SAI-383 主張目前歸屬：由證據來源的現行架位推導 | **改寫**（第 4 張） | 「讀取時推導、不寫主張資料」的精神保留，對象從書架主題改成區域。 |
| SAI-389 星圖只畫 Sai 的產出 | **改寫**（第 6 張），保留目標 | 「書架主題退出星圖」會自動成立，因為主題層已經刪除。剩下的工作是：提煉稿與概念成為節點，以及刪除名稱合併。 |
| SAI-390 名詞統一 | **保留** | 名詞表改用第 6 節的版本。 |

SAI-386、387、388 不受影響。SAI-387 刪掉 Galaxy 後，區域就只剩 `DomainCandidate`，正好是本設計的前提。

## 8. 需要 Owner 決定的事項

| # | 決定 | 選項 | 建議 |
|---|---|---|---|
| 1 | 採用哪個做法 | 甲：只留區域與歸屬，刪除主題層；乙：主題轉星群，書架改存區域 ID | **甲。** 只有甲是一份資料，乙仍是兩份，而且星群不是 Sai 的產出。 |
| 2 | 唯一的分類叫什麼 | 「區域」；「領域」 | **區域。** 它是 Sai 的產出，星圖已經用這個詞；「領域」會讓人想到檔案庫自己的分類。 |
| 3 | 整理提案流程 | 全部刪除；精簡成「Sai 建議來源的主區域」 | **全部刪除。** 區域命名已經有命名建議（`server.py:3525`），搬移由主人手動做。建議主區域的功能，等有需要時再做成「建議一筆歸屬」。 |
| 4 | 主區域規則與多區域顯示 | 照 4.1（主人掛的 > 支持最多 > 最早）；或者沿用現在的「最晚觀察」 | **照 4.1**，並在來源頁列出「也出現在」。 |
| 5 | 匯出結構 | `區域/來源資料夾/檔名`；`區域/檔名`；保留 `NN_` 編號 | **`區域/來源資料夾/檔名`，不加編號。** |
| 6 | 排序 | 不再排序；只保留區域順序（新的一份小資料） | **不再排序。** 這會拿掉 SAI-356 做的拖曳排序。 |
| 7 | 精華掛在哪一層 | 區域與自選來源；只做自選來源，等星群 | **區域與自選來源。** 區域較大時花費會增加，要接受這一點。 |
| 8 | 合併區域 | 先不做；現在做（新增 `merged_into` 欄位） | **先不做。** 改名與搬移已經足夠第一版使用。 |
| 9 | 星圖層數 | 先兩層（區域 > 提煉稿與概念），星群之後做；現在就要三層 | **先兩層。** 這是在新前提下，重新確認先前「兩層」的決定。 |
| 10 | 區域上限 `MAX_DOMAINS = 8` | 保留在區域形成；取消 | **保留。** 搬到 `domain_formation`，它已經在用（`domain_formation.py:534-542`）。 |

## 9. 本單做了什麼、沒做什麼

做了：

- 讀了第 2 節列出的後端模組、API、介面，以及第 5 節的 ADR 與規格。介面與 ADR 的盤點，由兩個唯讀的子代理讀檔整理，引用的行號我抽查過其中的後端部分。
- 在暫存資料夾跑了兩次隔離資料（1.2）。

沒做：

- 沒有截圖。檔案庫畫面是依元件程式碼描述的。
- 沒有改任何程式、規格、ADR、翻譯檔、`docs/atlas/`、`ROADMAP.yaml`、`LOG.jsonl`。
- 沒有呼叫模型，沒有寫 Owner 的 `data/`，沒有碰 8787。
- 第 3 節的行數是範圍上限，不是實際 diff。`library_jobs.py` 的整理提案部分沒有精算。
- 主區域推導的效能沒有量測。

測試指引：無（本單只交設計文件）。

## 附錄 A：`count_domains.py`

```python
import json, os, sys
from collections import Counter
sys.path.insert(0, sys.argv[1])
from sai.cognition.candidates import KnowledgeCandidateStore
from sai.knowledge.library import UNCLASSIFIED, Library
from sai.knowledge.topics import TopicRegistry
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.domain_candidate import DomainCandidateStore, normalize_label
from sai.runtime.domain_placement import DomainPlacementStore
from sai.vocabulary import REJECTED_STATUS

WS = "workspace.local-default"
knowledge = WorkspaceKnowledgeStore(persist=True)
domains, placements = DomainCandidateStore(persist=True), DomainPlacementStore(persist=True)
lib = Library(WS, root=knowledge.root, knowledge=knowledge, placements=placements, domains=domains,
              candidates=KnowledgeCandidateStore(persist=True))
current = {sid: r for sid, r in lib._current_map().items() if not r.get("withdrawn")}
shelf_domains = Counter(str(r.get("domain") or "") for r in current.values())
active = [d for d in domains.list_all(workspace_id=WS) if d.lifecycle != REJECTED_STATUS]
names = {normalize_label(n): d.id for d in active for n in [d.label, d.display_name or "", *d.aliases] if n}
agree = sum(1 for sid, r in current.items() if lib.domain_name(sid) == r.get("domain"))
print(json.dumps({
    "sources_on_shelves": len(current), "shelf_domains": len(shelf_domains),
    "matching": sum(normalize_label(n) in names for n in shelf_domains),
    "not_matching": sum(normalize_label(n) not in names for n in shelf_domains),
    "rederived_equal": agree, "rederived_differs": len(current) - agree,
    "shelf_topics": len({(r.get("domain"), r.get("topic")) for r in current.values() if r.get("topic")}),
    "topic_registry_rows": len(TopicRegistry.for_library(lib).rows()),
}, ensure_ascii=False))
```

輸出（節錄，3m）：`"sources_on_shelves": 100, "shelf_domains": 8, ... matching 8, not_matching 0, rederived equal 0 / differs 100（全部是 未分類）, "shelf_topics_distinct": 40, "topic_registry_rows": 6`。1m：30、3、3、0、0／30、15、3。

## 附錄 B：`drift_paths.py`

```python
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from sai.knowledge.library import Library
from sai.knowledge.models import Source, SourceKind
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind, normalize_label
from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation

WS = "workspace.local-default"
root = Path(sys.argv[2])
domains, placements = DomainCandidateStore(persist=False), DomainPlacementStore(persist=False)
lib = Library(WS, root=root / "knowledge", placements=placements, domains=domains, staging_root=root / "staging")
obs = lambda ref: DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=ref, explicit_user_named=True)
def place(s, d, ref):
    placements.record_or_reinforce(workspace_id=WS, knowledge_ref=s.id, domain_ref=d.id, observation=PlacementObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=ref, reason="x", explicit=True))
def src(i, title):
    s = Source(id=f"source.ingest.run{i}", source_kind=SourceKind.ARTICLE, title=title)
    lib._cache[s.id] = s
    return s

pricing = domains.form_or_reinforce(workspace_id=WS, label="定價", observation=obs("o1"))
growth = domains.form_or_reinforce(workspace_id=WS, label="成長", observation=obs("o2"))
a, b, c, d, e = (src(i, t) for i, t in enumerate("ABCDE"))
place(a, pricing, "p1"); lib.shelve(a)                                   # Sai 自動上架
place(b, growth, "p2"); lib.shelve(b); domains.set_display_name(growth.id, name="成長策略")  # 區域改名
place(c, pricing, "p3"); lib.shelve(c); lib.reshelve(c.id, domain="我的專案", topic="草稿")   # 主人移架
place(d, pricing, "p4"); lib.shelve(d); lib.place(d.id, domain="行銷", topic="定價策略", title="D", reason="proposal")  # 接受提案
place(e, pricing, "p5"); place(e, growth, "p6"); lib.shelve(e)          # 兩個區域
# 之後對每份來源印出：書架領域、寫入者、是否為區域名稱、domain_name() 現值、歸屬的區域數
```

輸出即 1.2 第二張表：書架領域 `定價`、`成長`、`我的專案`、`行銷`；對得上區域 2 個，對不上 2 個。
