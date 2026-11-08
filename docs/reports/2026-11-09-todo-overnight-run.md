# Notion Todo 夜間執行報告（2026-11-08 到 11-09）

Owner 的目標：睡醒時，Notion Todo 的工單依指定順序完成，每張一個 PR，CI 全綠、通過獨立對抗審查後自動合併。需要 Owner 決定或無法執行的先跳過。

## 結論

- 12 張可執行工單：9 張已合併，CI 全綠。
- 另外 3 張（SAI-335、SAI-333、SAI-326）已做完並通過獨立審查，**沒有合併**。原因是 GitHub Actions 的託管額度用完，CI 無法跑完。
- 10 張照 Owner 指示跳過或延後，原因在下表。
- 「CI 綠燈才合併」的條件沒有放寬。

## 等 Owner 處理：CI 額度

- `ui`（ubuntu-latest）和 `candidate-trace`（windows-latest）用 GitHub 託管的 runner。兩者從 2026-11-08 19:54Z 起拒絕啟動，訊息是付款失敗或花費上限。
- `python` job 跑在 Owner 自己的 WSL runner，沒有受影響。
- 今晚每次推送都會跑一輪，也消耗了這份額度；`candidate-trace` 的 Windows 分鐘數倍率較高。
- 處理方式二選一：到 GitHub Billing 調整額度，或把這兩個 job 移到自架 runner。後者會改變 CI 閘門，所以沒有代做。
- CI 恢復後告訴 Claude「繼續合併」。堆疊順序是 #130 → #131 → #132。
- #131 和 #132 的 base 不是 main，所以目前完全沒有 CI 結果，只有本機與審查者的測試。合併前要把 base 改成 main、rebase 到最新的 main，再跑完新的 CI。

## 工單狀態

| 工單 | PR | main commit | Notion | 說明 |
|---|---|---|---|---|
| SAI-325 主張文字加進搜尋阻擋 | #123 | cbb0f618 | Done | |
| SAI-323 第一次使用可返回 | #121 | 0f3862e5 | Done | 審查修正 2 項 |
| SAI-327 兩頁版型 | #125 | 559339dd | Done | |
| SAI-322 切換語系不重建 | #124 | 3513fb5c | Done | CI 重跑過一次（不穩定測試） |
| SAI-340 匯入 23 份文件 | #122 | 441945c4 | Done | 審查修正 2 項；真實匯入由 Owner 執行 |
| SAI-324 個人脈絡選項題 | #126 | 32524491 | Done | 用草案清單 |
| SAI-339 五種資料量 | #127 | e5d24532 | Done | 用草案資料量表；SAI-300 併入結案 |
| SAI-328 週回顧滿一週才出現 | #128 | c63b45cc | Review（PARTIAL） | 已合併，審查修正兩輪；工單要的動畫錄影沒有產出，所以不算 Done |
| SAI-332 側欄時間線 | #129 | 52f16ce1 | Done | 審查修正 2 項 |
| SAI-335 待歸架真數字 | #130 | 未合併 | Review | 審查通過，等 CI |
| SAI-333 相處時間 | #131（疊在 #130） | 未合併 | Review | 審查通過，等 CI |
| SAI-326 主畫面語系 | #132（疊在 #131） | 未合併 | Review | 審查通過，等 CI |
| SAI-342、341 | | | Todo | Owner 要決定規則與 ADR 文字 |
| SAI-338、336、334 | | | Todo | Owner 要定義按鈕、高度、設計 |
| SAI-330、331、337 | | | Todo | 等 SAI-341（337 等 330） |
| SAI-301 | | | Todo | Owner 自己做 |
| SAI-315 | | | Todo | 現在過不了，見下方 |

SAI-330 與 SAI-331 的 Depends On 已加上 SAI-341。ADR 編號相撞還沒改，這些工單沒有開工。

## 等 Owner 決定

