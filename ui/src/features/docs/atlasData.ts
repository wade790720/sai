import type { LocalText } from './atlasModel'
import { atlasGuards } from './atlasGuards'

/** Narrative and navigation only. Progress, acceptance, versions and tickets come from the docs bundle. */
export interface AtlasSystem {
  id: string; name: string; title: LocalText; what: LocalText; how: LocalText; why: LocalText
  capabilities: string[]; pages: string[]; code: string[]; guards: { rule: LocalText; evidence: string[]; caveat?: LocalText }[]
}
export const atlasSystems: AtlasSystem[] = [
  { id:'atlas.runtime', name:'Runtime', title:['情境、任務與協作中樞','Context, tasks and orchestration'],
    what:['組裝一次協作需要的情境，協調回答與背景認知。','Assemble bounded context and coordinate answers with background cognition.'],
    how:['HTTP → SaiCore → 問題分類 → Context → Models；回答保存與背景工作各有完成條件。','HTTP → SaiCore → question classification → Context → Models; answer persistence and background jobs have separate completion conditions.'],
    why:['讓下一次協作能接續問題，同時看得見失敗發生在哪裡。','Continue ongoing work while keeping failure boundaries visible.'],
    capabilities:['core-loop','conversation','answer-then-relate','conversation-memory','contextual-recall','task-continuity','goal-recommendations'], pages:['cognitive-loop','overview'], code:["sai/runtime/core.py", "sai/runtime/context.py", "sai/runtime/cognition_worker.py", "sai/runtime/librarian.py", "tests/test_runtime_durability_001.py"],
    guards:atlasGuards['atlas.runtime'] },
  { id:'atlas.sources', name:'Sources / Archive', title:['可理解、可溯源、可維護的檔案庫','An understandable, traceable, maintainable archive'],
    what:['保存原件、出處、修訂與歸屬，產生有界衍生理解。','Keep originals, provenance, revisions and placements, with bounded derived understanding.'],
    how:['匯入、分段與修訂辨識 → 整理提案 → Essence/檢索；外送前通過用途專屬授權。','Import, segment and identify revisions → organization proposals → essence and retrieval; purpose-specific consent precedes egress.'],
    why:['讓收藏能回到實際工作，並能回溯到當時使用的來源。','Reuse collected material in real work and trace the source version used.'],
    capabilities:['knowledge-intake','knowledge-library','source-alias-ui','essence-synthesis','semantic-extraction'], pages:['sources-library','knowledge'], code:["sai/knowledge/library.py", "sai/knowledge/library_jobs.py", "sai/runtime/essence.py", "sai/knowledge/ingestion/pipeline.py", "sai/knowledge/library_reorg.py", "tests/knowledge/test_library_reorg.py", "tests/knowledge/test_essence.py", "tests/knowledge/test_source_revisions.py", "tests/knowledge/test_lib_ideal_002_r3_independent.py"],
    guards:atlasGuards['atlas.sources'] },
  { id:'atlas.self', name:'Self', title:['可被檢查與修正的個人理解','Inspectable, correctable personal understanding'],
    what:['保留本人陳述、觀察與假說的差異。','Distinguish statements, observations and hypotheses about the person.'],
    how:['Evidence → Inference → Prediction → Validation；共用假說契約與審查畫面，各類各自儲存。','Evidence → Inference → Prediction → Validation; one hypothesis contract and review surface, with per-kind stores.'],
    why:['避免把推測當成本人事實，並讓理解可隨新證據修正。','Avoid turning inference into personal fact and revise understanding with new evidence.'],
    capabilities:['personal-context','self-document','personal-world','self-model','hypothesis-contract','prediction-ledger','epistemic-engine'],pages:['personal-context'],code:["sai/runtime/personal_context.py", "sai/runtime/self_document.py", "sai/runtime/world_router.py", "sai/runtime/domain_formation.py", "tests/test_self_document_001.py"],
    guards:atlasGuards['atlas.self'] },
  { id:'atlas.memory', name:'Memory', title:['有連續性、能再使用的經驗','Continuous, reusable experience'],
    what:['保存結果與經驗，形成可審查的規律或做法候選。','Keep outcomes and experiences to form reviewable pattern or procedure candidates.'],
    how:['Outcome → 可信 History → CASE → PATTERN/PROCEDURE 候選 → 人確認 → 有界回想。','Outcome → trusted History → CASE → PATTERN / PROCEDURE candidates → human confirmation → bounded recall.'],
    why:['讓過去經驗能幫助下一次工作，同時保留適用範圍與反例。','Reuse experience while retaining scope and counterexamples.'],
    capabilities:['memory','outcome-learning','conversation-memory','weekly-review','contextual-recall','proposals','self-review-loop'],pages:['memory-learning','self-review'],code:["sai/runtime/memory.py", "sai/runtime/learning.py", "sai/runtime/outcome.py", "sai/runtime/self_review.py", "tests/test_mvp004.py", "tests/test_mvp005.py"],
    guards:atlasGuards['atlas.memory'] },
  { id:'atlas.knowledge', name:'Knowledge', title:['可溯源、可反駁的知識','Traceable, challengeable knowledge'],
    what:['保存主張、來源、候選與關係，支援有依據的回答。','Keep claims, sources, candidates and relations for grounded answers.'],
    how:['來源取得與引用檢查 → 候選提案 → 人治理 → 有範圍檢索；跨域發現由真實需要觸發。','Acquisition and quote checks → candidates → human governance → scoped retrieval; real needs trigger cross-domain discovery.'],
    why:['找到資料與主張成立是兩件事，引用需要保留權威與限制。','Finding material differs from establishing a claim; citations retain authority and limitations.'],
    capabilities:['knowledge-model','knowledge-growth','knowledge-retrieval','research','citations','triggered-discovery','epistemic-engine'],pages:['knowledge','sources-library'],code:["sai/knowledge/models.py", "sai/cognition/grounding.py", "sai/runtime/research.py", "sai/knowledge/workspace_store.py", "sai/runtime/growth_service.py", "sai/runtime/knowledge_retriever.py"],
    guards:atlasGuards['atlas.knowledge'] },
  { id:'atlas.models', name:'Models', title:['可替換、可評測的推理引擎','Replaceable, measurable inference engines'],
    what:['在隱私、可用性與明確路由限制內選擇引擎。','Select engines within privacy, availability and explicit routing constraints.'],
    how:['Provider 路由 → 模型鏈 → 有界呼叫與用量紀錄；Reflex 的 shadow 與正式使用分開。','Provider routing → model chain → bounded calls and usage records; distinguish shadow Reflex from formal use.'],
    why:['更換模型不改變認知資產所有權，也不應繞過授權。','Changing models preserves ownership and must not bypass authorization.'],
    capabilities:['model-router','model-chain','providers','reflex','reflex-formal'],pages:['model-router'],code:["sai/models/routing.py", "sai/models/usage.py", "sai/runtime/reflex.py", "sai/models/route_health.py", "tests/test_model_chain_001.py", "tests/test_model_router.py"],
    guards:atlasGuards['atlas.models'] },
  { id:'atlas.agency', name:'Agency', title:['可授權、可追溯的實際行動','Authorized, traceable action'],
    what:['在明確權限內完成工作並留下結果。','Carry out work under explicit authority and retain outcomes.'],
    how:['共用授權欄位+用途 profile → 執行前檢查 → 工具 → 行動收據；checkpoint 只保存進度。','Shared grant fields + purpose profile → pre-action checks → tool → action receipt; checkpoints retain progress.'],
    why:['讓人知道允許了什麼、實際做了什麼、能否回退。','Make permission, actual effects and reversibility inspectable.'],
    capabilities:['skills','proposals','permissions','grant-primitive','tool-loop','action-receipts'],pages:['self-review','trust-integrity'],code:["sai/runtime/skills.py", "sai/runtime/proposal.py", "sai/knowledge/library_jobs.py", "sai/cognition/capabilities.py", "docs/source/ROADMAP.yaml"],
    guards:atlasGuards['atlas.agency'] },
  { id:'atlas.governance', name:'Governance', title:['貫穿所有入口的信任與控制','Trust and control across all entry points'],
    what:['定義所有權、範圍、同意、預算與稽核界線。','Define ownership, scope, consent, budgets and audit boundaries.'],
    how:['共同欄位：目的、scope、Provider/工具、預算、到期、撤銷、授權人/途徑/時間；用途 profile 只縮限。','Common fields: purpose, scope, provider/tool, budget, expiry, revocation and authorization actor/via/time; profiles only narrow authority.'],
    why:['文件、模型輸出與 API Key 都不能創造權限。','Documents, model output and API keys cannot create authority.'],
    capabilities:['runtime-safety','permissions','grant-primitive','test-isolation','kernel-workspace','saas-alpha','team-workspace'],pages:['data-boundaries','trust-integrity','legacy'],code:["sai/runtime/http_input.py", "sai/cognition/capabilities.py", "sai/jsonl_store.py", "sai/runtime/core.py", "tests/test_core_workspace_read_isolation_001.py", "docs/source/DECISIONS.json"],
    guards:atlasGuards['atlas.governance'] },
  { id:'atlas.surface', name:'Surface', title:['安靜、連續、看得懂的協作介面','Quiet, continuous, understandable collaboration'],
    what:['呈現工作、知識、審查與文件的入口。','Expose work, knowledge, reviews and documentation.'],
    how:['沿用 V4 與 Docs 路由；Atlas 投影同一份 Roadmap/State，舊 Scene 另標 Legacy。','Retain V4 and Docs routes; Atlas projects the same Roadmap/State, while old Scenes remain Legacy references.'],
    why:['讓理解架構與查看進度能互相導航，避免兩套真相。','Navigate between architecture and progress without a second status database.'],
    capabilities:['v4-home','knowledge-views','dev-docs-portal','installer-v1-5','team-workspace'],pages:['overview','architecture','legacy'],code:["ui/src/features/docs/views/HandbookView.tsx", "ui/src/features/docs/ArchitectureAtlas.tsx", "scripts/build_docs_bundle.py", "ui/src/features/sai-home/SaiHomeNext.tsx", "ui/src/features/docs/SaiFlow.tsx", "ui/src/features/dev-docs/DevDocsView.tsx", "ui/src/features/dev-docs/RoadmapMapView.tsx"],
    guards:atlasGuards['atlas.surface'] },
]

