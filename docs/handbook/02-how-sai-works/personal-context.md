# Personal Context（個人情境）

## 它是什麼？

關於「這個 Workspace 裡的使用者」什麼重要的結構化紀錄：偏好、價值、目標、專案、約束、語言等。

## 為什麼需要？

沒有它，模型只看到通用世界，看不到**你的世界**。

## 關鍵：DECLARED ≠ INFERRED

| | DECLARED | INFERRED |
|--|----------|----------|
| 意思 | 你明確說過 | Sai 推測可能為真 |
| 預設進提示？ | 可依相關性選入 | **預設排除**（需 opt-in） |
| 風險 | 低（你承認的） | 高（可能誤當你的原話） |

```mermaid
flowchart TD
  Say[你說：我不喜歡一次大改 UI] --> Dec[DECLARED item]
  Guess[Sai 猜測你可能不喜歡動畫] --> Inf[INFERRED item]
  Dec --> Prompt[預設可參與組裝]
  Inf --> Gate{include_inferred?}
  Gate -->|否| Skip[不進提示]
  Gate -->|是| Prompt
```

**問題這張圖回答：** 為什麼「Sai 以為」不能直接變成「你說過」？

## 簡單例子

「我不喜歡一次把 UI 全部改掉。」→ DECLARED / PREFERENCE 或 CONSTRAINT。

## 技術細節

- Schema：`sai.runtime.personal_context.PersonalContextItem`
- 組裝：`ContextAssembler`（硬字元預算、Workspace 隔離）
- HTTP：Personal Context 相關 `/v1/...` 端點（見 runtime server）
- 狀態：CURRENT_STATE `personal-context` → **VERIFIED**（含 FOUNDATION-CORR 修正）
