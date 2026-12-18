# 各資料量的基準數字（SAI-339）

環境：Windows 工作站，本機 isolated runtime（埠 8841）、vite dev server、Edge（Playwright）。
資料由 `scripts/ui_fixtures.py` 產生，時間分散在各情境的期間內。
API 的數字是同一個連線依序送出，沒有其他負載。畫面首次載入是從重新整理到主畫面出現。
時間是單次量測，只用來看量級與趨勢，不是精確值。

| 情境 | 首次載入（秒） | 第二次載入（秒） |
| --- | --- | --- |
| empty | 0.9 | 0.9 |
| 1m | 3.4 | 2.9 |
| 3m | 8.4 | 7.9 |
| 3y | 67.7 | 68.7 |
| 10y | 310.4 | - |

| API（第一次 / 第二次，毫秒） | empty | 1m | 3m | 3y | 10y |
| --- | --- | --- | --- | --- | --- |
| `/v1/status` | 496 / 4 | 420 / 3 | 446 / 3 | 442 / 6 | 453 / 14 |
| `/v1/universe` | 1 / 2 | 42 / 41 | 124 / 119 | 388 / 383 | 585 / 672 |
| `/v1/world/graph` | 2 / 2 | 138 / 136 | 410 / 405 | 4178 / 4449 | 12411 / 12437 |
| `/v1/world/links` | 2 / 1 | 57 / 55 | 171 / 165 | 1745 / 1745 | 4710 / 4734 |
| `/v1/world/unknowns` | 1 / 1 | 56 / 55 | 182 / 286 | 1766 / 1750 | 4691 / 4697 |
| `/v1/world/districts` | 20 / 2 | 130 / 111 | 625 / 591 | 3657 / 3695 | 10172 / 10425 |
| `/v1/world/history` | 1 / 2 | 29 / 29 | 328 / 329 | 11540 / 11781 | 90593 / 89765 |
| `/v1/library` | 1 / 1 | 44 / 4 | 300 / 13 | 6151 / 56 | 20622 / 152 |
| `/v1/library/sources` | 2 / 1 | 23 / 22 | 129 / 124 | 1468 / 1461 | 4787 / 4754 |
| `/v1/conversations?limit=500` | 0 / 1 | 42 / 42 | 270 / 272 | 874 / 888 | 872 / 864 |
| `/v1/claims?scope=library&status=all` | 1 / 1 | 24 / 25 | 133 / 116 | 868 / 871 | 2650 / 2674 |
| `/v1/letter/today?tz_offset_minutes=480` | 1 / 2 | 2 / 2 | 4 / 5 | 6 / 6 | 6 / 7 |
| `/v1/reviews/weekly?tz_offset_minutes=480` | 3 / 1 | 4 / 2 | 9 / 6 | 35 / 55 | 92 / 139 |
| `/v1/changes?since=2026-01-01` | 1 / 1 | 57 / 57 | 317 / 319 | 726 / 691 | 655 / 648 |
| `/v1/activity/year?days=7&tz_offset_minutes=480` | 1 / 1 | 1 / 1 | 2 / 2 | 3 / 2 | 2 / 2 |

超過 1000 ms 的第一次請求：

- 3y `/v1/world/graph`：4178 ms，回應 0.9 MB
- 3y `/v1/world/links`：1745 ms，回應 0.0 MB
- 3y `/v1/world/unknowns`：1766 ms，回應 0.0 MB
- 3y `/v1/world/districts`：3657 ms，回應 0.0 MB
- 3y `/v1/world/history`：11540 ms，回應 3.5 MB
- 3y `/v1/library`：6151 ms，回應 0.0 MB
- 3y `/v1/library/sources`：1468 ms，回應 0.6 MB
- 10y `/v1/world/graph`：12411 ms，回應 2.6 MB
- 10y `/v1/world/links`：4710 ms，回應 0.0 MB
- 10y `/v1/world/unknowns`：4691 ms，回應 0.0 MB
- 10y `/v1/world/districts`：10172 ms，回應 0.0 MB
- 10y `/v1/world/history`：90593 ms，回應 27.6 MB
- 10y `/v1/library`：20622 ms，回應 0.0 MB
- 10y `/v1/library/sources`：4787 ms，回應 2.0 MB
- 10y `/v1/claims?scope=library&status=all`：2650 ms，回應 1.0 MB


## 畫面首次載入超過門檻（門檻 5 秒）

- 3 個月：8.4 秒。
- 3 年：67.7 秒。
- 10 年：310.4 秒。

## 這張票沒有修、要另外開票的問題

- 星圖：區域到 25 個開始，名稱互相蓋住，60 個區域時幾乎讀不到（截圖 `3y-map.png`、`10y-map.png`）。
- `GET /v1/world/history`：10 年回應 27.6 MB、約 90 秒，3 年約 11.5 秒，主畫面第一次載入要等它。
- `GET /v1/world/graph`、`/v1/world/districts`：10 年約 10 到 12 秒，而且每次都重算，第二次也一樣慢。
- `GET /v1/library`：第一次 3 年約 6 秒、10 年約 21 秒，第二次約 0.1 秒。這就是 SAI-316 報告裡「第一次很慢」的現象。