export const libraryStages: {name:string; text:LocalText; capability:string}[] = [
  {name:'Capture',text:['保留原件、修訂、來源與 PDF 頁碼。','Keep originals, revisions, provenance and PDF pages.'],capability:'knowledge-intake'},
  {name:'Understand',text:['有界萃取與彙整；長文件與語意品質需量測。','Bounded extraction and synthesis; measure long-document and semantic quality.'],capability:'essence-synthesis'},
  {name:'Classify',text:['歸屬、別名與整理提案，保留人的位置選擇。','Placements, aliases and organization proposals preserve human placement choices.'],capability:'knowledge-library'},
  {name:'Connect',text:['支持、反例與條件差異；由真實問題觸發。','Support, counterexamples and conditional differences, triggered by real questions.'],capability:'triggered-discovery'},
  {name:'Govern',text:['貫穿全程的 scope、同意、採納與撤銷。','Scope, consent, adoption and revocation across all stages.'],capability:'runtime-safety'},
  {name:'Retrieve',text:['詞彙、別名、改寫及跨語言再利用；以基準選方法。','Lexical search, aliases, rewrites and cross-language reuse; choose methods by evaluation.'],capability:'knowledge-retrieval'},
  {name:'Maintain',text:['過時檢查、依賴與受授權重算；紀錄只增版本。','Staleness, dependencies and authorized recomputation; records only gain versions.'],capability:'knowledge-library'},
]
export const libraryDesign: {goal:LocalText;approach:LocalText}[] = [
  {goal:['各入口覆蓋、修訂沿革與真實資料品質。','Coverage across intake paths, revision lineage and real-data quality.'],approach:['相同 hash 不能取代修訂鏈；引用錨點與修訂辨識分開驗證。','Identical hashes do not replace revision chains; verify citation anchors separately from revision identification.']},
  {goal:['可量測的長文件理解與語意支持檢查。','Measurable long-document understanding and semantic support checks.'],approach:['以跨章依賴、衝突與遺漏的測試集驗證；分段再合併是候選方法。','Evaluate cross-chapter dependencies, conflicts and omissions; segment-and-consolidate is a candidate method.']},
  {goal:['可靠整理品質與低操作負擔。','Reliable organization with low interaction burden.'],approach:['先驗收現有提案與 Owner 位置優先；畫面完成不表示整理品質達標。','Evaluate proposals and Owner placement priority first; a finished screen does not establish organization quality.']},
  {goal:['跨文件、跨區域的支持、反例與條件差異。','Support, counterexamples and conditional differences across documents and topics.'],approach:['先按需或事件觸發，不預設全庫掃描；同區域不是最終能力上限。','Start on demand or from events, without default full-library scans; same-topic relations are not the final limit.']},
  {goal:['保存規則、可撤銷政策與一致生命週期治理。','Retention rules, revocable policies and consistent lifecycle governance.'],approach:['共同授權欄位保留用途專屬閘門；政策與每次工作授權分層定義。','Shared grant fields retain purpose-specific gates; distinguish policy from per-job authorization.']},
  {goal:['跨語言語意搜尋與有依據的再利用。','Cross-language semantic search and grounded reuse.'],approach:['先量召回率與錯誤再選方法；語意檢索不預先指定向量庫。','Measure recall and errors before choosing methods; semantic retrieval does not prescribe a vector database.']},
  {goal:['依賴失效、安全增量重算、差異與覆核。','Dependency invalidation, safe incremental recomputation, diffs and review.'],approach:['先按需失效與重算；外送仍需有效授權、預算與去重控制。','Start with on-demand invalidation and recomputation; egress still requires valid grants, budgets and deduplication.']},
]
export const understandingLayers: {name:string;title:LocalText;intent:'foundation'|'design'|'future';text:LocalText;detail:LocalText;capability:string;decision?:string}[] = [
  {name:'Evidence',title:['Evidence / 證據','Evidence'],intent:'foundation',text:['保留原始表達、選擇、情境與結果。','Preserve original statements, choices, context and outcomes.'],detail:['已有 transcript、來源 span、Outcome、CASE；個人假說的證據整合依相關能力另行驗證。','Transcript, source spans, Outcome and CASE are foundations; evidence integration for personal hypotheses requires separate capability verification.'],capability:'personal-context'},
  {name:'Inference',title:['Inference / 推論','Inference'],intent:'design',text:['形成有適用範圍、可被推翻的個人假說。','Form scoped, falsifiable personal hypotheses.'],detail:['一份假說共用契約（claim、scope、support、counter、version、lifecycle）；一個審查畫面；Self、PATTERN、PROCEDURE、Domain 各自儲存。','One hypothesis contract (claim, scope, support, counter, version, lifecycle), one review surface, and per-kind Self, PATTERN, PROCEDURE and Domain stores.'],capability:'hypothesis-contract',decision:'ADR-084'},
  {name:'Prediction',title:['Prediction / 預測','Prediction'],intent:'future',text:['在結果發生前保存預期、條件與推翻準則。','Freeze expectations, conditions and falsification criteria before outcomes.'],detail:['預測只在每日想起、每週回顧裡順帶產生；不開新觸發；每週有上限；人標「重大決定」才進預測帳本。此為設計方向，非已實作宣告。','Predictions arise only within daily recall or weekly review, without new triggers and with a weekly cap. Only Owner-marked major decisions enter the ledger. This is design intent, not an implementation claim.'],capability:'prediction-ledger'},
  {name:'Validation',title:['Validation / 驗證','Validation'],intent:'future',text:['對照實際結果，保留判斷與修正歷史。','Compare real outcomes and preserve judgment and revision history.'],detail:['記錄驗證對象、先前版本、方法、證據及結果；last_validated 時間戳本身不代表驗證完成。','Record the validation target, prior version, method, evidence and outcome; a last_validated timestamp alone does not establish completed validation.'],capability:'epistemic-engine'},
]

