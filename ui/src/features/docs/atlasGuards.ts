import type { LocalText } from './atlasModel'

/** All 27 original V3 invariants; evidence remains partial or unrecorded as stated. */
export const atlasGuards:Record<string,{rule:LocalText;evidence:string[];caveat?:LocalText}[]>={
  "atlas.runtime": [
    {
      "evidence": [],
      "caveat": [
        "完整規則尚無守護測試記錄。",
        "No complete-rule guarding test recorded."
      ],
      "rule": [
        "四模型描述認知責任，不預設四個服務或四份資料庫；Task 也不取代完整 World Model。",
        "Four models describe cognitive responsibilities, not four services or databases; Task does not replace a complete World Model."
      ]
    },
    {
      "rule": [
        "近期對話視窗、持久逐字稿與任務狀態分開；選入情境仍受 Workspace 範圍與預算限制。",
        "Separate recent conversation windows, durable transcripts and Task state; Workspace scope and budgets still bound context selection."
      ],
      "evidence": [
        "tests/test_core_workspace_read_isolation_001.py"
      ],
      "caveat": [
        "局部守護：Workspace 讀取隔離；近期視窗、逐字稿與 Task 的完整分工仍無守護測試。",
        "Partial guard: Workspace read isolation; the complete window/transcript/Task separation has no guarding test."
      ]
    },
    {
      "rule": [
        "回答保存、背景認知與工具執行有不同完成條件，不以其中一項成功代替整個任務完成。",
        "Answer persistence, background cognition and tool execution have separate completion conditions; none establishes completion of the whole task."
      ],
      "evidence": [
        "tests/test_runtime_durability_001.py"
      ],
      "caveat": [
        "局部守護：回合耐久；不涵蓋未來工具迴圈。",
        "Partial guard: turn durability, not the future tool loop."
      ]
    }
  ],
  "atlas.sources": [
    {
      "rule": [
        "Capture、Understand、Classify、Connect、Govern、Retrieve、Maintain 保留為完整目標；治理跨越全流程。",
        "Retain Capture, Understand, Classify, Connect, Govern, Retrieve and Maintain as the full goal; governance spans the entire flow."
      ],
      "evidence": [],
      "caveat": [
        "七環節完整品質尚待量測與產品驗收。",
        "Full seven-stage quality awaits evaluation and product acceptance."
      ]
    },
    {
      "rule": [
        "相同內容指紋只能識別相同 bytes 或衍生物過時，不能取代來源修訂父子鏈與 PDF 引用錨點。",
        "Identical content fingerprints identify identical bytes or stale artifacts, never replace revision parentage and PDF citation anchors."
      ],
      "evidence": [
        "tests/knowledge/test_source_revisions.py",
        "tests/knowledge/test_lib_ideal_002_r3_independent.py"
      ]
    },
    {
      "rule": [
        "開啟頁面不等於授權付費重算；人的編修、接受與引用歷史不能當可隨意丟棄的快取。",
        "Opening a page does not authorize paid recomputation; human edits, adoption and citation history are not disposable caches."
      ],
      "evidence": [
        "tests/knowledge/test_library_jobs.py"
      ],
      "caveat": [
        "只局部涵蓋 grant；紀錄升格的完整規則尚無守護測試。",
        "Only the grant is partially covered; the complete record-promotion rule has no recorded guarding test."
      ]
    }
  ],
  "atlas.self": [
    {
      "rule": [
        "Evidence → Inference → Prediction → Validation 保留為可檢驗理解的四種責任，不強制四個儲存或每次手填。",
        "Evidence → Inference → Prediction → Validation are four responsibilities of correctable understanding, not four mandatory stores or per-turn forms."
      ],
      "evidence": []
    },
    {
      "rule": [
        "本人確認、使用效用、行為預測與因果支持分開；支持及反例次數只是摘要，不能直接等於信心。",
        "Distinguish human confirmation, utility, behavioral prediction and causal support; support and counterexample counts are summaries, never confidence."
      ],
      "evidence": [
        "docs/source/DECISIONS.json"
      ],
      "caveat": [
        "ADR-084 是設計依據，非已實作證明；完整假說契約尚無守護測試。",
        "ADR-084 is design evidence, not implementation proof; no full-contract guarding test recorded."
      ]
    },
    {
      "rule": [
        "事前預測與事後解釋分開；保留假說版本、情境、反例、替代解釋與實際檢驗紀錄。",
        "Separate prior predictions from later explanations; retain hypothesis versions, evidence, counterexamples, alternative explanations and actual validation records."
      ],
      "evidence": []
    }
  ],
  "atlas.memory": [
    {
      "rule": [
        "Transcript、History、Outcome 與 MemoryRecord 各有用途；同一事件被多次提及不增加證據獨立性。",
        "Transcript, History, Outcome and MemoryRecord serve different purposes; repeated mentions of one event add no independent evidence."
      ],
      "evidence": []
    },
    {
      "rule": [
        "PATTERN 是規律候選；PROCEDURE 是明確建立的做法候選，不是確認後的 PATTERN。",
        "PATTERN is a candidate regularity; PROCEDURE is an explicitly established candidate method, not a confirmed PATTERN."
      ],
      "evidence": [],
      "caveat": [
        "完整語意不變量尚無守護測試記錄。",
        "No recorded test guards this complete semantic invariant."
      ]
    },
    {
      "rule": [
        "能被回想、本人覺得有用或被確認，都不自動表示經驗中的一般性主張已被證實。",
        "Recall, perceived usefulness and confirmation do not automatically establish general claims within an experience."
      ],
      "evidence": []
    }
  ],
  "atlas.knowledge": [
    {
      "rule": [
        "來源存在、引文找得到、候選被採納與命題成立分開；同一來源的副本不增加獨立佐證。",
        "Separate source existence, quote matching, candidate adoption and claim validity; copies of one source add no independent corroboration."
      ],
      "evidence": [],
      "caveat": [
        "V3 曾記錄違反，交 LIB-IDEAL-004/006；完整語意層是否修復尚未核實，不能以 002 的來源去重推定。",
        "V3 recorded a violation assigned to LIB-IDEAL-004 / 006. A full semantic fix is unverified; 002 source deduplication is insufficient proof."
      ]
    },
    {
      "rule": [
        "輕量依賴清單可以先行，但來源版本、條件、反例及下游引用不能因沒有圖服務而消失。",
        "Lightweight dependency lists may come first, but source versions, conditions, counterexamples and downstream references must remain without a graph service."
      ],
      "evidence": [],
      "caveat": [
        "關聯票 LIB-IDEAL-008；完整依賴維護尚無守護測試。",
        "Related ticket: LIB-IDEAL-008; no complete dependency-maintenance guard recorded."
      ]
    },
    {
      "rule": [
        "Research 搜尋片段不直接成為確認知識；資料權威與推論責任不因共用型別或介面而合併。",
        "Research snippets never become confirmed knowledge directly; shared ledgers or components never merge acquisition consent and proposal responsibilities."
      ],
      "evidence": [
        "tests/test_research_auto_c.py"
      ],
      "caveat": [
        "局部守護：暫存搜尋結果不寫入 Knowledge。",
        "Partial guard: transient search results do not enter Knowledge."
      ]
    }
  ],
  "atlas.models": [
    {
      "rule": [
        "隱私、明確 Provider 鎖定與 caller allow-list 都是限制，不能為降低成本或 fallback 而突破。",
        "Privacy, explicit provider pins and caller allow-lists are boundaries; cheaper models and fallback must never cross them."
      ],
      "evidence": [
        "tests/test_model_chain_001.py",
        "tests/test_model_router.py"
      ],
      "caveat": [
        "局部守護隱私與路由鎖定；caller allow-list 的完整覆蓋尚未核實。真模型品質另行量測。",
        "Partial privacy and pinning guards; complete caller allow-list coverage remains unverified. Measure real-model quality separately."
      ]
    },
    {
      "rule": [
        "模擬測試不能代替真模型品質；模型名稱、單次成功或預算未超支不代表產品已驗收。",
        "Passing mocks does not prove real-model quality; model names, one successful call or staying in budget do not establish product acceptance."
      ],
      "evidence": []
    },
    {
      "rule": [
        "更換模型不改變 Workspace 認知資產的所有權；現有 API Key 也不等於資料外送授權。",
        "Changing models preserves ownership of Workspace cognitive assets; an API key does not authorize data egress."
      ],
      "evidence": []
    }
  ],
  "atlas.agency": [
    {
      "rule": [
        "Grant 是允許做什麼，checkpoint 是工作進度，receipt 是實際做了什麼；三者不可互相替代。",
        "A grant permits an action, a checkpoint records progress, and a receipt records actual effects; none substitutes for another."
      ],
      "evidence": [
        "tests/knowledge/test_library_jobs.py",
        "docs/source/DECISIONS.json"
      ],
      "caveat": [
        "Archive Jobs 局部測試+ADR-085 設計；不是通用工具迴圈已驗收。",
        "Partial Archive Jobs tests + ADR-085 design, not acceptance of a general tool loop."
      ]
    },
    {
      "rule": [
        "可逆性依工具契約與實際操作定義，不能由模型自行宣稱；不可逆動作需要明確批准。",
        "Tool contracts and real operations define reversibility, never model claims; irreversible actions require explicit approval."
      ],
      "evidence": [
        "docs/source/DECISIONS.json"
      ],
      "caveat": [
        "ADR-085 設計依據；通用工具尚無守護測試。",
        "ADR-085 design evidence; no general-tool guarding test recorded."
      ]
    },
    {
      "rule": [
        "授權撤銷、到期與預算必須在副作用發生前檢查；結果不明的動作不可任意重送。",
        "Check revocation, expiry and budgets before side effects; never arbitrarily resend an action with an unknown outcome."
      ],
      "evidence": [
        "tests/knowledge/test_library_jobs.py"
      ],
      "caveat": [
        "局部守護 Archive Jobs；不能推定全工具覆蓋。",
        "Partial Archive Jobs guard, not all-tool coverage."
      ]
    }
  ],
  "atlas.governance": [
    {
      "rule": [
        "搜尋同意、文件外送、知識寫入、本人確認與外部動作是不同權限，不能由一張泛用同意互相擴張。",
        "Search consent, data egress, Knowledge writes, human confirmation and external actions are separate permissions; generic consent never widens them."
      ],
      "evidence": [
        "tests/test_research_auto_c.py",
        "tests/knowledge/test_library_jobs.py",
        "docs/source/DECISIONS.json"
      ],
      "caveat": [
        "ADR-085 已 accepted；三種 profile 的相容映射與測試仍待 grant-primitive 工作。",
        "ADR-085 is accepted; three-profile compatibility mapping and tests await grant-primitive."
      ]
    },
    {
      "rule": [
        "共用介面不取消各操作的實際閘門；驗證目的、資料範圍、作用對象、路由與預算。",
        "Shared interfaces retain each actual gate; validate purpose, data scope, target, routing and budgets."
      ],
      "evidence": [
        "tests/knowledge/test_library_jobs.py"
      ],
      "caveat": [
        "僅局部守護；跨用途 profile 待 grant-primitive。",
        "Partial guard only; cross-purpose profiles await grant-primitive."
      ]
    },
    {
      "rule": [
        "個人資料不能成為 Kernel 邏輯；模型、來源文字或 API Key 不能創造或擴大授權。",
        "Personal data never becomes Kernel logic; models, source text and API keys cannot create or widen authority."
      ],
      "evidence": [
        "tests/test_core_workspace_read_isolation_001.py"
      ],
      "caveat": [
        "局部守護：Workspace 讀取隔離。",
        "Partial guard: Workspace read isolation."
      ]
    }
  ],
  "atlas.surface": [
    {
      "rule": [
        "九個系統、四模型、個人理解四層與檔案庫七環節是不同問題的視角，須提供對照而非強制同一分類。",
        "Nine systems, four models, four understanding responsibilities and seven Archive stages are complementary views, not one forced classification."
      ],
      "evidence": []
    },
    {
      "rule": [
        "程式已存在、工程驗證與 Owner 驗收分開；PR-only、設計方向與 Legacy 不能換標為 current。",
        "Separate implementation, engineering checks and Owner acceptance; never relabel PR-only, design intent or Legacy as current."
      ],
      "evidence": [
        "ui/src/features/docs/atlasModel.test.ts"
      ],
      "caveat": [
        "測試投影規則；不替產品能力驗收。",
        "Tests projection rules, not product capabilities."
      ]
    },
    {
      "rule": [
        "討論快照不自動成為已核准 SPEC；整合 Docs 前保留原有導覽、路由、舊頁連結及雙語內容。",
        "Discussion snapshots do not become approved SPEC; retain the original Docs structure, chapters, links and bilingual content."
      ],
      "evidence": [
        "ui/src/features/docs/atlasModel.test.ts"
      ]
    }
  ]
}
