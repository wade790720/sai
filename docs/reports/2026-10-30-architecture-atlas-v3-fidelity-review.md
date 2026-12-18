# Architecture Atlas V3 全頁對照與修正報告

日期：2026-10-30（Asia/Taipei）
分支：docs/architecture-atlas-v3
檢查起點：6944fc20c196afc65636317301e26893b161f1ca
參考：Owner 核對的桌面 V3 HTML、sai-ideal-v3.jsx、sai-ideal-v3-data.json，以及本 session 提供的對照圖。
結果：本輪發現的內容與視覺差異已修正，工程驗證通過，Owner 視覺／產品驗收仍待確認。未 push 或 merge。

## 逐頁對照結果

這次從原版逐頁盤點，涵蓋 16 個原版視角及 Docs 加入的運作旅程，共 17 個視角。沒有以「能顯示、沒有溢出」代替內容與構圖對照。

| 視角 | 發現與修正 |
| --- | --- |
| 全貌 | 恢復入口圖示、物件標籤、Workspace 分區、四模型入口、完整流程與治理分工。九系統卡片補回現有支點／未來方向敘事，不再只列能力名稱。平板入口與九系統恢復三欄，四模型保持兩欄。 |
| 個人理解 | 恢復 Evidence／證據等雙語層名、四色圓形編號、主說明＋補充說明、綠／紫／藍／藍敘事標籤、箭頭節奏與結果回饋圖示。移除未完成／待驗收能力計數，補齊三種回饋訊號、解釋／預測／因果支持、Memory 關係與不產生 confidence 分數。 |
| Library | 七環節逐一恢復現有支點、完整目標、近期實作取捨三層色塊，預設開啟 Capture。進度證據移到可展開區，並恢復快取／升格紀錄雙卡、依賴版本資料、三種升格條件、不加按鈕、只增版本與 008 前檢查儲存選擇。 |
| 落地路線 | 恢復直向版本路線及紫色建議優先驗證區，不再只有折疊標題，也補回三項評測／成本關卡、真模型授權與上限、按功能歸戶用量帳。正式目標與門檻仍取自 canonical Roadmap。 |
| 設計取捨 | 恢復八項取捨卡片及五項設計／開放議題，ADR 與能力證據另可展開，不再由兩張 ADR 卡取代整頁。 |
| 運作旅程（Docs 增補） | 核對五條端到端旅程、系統連結與治理條件，並修正步驟序號被樣式隱藏的問題，五條旅程都明確呈現 1～4。 |
| Runtime | 恢復三層敘事、Task 與 Personal Context 關係，並逐字保留原版三條不變量：四模型責任、視窗／逐字稿／Task 分工、不同完成條件。守護證據明示局部範圍。 |
| Sources / Library | 恢復三層敘事與七環節目標，並保留 bytes／修訂／PDF 錨點區分，以及開頁不等於付費重算授權。來源路徑與局部測試入口補齊。 |
| Self | 恢復三層敘事、四層責任與三條不變量。假說契約引用 ADR-084 真實狀態。個人確認、效用、預測、因果與證據摘要各自保留意義。 |
| Memory | 恢復 Outcome、可信 History、CASE、PATTERN／PROCEDURE、有界回想、手動 Self Review 及未來回饋循環說明。三條原版不變量與不同生命週期完整保留。 |
| Knowledge | 恢復有範圍知識、局部關聯與跨主題目標，三條原版不變量完整保留。來源副本不增加獨立佐證；舊違反紀錄是否已在完整語意層修復仍標未核實。 |
| Models | 恢復路由、隱私、模型鏈、影子評測、用量與有上限基準的敘事，並保留 caller allow-list 覆蓋尚未核實、模擬不證明真模型品質、API Key 不是外送授權。 |
| Agency | 恢復三層敘事、Grant／Checkpoint／Receipt 分工、可逆性及未知結果不重送。對照／測試必須實際完成才能證明跨入口語意相容。 |
| Governance | 恢復各入口權限分離、用途 profile、實際閘門、個資與 Kernel 邊界，並引用 ADR-085，不把共用介面當萬能授權。 |
| Surface | 恢復三層敘事、不同視角的分工與三條原版不變量。Atlas 明示為本分支工作、Owner 待驗收；Legacy、PR-only、工程驗證與產品驗收不混用。 |
| World Model | 恢復局部支點／完整目標／設計方向三層。Domain Signals 等不代表完整 World Model，沒有完整 Roadmap 節點仍明示。 |
| Goal Model | 恢復局部支點／完整目標／設計方向三層。目標、成功判準、優先順序、限制、衝突與結果回訪保留，不宣稱完整 Goal Model 已完成。 |