1. CI 額度，見上方。
2. SAI-340：備份 `data/` 後自己跑真實匯入。可以先加 `--check`。兩份 `~/.claude` 檔案的掃描結果要到這時才知道。
3. SAI-328：要不要同意下載 ffmpeg 補動畫錄影，或接受 `docs/reports/2026-11-09-sai-328/` 的逐格畫面。
4. SAI-332：時間線要不要在使用中自動更新，要不要連到週回顧。
5. SAI-333：`POST /v1/world/reset` 保留對話與來源，相處時間不會歸零。這個 API 沒有 UI 呼叫它，要不要算 RESET-ZERO？
6. SAI-315：沒有 `data-mock` 的條件還需要 engine.js 虛線框（自動化的實際動作、區域的成長與未解決的事、回答小圖與思考軌跡）的工單，它也依賴 Blocked 的 SAI-314。

## 建議另開的工單

- 星圖標籤從 25 個區域開始重疊，60 個區域幾乎不能讀。
- `GET /v1/world/history` 在 10 年量要 90 秒、27.6 MB，首次載入約 310 秒。
- `test_isolated_opt_in_starts_only_the_scratch_runtime` 不穩定：teardown 後連接埠還沒釋放就斷言。
- SAI-324：在「其他」寫完整句子會重複前綴（「我是我是插畫家」）；英文句子缺冠詞。
- Atlas 第 843 行和 ROADMAP 第 52 行附近還寫舊的情境名稱。

## Done 條件對照

- 舊 API 殘留：今晚沒有任何工單是 API 或 Parser 遷移，這項改用 AGENTS.md 規則 10 檢查。main 上 `sn-set-orb` 只剩檢查它不存在的測試，`profileExample`、`demoBlocks`、`orb10`、`sai-ui-heavy` 為 0。
- Parser 測試與 CI：repo 沒有新舊 Parser 的工單。9 個已合併的 PR 都有 3 項 CI 全綠。3 個未合併的 PR 只有本機與審查者的測試結果。
- 既有產物不變：這些工單本來就要改畫面，字面上的 byte-identical 做不到，所以這項放寬解讀成「工單沒有提到的行為維持不變」，由審查者逐張檢查。SAI-326 額外比對 zh-TW 修改前後的畫面文字，14 個畫面（空）與 20 個畫面（1 個月）沒有差異。工單本身要改的畫面不算。

## 怎麼驗證

- 每張工單都有一位沒寫程式的審查者。12 張裡有 7 張第一次被擋下。實際抓到的問題包括：編輯後舊標題進入模型脈絡、機密規則漏掉短密碼、區域連結點了會丟錯、切換語系可能白屏。
- 審查輪數：SAI-328 三次；SAI-323、340、332、335、333、326 各兩次；其餘一次。
- 合併閘門是腳本：head SHA 相符、分支建在最新 main 上、每一項 check 成功才 squash。
- 兩個協調工具會影響合併內容，都放在當次 scratchpad，沒有進 repo：`land.sh` 在 rebase 後重跑 Atlas 同步；`resolve_state.py` 在 `docs/source/state` 衝突時保留 main 的句子，再接上分支新增的句子，其他情況一律拒絕。
- 部分執行者沒有跑 `deslop` 與 `no-comments` skill，改用人工檢查，各 PR 的審查者沒有因此擋下。
- PR #124 的 flaky 判斷是推論：同一個 head 不改程式重跑後通過，連接埠競爭的原因沒有另外證明。
- 本機 `pytest -m quick` 的已知失敗只有 `test_attachment_composer_003d`（本機環境問題，CI 通過）。

## 附帶影響

- 審查者與執行者跑 vitest 時，有幾次穿過 junction 寫進 Owner 的 `ui/node_modules/.vitest-cache`。條目的 key 綁在各自的 wrapper 設定，一般執行讀不到，所以沒有刪。之後的 brief 已關閉這個快取。
- Notion SQL 查詢額度在開始時已用完，改用 view 模式；沒有開試用。

## 決策紀錄

見同資料夾 `2026-11-08-todo-overnight-decisions.tsv`。
