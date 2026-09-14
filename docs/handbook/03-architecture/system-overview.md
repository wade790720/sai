# 系統架構總覽

## Kernel vs Workspace（設計邊界）

```mermaid
flowchart TB
  subgraph kernel [Sai Kernel — 可重用契約]
    Spec[SPEC / Schemas]
    RuntimeCode[Runtime 程式契約]
    Adapters[Provider Adapters]
  end
  subgraph ws [Sai Workspace — 個人環境]
    PC[Personal Context]
    KN[Knowledge]
    Mem[Memory / Outcomes]
    Hist[Runtime History]
  end
  kernel --> ws
```

個人資料不得回流成 Kernel 邏輯。

目前 repo ≈ Kernel 程式 + **一個隱式本機 Workspace**。沒有雲端多租戶帳號系統。

**問題上圖回答：** 什麼可以重用給「下一個使用者」，什麼必須留在 Workspace？

## 與 UI 的關係

| 入口 | 角色 |
|------|------|
| `/` AppShell | 主互動（含 live runtime 指令） |
| `/docs` | Living Docs（狀態 / SPEC / 手冊） |
| `/map` | 架構語意縮放 |
| `/knowledge` | Knowledge Lens（3D 呈現） |
| `/settings` | Provider 金鑰（本機） |

UI 是「心智之窗」，**不是**權威狀態來源（ADR-005 / ADR-007）。
