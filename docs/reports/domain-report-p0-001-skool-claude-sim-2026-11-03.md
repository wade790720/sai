# 行銷：一人公司如何系統化經營 Skool，達到 MRR 30k 美元以上？（Claude 模擬）

- 研究日期：2026-11-03　模擬：在 Claude Code session 用子任務照 Sai 的 dr-v2 prompt 跑，不是 Sai 的 Anthropic 供應商
- 模型：Phase 1 Opus（p1）＋ Sonnet（p2）各跑 A/B/C；合併、查核、寫作用 Opus；交叉查核用 Sonnet
- 限制：同一家公司的兩個模型，不符合「不同供應商」規則；WebFetch 回傳的引文可能不是逐字，沒有做逐字核對；Phase 3（Library）沒跑
- 搜尋 18 次，抓 25 頁（3 頁失敗）

## 一句話答案

一人公司要把 Skool 推到 MRR 30k，關鍵不在多拉新，而在三件事：守住前 1–2 個月的流失、不讓自己成為回覆瓶頸、用少量高價席位撐起大部分營收（未經研究證實）。最大的風險是：這些機制多半只在「會員期待互動」的社群成立。課程型或工具包型社群可能完全不吃這一套。

## 你可能沒想過的 3 件事

**1. 你是社群唯一的服務台，忙到七、八成就會撞上人數天花板。**
- 為什麼重要：利用率 ρ 超過約 0.7–0.8 後，回覆延遲會非線性暴增，流失跟著上升。加大拉新反而會把你推過臨界點。
- 從哪來：跨領域組合，把排隊理論套到創辦人的注意力上（未經研究證實）。理論本身：單一服務台的平均等待時間隨利用率按 ρ/(1−ρ) 上升（未查證・1 個獨立來源）[S3](https://web.mit.edu/course/other/urban_or_book/OldFiles/www/book/chapter4/4.8.3.html)。回覆延遲越長，流失越高（未查證・1 個獨立來源）[S4](https://stealthagents.com/research/first-response-time-benchmarks-2026)。
- 怎麼用：每週記錄你回覆社群的時數與可用時數之比。比值接近 75% 時，先改批次答疑或提高單價，再談拉新。

**2. 真正的領先指標是「不是你回的」回覆比例。**
- 為什麼重要：同儕首次回覆比率若超過約 40%，你的工時不再隨會員數線性上升（未經研究證實）。這個數字會比取消數早幾週變化。
- 從哪來：既有社群研究，延伸成跨領域的治理設計（未經研究證實）。新手第一則貼文得到回覆，會提高之後再發文的機率（有爭議・1 個獨立來源）[S6](https://ar5iv.labs.arxiv.org/html/2303.13641)。
- 怎麼用：挑 5–10 位已有成果的會員，給導師角色與規則修訂權 8 週。追蹤同儕首次回覆比率與新會員 30 天留存。

**3. 批次開門可能同時解決轉換、留存與你的時間。**
- 為什麼重要：新會員同週入場，互動密度更高，更容易跨過參與門檻。你的 onboarding 時間也集中在幾天內，而不是每天被打斷（未經研究證實）。
- 從哪來：第一性原理推導，兩個模型獨立提出，背後是門檻模型與團體發展階段。門檻模型主張個人是否行動取決於已行動者的比例（未查證・1 個獨立來源）[S15](https://sociology.stanford.edu/publications/threshold-models-collective-behavior)。梯次制比自行進度的留存更高，目前沒有獨立來源支持（未查證・0 個獨立來源）。
- 怎麼用：先分開看兩件事：截止日帶來的轉換，與梯次帶來的留存。只有轉換上升而留存不變，代表你得到的只是稀缺效應。

## 已知的打法

1. **用穩態公式看 MRR**：穩態付費人數 N* = 月新增 ÷ 月流失率。同一批會員的流失率隨年資下降，前 1–2 個月流失最高（未查證・1 個獨立來源）[S2](https://antenna.live/post/why-subscriber-tenure-matters)。
2. **用 sBG 模型外推留存**：只要少數幾期留存資料，就能外推留存與 LTV（未查證・0 個獨立來源）。
3. **用價格敏感度量表定標準層**：以「太便宜、便宜、貴、太貴」四題求出可接受價格區間（未查證・0 個獨立來源）。再加約 20–25 席、每月約 500 美元的高接觸層，試算可貢獻約三分之一以上 MRR（未經研究證實）。
4. **漲價時保留舊會員價格**：對既有訂閱者保留舊價能降低流失（未查證・0 個獨立來源）。規則化的「每 50 人漲一次」鎖價階梯，可能把漲價變成社會證明（未經研究證實）。

## 證據互相打架的地方

1. **注意力到底是不是瓶頸**：多個候選主張回覆延遲決定人數天花板。但反例指出，課程型或低價自動化社群在上千人時仍維持低流失，因為會員不期待互動。
2. **分層還是單一價格**：誘餌選項能提高目標選項的被選比例（有爭議・2 個獨立來源）[S11](https://atticusli.com/replication-crisis/decoy-effect-asymmetric-dominance/)[S12](https://ideas.repec.org/a/eee/ijrema/v31y2014i4p457-460.html)。同時，兩個模型自己的反例都指出：單一中價方案的轉換率可能更高，多層方案可能造成選擇過載。
3. **成長靠口碑還是靠你**：一方以擴散模型推論口碑主導成長。擴散模型後設分析的 p 平均約 0.03、q 平均約 0.38（未查證・1 個獨立來源）[S16](https://en.wikipedia.org/wiki/Bass_diffusion_model)。另一方的反例指出，一人 Skool 社群多半靠創辦人在 YouTube 或 X 的外部內容導流，會員推薦占比很小。

## 先做這 3 個實驗

1. **首帖回覆速度 A/B**
- 做法：連續 8 週，依入會日單雙數分組。一組 2 小時內收到你的個人化回覆，另一組 24 小時後收到制式回覆。
- 看的數字：30 天與 60 天續約率。
- 假說錯的訊號：前者第 2 個月續約率沒有高出 5 個百分點以上（未經研究證實）。

2. **入門期介入與穩態試算**
- 做法：取至少 60 位新會員隨機分兩組，一組給固定的 7 日入門任務加一次一對一歡迎。再畫 Kaplan-Meier 存活曲線。
- 看的數字：90 天存活率，以及把兩組流失率代入 N* 後的增幅，和同樣時數投在拉新的增幅比較。
- 假說錯的訊號：存活率沒有差異，或增幅小於拉新方案。期間 90 天（未經研究證實）。

3. **高價層候補預售**
- 做法：先向會員與郵件名單發 4 題價格敏感度問卷，至少 30 份。再以候補名單預售限額 20 席、價格約基礎層 8–10 倍的高價層，先不蓋功能。
- 看的數字：預付席數與基礎層轉換率。
- 假說錯的訊號：90 天內賣不到 5 席，或基礎層轉換率下降超過 15%（未經研究證實）。

## 還不知道的

1. **沒有任何外部實證階段**：Phase 3 狀態為 SKIPPED_NO_EVIDENCE，Phase 2 為 COMPLETE_WITH_LIMITATIONS。12 條主張沒有一條達到「有證據支持」，其中 5 條是 0 個獨立來源。
2. **試算基準不一致**：一個模型以月費 99 美元（約 303 人）計算，另一個以 49 美元（約 612 人）計算。兩邊的試算結果不能直接比較。
3. **流失形狀可能相反**：以直播或挑戰活動驅動的社群，會員會在活動結束時集中流失。這時「先壓前期流失」的邏輯不成立。
4. **沒有你自己的資料**：這次研究沒有使用你 Library 裡的任何材料。上面所有門檻（0.7–0.8、40%、24 小時）都需要用你的社群後台資料重新校準。

---

**以下是查核用附錄（模擬產生）。**

## 主張與證據

| # | 主張 | 狀態 | 獨立來源 | 引用 |
|---|---|---|---|---|
| C1 | shifted-beta-geometric (sBG) 模型是一個已發表的契約型流失模型，只需少數幾期留存資料就能外推留存與 LTV。 | 未查證 | 0 | — |
| C2 | 訂閱制服務的同批會員流失率隨年資下降，前 1–2 個月的流失高於之後各期。 | 未查證 | 1 | S2 |
| C3 | 排隊理論中，單一服務台的平均等待時間隨利用率按 ρ/(1−ρ) 非線性上升（Kingman 近似）。 | 未查證 | 1 | S3 |
| C4 | 線上社群或客服的回覆延遲越長，會員/客戶流失或不續約的機率越高。 | 未查證 | 1 | S4 |
| C5 | 線上社群研究顯示，新手第一則貼文得到回覆，會提高其之後再次發文的機率。 | 有爭議 | 1 | S6 |
| C6 | 《Building Successful Online Communities: Evidence-Based Social Design》是一本把線上社群研究整理成設計主張的書。 | 未查證 | 0 | — |
| C7 | 價格敏感度量表（PSM）用四個問題（太便宜、便宜、貴、太貴）求出可接受價格區間。 | 未查證 | 0 | — |
| C8 | 加入非對稱優勢的誘餌選項，會提高目標選項的被選比例。 | 有爭議 | 2 | S11 S12 |
| C9 | 梯次制（cohort-based）課程或社群的完成率或留存高於自行進度（self-paced）的形式。 | 未查證 | 0 | — |
| C10 | 集體行為的門檻模型（threshold model）主張個人是否行動取決於已行動者的比例，整體結果取決於門檻分布。 | 未查證 | 1 | S15 |
| C11 | 創新擴散模型的後設分析顯示外部影響係數 p 平均約 0.03、模仿係數 q 平均約 0.38。 | 未查證 | 1 | S16 |
| C12 | 對既有訂閱者保留舊價（grandfathered pricing）能降低流失。 | 未查證 | 0 | — |

## 來源

- **[S2]** [Why Subscriber Tenure Matters](https://antenna.live/post/why-subscriber-tenure-matters)　Antenna　出版：頁面未標示
- **[S3]** [4.8.3 G/G/1 System](https://web.mit.edu/course/other/urban_or_book/OldFiles/www/book/chapter4/4.8.3.html)　MIT (Urban Operations Research online text)　出版：頁面未標示
- **[S4]** [First Response Time Benchmarks (2026)](https://stealthagents.com/research/first-response-time-benchmarks-2026)　Stealth Agents　出版：2026-08-03
- **[S6]** [No Love Among Haters: Negative Interactions Reduce Online Hate Community Engagement](https://ar5iv.labs.arxiv.org/html/2303.13641)　arXiv　出版：2023-03
- **[S11]** [The Decoy Effect: The Pricing-Page Tactic That Doesn't Replicate | Atticus Li](https://atticusli.com/replication-crisis/decoy-effect-asymmetric-dominance/)　Atticus Li　出版：2026-05-15
- **[S12]** [Prize decoys at work: New experimental evidence for asymmetric dominance effects in choices on prizes in competitions](https://ideas.repec.org/a/eee/ijrema/v31y2014i4p457-460.html)　International Journal of Research in Marketing (Elsevier)　出版：2014
- **[S15]** [Threshold Models of Collective Behavior](https://sociology.stanford.edu/publications/threshold-models-collective-behavior)　American Journal of Sociology (listed by Stanford Sociology)　出版：1978
- **[S16]** [Bass diffusion model](https://en.wikipedia.org/wiki/Bass_diffusion_model)　Wikipedia　出版：2026-09-07