## 共用版面與操作

- 原版 1008px 外框、左右內距與置中保留，主要內容約 960px，細讀頁最多 800px。手機單欄，四模型在較寬畫面兩欄，三欄群組在平板／桌面維持三欄。
- 恢復圖例底色與圓點、導覽圖示、圓形編號、主次文字、回饋箭頭及一致間距，並使用 Sai 現有色彩 token，保留 Docs 的背景與外殼。
- 實際截圖抓到 Docs 的標題／段落樣式覆蓋 Atlas，造成標題上下留白與字級錯誤，已加上限定 Atlas 的樣式範圍。手機理解主文與補充說明為 16px。
- WHAT／HOW／WHY、程式／Docs 映射、進度／工程驗證／Owner 驗收仍可展開閱讀。直接 capability 深連結會展開對應證據。舊頁與 Roadmap 往返、鍵盤操作、返回導覽保留。
- 27 條原版中文不變量逐條對照實際 DOM，文字完整保留，英文同步翻譯，原始程式／測試路徑逐一確認存在並補回。證據入口不等於本次跑過所有產品行為或產品已驗收。

## 有意保留的資料差異與理由

1. ADR-084／085 在基準分支已是 accepted，不再沿用桌面 V3 的「待寫 ADR」。設計 accepted 仍不等於能力已實作或 Owner 產品驗收。
2. 不複製 2026-10-29 的 Notion 進度與排期。十張 LIB-IDEAL 票保留目標，但目前 canonical Roadmap 沒有這十張票的正式 URL 映射，介面明示缺少映射，不創網址、不推定狀態、不修改 Notion。
3. 版本名稱、目標與門檻引用正式 Roadmap，包含分開的 v1／v1.1 與擱置區。紫色建議仍是設計取捨，沒有新建已核准工作或里程碑。
4. 保留既有 Docs 外殼、Current／Ideal／Gaps、能力與證據導航，以及已授權加入的 L3 五條旅程。這些是整合功能，沒有覆蓋原頁路由或建立第二份狀態資料庫。
5. 原版 Agency 中「欄位對上就是相容證明」改為依正式決策要求實際對照及測試，並保留原有目的、範圍、用途閘門，沒有新增 accepted 契約。
6. 舊 canonical Scene 維持 Legacy 語意，沒有直接改成 current。World／Goal 仍是完整責任方向，相關局部能力不等於完整模型。

## 驗證與證據範圍

- 前端：41 個測試檔／242 項通過；app／node TypeScript 通過；本次變更檔案的 oxlint 無警告。
- Docs／Roadmap Python：27 項通過，exit 0。Windows pyreadline 在結束時仍有既有 finalizer 警告，不影響測試通過。
- Docs validation、generated bundle、Vite build：通過，既有大型 chunk 提示仍存在。
- 全頁對照：170 個情境，17 視角 × zh-TW／en × 320／375／768／1280／2560px。檢查內容、原版不變量、色彩、欄數、編號、寬度與溢出。
- 最後修整：30 個情境覆核全貌、個人理解、旅程的三欄、字級／間距及有序步驟，並更新相應截圖。
- 既有導覽：156 個情境通過，包含模式、鍵盤、唯一錨點、系統重入、現代／相容 Docs 路由、Roadmap 往返與舊流程圖。
- 流程回歸：10 個情境通過，確認四張原版流程卡、色彩、12px 間距與底部回訪。
- 上述 UI 檢查零頁面錯誤、零 MOCK 回應、零 runtime 請求，所有外部及 runtime 來源均被阻擋。
- 本次只改 Docs，未重跑原始整合的完整 Python 3415 passed／1 skipped，該結果仍明確屬於原始整合，不移用成最新全套驗證。

