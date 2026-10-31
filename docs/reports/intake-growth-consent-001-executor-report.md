# INTAKE-GROWTH-CONSENT-001 執行報告

分支：`fix/intake-growth-consent-001`（worktree）。未推送。未碰 `main`、未碰 `:8787`、未寫真實 Owner `data/`。

## 做了

- 上傳後只清點；匯入卡「分流建議」下、「確認分流」旁沿用 `ActivateConsent`（`actions="none"`）。
- 勾同意 → 建 grant → `release` 帶 `grant_id` → 知識上架並成長；沒勾 → 照樣 `release` 上架，成長記 `grant_missing`，卡上寫「這批沒有成長…」。
- 個人類仍只走確認卡，不成長。圖書館來源頁「成長」沿用 LIB-ACTIVATE-GROWTH-GRANT-001。
- mock 測試、`m8` Playwright（隔離 sandbox）、quick / 相關 xdist、vitest、vite build、`validate_docs`。

## 沒做

- 未改 SPEC / ROADMAP / handbook `00`/`01`/`05-tester` / `validate_docs.py` / `dev-docs`。
- 未跑真模型、未付費呼叫。

## 需要決定

- 無（同意元件與 grant 路徑沿用既有）。

## 驗證

| 命令 | 結果 |
|---|---|
| `pytest tests/test_intake_growth_consent_001.py -q` | 2 passed |
| `pytest -q -m quick` | 473 passed, 9 skipped |
| `pytest -q -n 4 --dist loadgroup` | 4227 passed, 1 skipped, 3 failed（與本票無關：isolation_002、understand 計時；重跑後僅 round8 計時） |
| `npx vitest run --dir src`（ui） | 258 passed |
| `npx vite build`（ui） | PASS |
| Playwright m8（`--sandbox` :8796 / UI :5174） | 1 passed |
| `python scripts/validate_docs.py` | PASS |

## 測試指引

對應 `docs/handbook/05-tester/intake.md`（執行者不改該頁；架構師合併時改）：

1. 開隔離環境（`--mock` / `--sandbox`），開 `/`，點「資料夾」，選測試資料夾。
2. 清點完看「分流建議」；其下應出現成長同意卡（標題「要從這些來源長出知識嗎？」）。
3. 勾「我同意把上面寫的內容送給模型」，再點「確認分流」。
4. 預期：知識類上架；個人類仍停在確認卡。
5. 再測一次：不勾同意就點「確認分流」。預期：照樣上架；卡上出現「成長：未同意，跳過」與「這批沒有成長；之後可在圖書館來源頁按「成長」」。
6. 到「知識 › 圖書館」打開一份沒成長的來源頁，應有「成長」按鈕（之後補同意）。
7. 不要：對正式資料、對 `:8787`、付費真模型。
