# V1-5-FIX-002 執行者報告

分支：`fix/v1-5-fix-002`（自 `docs/e2e-full-2026-10-27` 開出）。不推送。沒有 commit 到 `main`。

## 做了什麼

兩個缺口都在這一張票裡。

1. `sai/runtime/discovery.py` 的 `_keys_by_source` 除了 workspace bundle 的 `concepts`，也讀本 Workspace 的 CONCEPT 候選。狀態是 REJECTED 的不讀，`metadata.merged_into` 有值的不讀。鍵是 `concept_key(title)`，再加上每個 `payload.aliases` 的 `concept_key`。候選的 `source_refs` 用 bundle 裡每個 source 的 `metadata.independence_key`、`source_envelope.external_ref` 和 source id 對回 source id；同一個獨立鍵可以對到多個 source id。bundle 的概念照舊讀，兩邊的鍵合在一起。未確認的候選也算。
2. `sai/cognition/growth_engine.py` 的 `_provenance`：B2 關閉時，通過 `quote_in_segment` 的引文寫進 `support`，格式是 `<segment_id>: <引文前 300 字>`。沒有 segment id 時，用來源的 ref。B2 打開時仍走 `check_support`，格式仍是 `M1 <ref>: <引文>`。沒有引文的項目不補引文。

`tests/runtime/test_v15_http_e2e.py` 兩個 `xfail` 已拿掉，兩個測試都通過。單元測試在 `tests/runtime/test_discovery.py` 與 `tests/knowledge/test_extraction_resolution.py`。

`support` 有值以後，讀取時的 `grounding_status` 會把這筆標成 `QUOTE_CHECKED`。這是既有的讀取規則，沒有另寫一條。

`CURRENT_STATE` 只在 `triggered-discovery` 和 `knowledge-semantic-extraction` 的 note 各補一句。狀態沒改。

## 沒做什麼

- 沒有改 `hints()` 的評分，也沒有改「未分類」。
- 沒有把提示寫成關係候選。
- 沒有為沒有引文的項目補引文，也沒有把 B2 預設打開。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有在測試裡呼叫真模型。沒有寫真實 `data/`。沒有停、也沒有重開 8787。
- 沒有做票 8.3，也沒有做票 9。
- 沒有把工作區裡原有的 4 個 CSS、`.claude/launch.json`、`docs.bundle.json`、LOG 的 `layout-hit-targets` 放進這張票。
- 沒有 push。

## 要人決定什麼

未確認的候選也算進跨域提示。這是架構師的選擇：提示只是「也許有關」，不寫東西、不呼叫模型。若要改成只算 CONFIRMED，說一聲即可。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q`：3225 passed，1 skipped，1123.54s。先前的 2 個 xfailed 已變成通過。
- `npx vitest run --dir src`（ui，與 `package.json` 的 `test` 相同）：35 files，197 passed。沒有加 `--dir src` 時，vitest 也會去載 Playwright 的 `e2e/*.spec.ts`，那 11 個檔載入失敗；單元測試本身是上面這 197 個。
- `npx vite build`（ui）：成功，11.88s。既有的 500 kB chunk 警告還在。