### 檢查中發現並修正的問題

初次 TypeScript 檢查發現未使用的 import 與新增模型欄位未同步，已修正。第一輪截圖確認 Docs 樣式仍壓過 Atlas；重新限定範圍後，標題 margin 實測為 0、層名 16px。初版長截圖被 Docs 內部捲動區裁切，已替換為完整內容擷取。Fast Refresh 的共用常數警告已透過純資料模組解決。逐頁視覺覆核另外抓出平板三欄及旅程編號問題，已修正並以 30 個最後情境覆核。

## Screenshots Captured

證據均在本 chat 的 .design/architecture-atlas-v3/screenshots，不進 Git。原版 16 頁取自原始 HTML。為離線還原圖示，只提供既有本機 Lucide 套件作為圖示 runtime，未改原版文字、版面或樣式。重建版 17 頁，各有中英文 × 1280／768／375px，共 102 張，原版 16 張，合計 118 張。

版面先在 1280×800、768×1024、375×812 的視窗檢查。完整內容截圖僅暫時增加視窗高度，避免內部捲動區裁切，寬度與 Atlas 樣式不變，擷取後恢復視窗。另以 320 與 2560px 做邊界檢查。全部畫面透過 17 張六欄對照板及 4 張原版對照板逐頁檢視，並單獨檢查關鍵完整畫面。

| 視角 | 中文截圖 | 英文截圖 | 原版截圖 |
| --- | --- | --- | --- |
| overview | zh-TW-overview-1280.png, zh-TW-overview-768.png, zh-TW-overview-375.png | en-overview-1280.png, en-overview-768.png, en-overview-375.png | reference-overview-1280.png |
| understanding | zh-TW-understanding-1280.png, zh-TW-understanding-768.png, zh-TW-understanding-375.png | en-understanding-1280.png, en-understanding-768.png, en-understanding-375.png | reference-understanding-1280.png |
| library | zh-TW-library-1280.png, zh-TW-library-768.png, zh-TW-library-375.png | en-library-1280.png, en-library-768.png, en-library-375.png | reference-library-1280.png |
| journeys | zh-TW-journeys-1280.png, zh-TW-journeys-768.png, zh-TW-journeys-375.png | en-journeys-1280.png, en-journeys-768.png, en-journeys-375.png | Docs 增補 |
| roadmap | zh-TW-roadmap-1280.png, zh-TW-roadmap-768.png, zh-TW-roadmap-375.png | en-roadmap-1280.png, en-roadmap-768.png, en-roadmap-375.png | reference-roadmap-1280.png |
| decisions | zh-TW-decisions-1280.png, zh-TW-decisions-768.png, zh-TW-decisions-375.png | en-decisions-1280.png, en-decisions-768.png, en-decisions-375.png | reference-decisions-1280.png |
| runtime | zh-TW-runtime-1280.png, zh-TW-runtime-768.png, zh-TW-runtime-375.png | en-runtime-1280.png, en-runtime-768.png, en-runtime-375.png | reference-runtime-1280.png |
| sources | zh-TW-sources-1280.png, zh-TW-sources-768.png, zh-TW-sources-375.png | en-sources-1280.png, en-sources-768.png, en-sources-375.png | reference-sources-1280.png |
| self | zh-TW-self-1280.png, zh-TW-self-768.png, zh-TW-self-375.png | en-self-1280.png, en-self-768.png, en-self-375.png | reference-self-1280.png |
| memory | zh-TW-memory-1280.png, zh-TW-memory-768.png, zh-TW-memory-375.png | en-memory-1280.png, en-memory-768.png, en-memory-375.png | reference-memory-1280.png |
| knowledge | zh-TW-knowledge-1280.png, zh-TW-knowledge-768.png, zh-TW-knowledge-375.png | en-knowledge-1280.png, en-knowledge-768.png, en-knowledge-375.png | reference-knowledge-1280.png |
| models | zh-TW-models-1280.png, zh-TW-models-768.png, zh-TW-models-375.png | en-models-1280.png, en-models-768.png, en-models-375.png | reference-models-1280.png |
| agency | zh-TW-agency-1280.png, zh-TW-agency-768.png, zh-TW-agency-375.png | en-agency-1280.png, en-agency-768.png, en-agency-375.png | reference-agency-1280.png |
| governance | zh-TW-governance-1280.png, zh-TW-governance-768.png, zh-TW-governance-375.png | en-governance-1280.png, en-governance-768.png, en-governance-375.png | reference-governance-1280.png |
| surface | zh-TW-surface-1280.png, zh-TW-surface-768.png, zh-TW-surface-375.png | en-surface-1280.png, en-surface-768.png, en-surface-375.png | reference-surface-1280.png |
| world | zh-TW-world-1280.png, zh-TW-world-768.png, zh-TW-world-375.png | en-world-1280.png, en-world-768.png, en-world-375.png | reference-world-1280.png |
| goal | zh-TW-goal-1280.png, zh-TW-goal-768.png, zh-TW-goal-375.png | en-goal-1280.png, en-goal-768.png, en-goal-375.png | reference-goal-1280.png |

