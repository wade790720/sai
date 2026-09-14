# 詞彙表（Glossary）

技術識別子保持英文；括號內為首次說明用中文。

| 詞 | 白話 |
|----|------|
| **Sai Core** | 處理一次請求的中樞：組情境、呼叫模型、發出事件 |
| **Personal Context（個人情境）** | 關於「這個使用者 / Workspace」什麼重要；分 DECLARED / INFERRED |
| **DECLARED** | 你明確說過的 |
| **INFERRED** | Sai 推測的；預設不應冒充成你親口說的 |
| **Workspace Knowledge** | 你交給 Sai、並**明確啟用**的知識內容 |
| **STAGING** | 知識先暫存檢查的區域；不是自動可信的正式知識 |
| **Runtime History（執行歷史）** | 這次 run 實際發生過的事件紀錄 |
| **history_integrity** | 歷史是否完整可信（COMPLETE / INCOMPLETE / UNKNOWN） |
| **Outcome（結果）** | 這次協助後來怎樣（成功、拒絕、修正…） |
| **MemoryRecord** | Sai **選擇保留**的經驗（CASE / PATTERN / PROCEDURE） |
| **CASE** | 單次可追溯經驗 |
| **PATTERN** | 重複證據形成的模式（常先是 CANDIDATE） |
| **PROCEDURE** | 可重複方法／流程候選（需策展或足夠證據） |
| **Self Review** | 用可觀察證據做自我檢視紀錄 |
| **Adjustment Proposal** | 未來調整**提案**，不是執行 |
| **ModelRouter** | 依能力選擇 Provider，可降級 / fallback |
| **Provider** | 實際模型後端適配器（OpenAI、Anthropic、Qwen…） |
| **SaiIdentity** | Sai 自己是誰（系統身份），不是你的個人檔案 |
| **ConversationSession** | 當前對話的短期上下文（有界、記憶體）；不是長期記憶 |
| **Kernel** | 可重用的認知契約／架構（不含個人資料） |
| **Workspace** | 一個人的認知環境邊界（不是雲端帳號的意思） |
| **Knowledge Pack** | 可安裝的策展知識包（runtime 多為 FUTURE） |
| **Provenance（來源追蹤）** | 這條資訊從哪來、何時進系統 |
| **LEGACY** | 舊模組／舊路徑；勿當成現行 SaiCore 主幹 |

權威定義請交叉：`docs/source/SPEC.yaml`、`DECISIONS.json`。