/** V3's reading backbone. These describe responsibilities, never completion or acceptance. */
export const atlasProcess: {intent:'foundation'|'design'|'future';title:LocalText;body:LocalText;systems:string[];capabilities:string[];prefix?:string}[] = [
  {intent:'foundation',title:['取得與整理','Acquire and organize'],body:['保存原件與出處；提供歸屬、名稱、候選及有依據的萃取。','Preserve originals and provenance; provide placements, names, candidates and grounded extraction.'],systems:['atlas.sources'],capabilities:['knowledge-intake','knowledge-library','essence-synthesis']},
  {intent:'design',title:['理解情境與形成建議','Understand context and recommend'],body:['結合目標、限制、知識與經驗，形成可檢查的選項與取捨。','Combine goals, constraints, knowledge and experience into inspectable options and trade-offs.'],systems:['atlas.runtime','atlas.self','atlas.knowledge','atlas.memory'],capabilities:['core-loop','personal-context','hypothesis-contract','goal-recommendations']},
  {intent:'future',title:['受治理行動','Governed action'],body:['授權內執行任務；有上限、有收據，遇到不確定或超出範圍時停止。','Act within explicit grants and limits, retain receipts, and stop on uncertainty or out-of-scope work.'],systems:['atlas.agency','atlas.models'],capabilities:['grant-primitive','tool-loop','action-receipts']},
  {intent:'design',title:['結果回訪與修正','Revisit outcomes and revise'],body:['區分有用、正確與預測成功；依真實結果和反例修正理解與做法。','Separate usefulness, correctness and predictive success; revise understanding and methods using outcomes and counterexamples.'],systems:['atlas.memory','atlas.self','atlas.knowledge'],capabilities:['outcome-learning','self-review-loop','epistemic-engine'],prefix:'Outcome'},
]
export const atlasModelViews: {id:string;name:string;title:LocalText;foundation:LocalText;design:LocalText;body:LocalText;boundary:LocalText;capabilities:string[]}[] = [
  {foundation:['Domain Signals/Candidates/Placements 是局部支點，與舊 Universe 分開；不代表完整 World Model。','Domain Signals, Candidates and Placements are partial foundations, separate from the old Universe, not a complete World Model.'],design:['人物、專案、環境變化與事件關係如何表示，依實際任務需要設計；Task 可以先做好。','Represent people, projects, environmental changes and events according to real task needs; Task can be built first.'],id:'atlas.model.world',name:'World Model',title:['情境與世界','Context and world'],body:['理解人物、專案、環境變化與事件之間的關係，讓建議能回到當下情境。','Understand people, projects, environmental changes and events so recommendations fit the situation.'],boundary:['完整 World Model 是 SPEC 的設計方向，尚無完整 Roadmap 能力節點。Personal World、Domain 與 Task 是相關局部支點，不等於完整模型；Task 可以先做好。','A complete World Model is SPEC design intent with no complete Roadmap node. Personal World, Domain and Task are related partial foundations, not the complete model; Task can be built first.'],capabilities:['personal-world','knowledge-views','task-continuity']},
  {foundation:['GOAL/PROJECT、個人限制與每日計畫是局部支點；不代表完整 Goal Model。','GOAL / PROJECT, personal constraints and daily plans are partial foundations, not a complete Goal Model.'],design:['目標、成功判準、優先順序、衝突與結果回訪的共同契約，依正式能力規劃設計。','Design shared goals, success criteria, priorities, conflicts and outcome revisits through canonical capability planning.'],id:'atlas.model.goal',name:'Goal Model',title:['目標與取捨','Goals and trade-offs'],body:['保留方向、成功判準、優先順序與限制，在衝突時形成可檢查的取捨，並回訪實際結果。','Retain direction, success criteria, priorities and constraints; make trade-offs inspectable and revisit real outcomes.'],boundary:['目標導向建議與 Task 連續性依各自 Roadmap 能力實作；這些映射不代表完整 Goal Model 已完成或產品已驗收。','Goal-driven recommendations and Task continuity follow their individual Roadmap capabilities. These mappings do not establish a complete or product-accepted Goal Model.'],capabilities:['goal-recommendations','task-continuity','personal-context']},
]
export const journeys: {id:string;title:LocalText;steps:LocalText[];systems:string[];capabilities:string[];boundary:LocalText}[] = [
  {id:'atlas.flow.import',title:['檔案庫匯入','Archive import'],steps:[['原件與修訂','Originals and revisions'],['STAGING/預覽','STAGING / preview'],['人啟用與整理提案','Human activation and organization proposals'],['有界萃取、檢索與維護','Bounded extraction, retrieval and maintenance']],systems:['atlas.sources','atlas.knowledge','atlas.governance'],capabilities:['knowledge-intake','knowledge-library','essence-synthesis'],boundary:['外送前需用途專屬授權；匯入不等於確認知識。','Purpose-specific consent precedes egress; importing does not confirm knowledge.']},
  {id:'atlas.flow.understanding',title:['個人理解','Personal understanding'],steps:[['對話與真實選擇','Conversations and real choices'],['證據與推論','Evidence and inference'],['受限預測','Bounded predictions'],['結果、反例與修正','Outcomes, counterexamples and correction']],systems:['atlas.self','atlas.memory','atlas.governance'],capabilities:['personal-context','hypothesis-contract','prediction-ledger','epistemic-engine'],boundary:['本人陳述、行為觀察與理想自我分開；沉默不是確認。','Separate declarations, observations and aspirations; silence is not confirmation.']},
  {id:'atlas.flow.conversation',title:['一次對話','A conversation'],steps:[['UI → HTTP','UI → HTTP'],['查檔案庫與個人脈絡','Look in the Archive and Personal Context'],['有界情境 → 模型路由','Bounded context → model routing'],['回答保存 → 背景認知','Persist answer → background cognition']],systems:['atlas.surface','atlas.runtime','atlas.models','atlas.memory'],capabilities:['conversation','core-loop','model-router','answer-then-relate'],boundary:['回答與背景工作分開完成；工具迴圈不是現有對話流程的默認權限。','Answers and background jobs complete separately; conversation does not implicitly authorize a tool loop.']},
  {id:'atlas.flow.research',title:['Research','Research'],steps:[['研究問題與範圍','Question and scope'],['搜尋同意與預算','Search consent and budget'],['取得來源與檢查引文','Acquire sources and check quotes'],['回答 → 候選預覽 → 人保存','Answer → candidate preview → human save']],systems:['atlas.runtime','atlas.knowledge','atlas.models','atlas.governance'],capabilities:['research','citations','knowledge-growth'],boundary:['搜尋同意不等於 Knowledge 寫入同意；找到引文不等於事實成立。','Search consent is not Knowledge-write consent; matching a quote does not establish truth.']},
  {id:'atlas.flow.review',title:['Self Review','Self Review'],steps:[['有範圍的結果與經驗','Scoped outcomes and experience'],['審查證據與反例','Review evidence and counterexamples'],['形成調整提案','Form adjustment proposals'],['人採納；執行能力另檢查','Human adoption; check execution capability separately']],systems:['atlas.memory','atlas.self','atlas.agency','atlas.governance'],capabilities:['outcome-learning','self-review-loop','proposals','tool-loop'],boundary:['提案被接受不代表已執行；人工 Self Review 與未來完整閉環分開。','Accepting a proposal does not execute it; distinguish manual Self Review from the future full loop.']},
]