檢查 JSON：work/atlas-full-fidelity-check.json、work/atlas-final-polish-check.json、work/atlas-v3-browser-results.json、work/atlas-process-v3-check.json。證據清單與原始來源雜湊：work/atlas-full-review-manifest.json。對照板：.design/architecture-atlas-v3/boards。

## Docs 影響與交接

1. 節點：九系統、四模型閱讀入口、四層理解、Library 七環節與五旅程，既有穩定 ID 保留。
2. 手冊：中英文 Architecture Atlas 同步補充 V3 閱讀與證據方式。
3. Roadmap：正式能力、狀態、目標與門檻不改，只投影與導覽。
4. CURRENT_STATE：僅更新 Docs Atlas 的工程與對照記錄，Owner 驗收保持 pending。
5. SPEC／ADR：不修改、不新增 accepted 契約。
6. 語言：原版敘事、控制及說明中英同步；原始 canonical 中文內容保留語言標示。
7. 未解資料：十張 LIB-IDEAL 的正式 URL 映射缺少。完整 World／Goal 與未來能力仍依原規劃，不在本輪實作。

本輪沒有留下待修的已知視覺差異，這是指定版面、內容與導覽範圍的工程結論，不代表 Owner 已完成產品驗收。Sai Core、正式資料、8787、付費 Provider、Notion、SPEC、DECISIONS、ROADMAP 及 Scene 均未修改。僅透過 devlog.py 追加工程 LOG 與必要的開發鏡像。獨立分支留供 Owner 檢查，未 push／merge。

## Owner 後續調整：所有頁面同寬，移除全域切換

Owner 最新要求其他頁面與全貌左右對齊，因此移除先前依獨立 V3 保留的 800px 細讀寬度。六個分頁、九系統及 World／Goal 詳情都使用全貌相同的內容寬度，保留置中 1008px 外框與外側留白。返回按鈕也對齊相同左緣。此最新偏好取代前文的 800px 細讀規格。

頁首「現況／理想／差距」原本只篩選可展開的能力證據，不切換主架構圖，容易造成誤解，現已移除。相關能力完整列出，未來能力不再被預設篩選隱藏，每項進度、main 實作、工程驗證、Owner 驗收與 Legacy 標示仍引用正式資料。能力深連結及 Roadmap 往返保留。中英文手冊與空清單說明同步更新，沒有殘留切換模式的提示。

本次驗證：242 src tests、app/node TypeScript、oxlint、Docs validation/bundle、Vite build 通過；171 個邊界／完整證據情境通過（17 視角 × 2 語言 × 5 寬度，加一項未來能力完整性）；既有 156 個導覽情境更新後通過，含鍵盤展開及現代／相容路由往返。零頁面錯誤、MOCK 回應或 runtime 請求。證據：task work/atlas-width-controls-check.json、work/atlas-aligned-zh-TW-overview.png、work/atlas-aligned-zh-TW-understanding.png，以及對應英文截圖。前文 118 張畫面屬前次全頁對照；本次調整另以量測及新截圖覆核。未重跑與本次 UI 調整無關的完整 Python 套件。Owner 驗收仍 pending，未 push 或 merge。
