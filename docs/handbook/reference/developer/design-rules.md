# 設計規範：共用元件和代號

這一頁是介面的設計規範。Sai 的每個畫面都只用共用元件，並照這一頁做。
專案根目錄的 `DESIGN.md` 只指向這一頁。規範只有這一份。

## 東西在哪裡

| 東西 | 位置 |
| --- | --- |
| 共用元件（React） | `ui/src/components/` |
| 元件的外觀 | `ui/src/design/components.css` |
| 設計代號 | `ui/src/design/tokens.css` |
| 類別庫的設定 | `ui/src/index.css` 的 `@plugin "daisyui"` 區塊 |
| 元件展示頁 | `/?view=components`，只在開發模式出現 |
| 代號的檢查 | `ui/src/design/tokens.lint.test.ts` |
| 原生控制項的檢查 | `ui/src/design/nativeControls.lint.test.ts` 和 `native-controls.allowlist.json` |
| 類別的檢查 | `ui/src/design/sharedClasses.test.ts`、`ui/src/components/components.test.tsx` |

## 做法

- 外觀來自類別庫 daisyUI 5.8.1（版本鎖定），再接上 Sai 的代號。
- 不用 daisyUI 的任何 JavaScript。開關、下拉、選單、對話框的行為都在 React 這一側。
- daisyUI 的主題關掉（`themes: false`）。它的主題變數在 `components.css` 第一部分接到 Sai 的代號。
- 外掛一定要寫 `include:`，只列用到的零件。不寫的話，daisyUI 會加一整套全域樣式。
- `components.css` 的規則不在 cascade layer 裡，所以贏過 daisyUI 的規則。

## 類別前綴

- `d-`：daisyUI 的類別，例如 `d-btn`、`d-toggle`、`d-menu`。
- `sai-`：Sai 自己加的類別，例如 `sai-row`、`sai-badge-dashed`、`sai-link-quiet`。
- 畫面自己的類別只管版面（位置、寬度、排列）。畫面不定義控制項的外觀。

## 元件清單

每個控制項都有預設、滑過、鍵盤焦點、按下、停用這些狀態，深淺兩個主題都有。狀態從 ARIA 屬性讀取（`aria-checked`、`aria-pressed`、`aria-disabled`、`aria-invalid`、`aria-selected`、`aria-current`）。

| 元件 | 變化型和選項 | 用在哪裡 | 不要用在 |
| --- | --- | --- | --- |
| `Button` | `primary`、`secondary`（預設）、`text`、`danger`；`busy` | 一個動作 | 換頁或開網址（用 `Link`）；整列可點（用 `RowButton`） |
| `IconButton` | `ghost`（預設）、`primary`；一定要有 `label` | 只有圖示的動作，例如關閉、送出 | 有文字可以寫的地方 |
| `Link` | `body`（預設）、`quiet`、`plain`；有 `href` 是 `<a>`，沒有是看起來一樣的按鈕 | 內文裡的連結、去別的地方 | 表單的主要動作 |
| `RowButton` | `aria-current="true"` 是「目前這一列」 | 一整列是一個控制項：來源列、對話清單 | 列裡還有其他按鈕時 |
| `Switch` | 只有一種 | 立即生效的開或關 | 要按「儲存」才生效的選項（用 `Checkbox`） |
| `Checkbox` | 只有一種 | 一組可以多選的選項、同意的勾選 | 立即生效的開關 |
| `Radio` | 只有一種 | 幾個互斥的選項，全部看得到 | 選項多於五個（用 `Select`） |
| `Select` | 分組標題、選項前後的標記、超過 8 列時的搜尋框、提示字、說明 | 從一張清單選一個值 | 執行動作（用 `Menu`） |
| `Menu` | 列可以是 `danger`、`disabled`、有圖示、有勾選；`icon` 是方形的「⋯」觸發鈕 | 一組動作；一列放不下的動作 | 選一個值（用 `Select`） |
| `Input` | `text`（預設）、`password`、`search`、`number`；`icon`；`invalid` | 單行輸入 | 多行文字 |
| `Textarea` | `bare`（外框由外面的盒子畫） | 多行輸入 | 單行輸入 |
| `Badge` | `neutral`（預設）、`accent`、`success`、`warning`、`error`；`dashed`；`dot` | 狀態和標籤 | 可以點的東西：它永遠不是控制項 |
| `Tabs` | 分頁可以停用 | 同一個畫面裡切換幾個區塊 | 換到別的畫面 |
| `Card` | `plain`（預設）、`inset` | 一組內容的外框 | 只為了加底色 |
| `Dialog` | `center`（預設）、`drawer` | 需要先處理才能繼續的事：確認、編輯設定 | 只是告知（用 `Toast`） |
| `Tooltip` | `top`（預設）、`bottom` | 圖示按鈕和截斷文字的補充說明 | 重要的資訊：觸控螢幕看不到 |
| `Toast` | `info`（預設）、`error` | 動作的結果 | 需要回答的問題（用 `Dialog`） |
| `EmptyState` | 標題一定要有；可以加內文和一個動作 | 一個區塊沒有資料時 | 載入中（用 `Spinner` 或 `Skeleton`） |
| `Spinner` | `sm`、`md`（預設）；一定要有 `label` | 時間不確定的等待 | 版面已經知道的內容（用 `Skeleton`） |
| `Skeleton` | 寬和高 | 版面已經知道、資料還沒到 | 時間不確定的等待 |

`Select` 的行為由 `Listbox.tsx` 提供。`Dialog` 的焦點鎖定、Esc 關閉和焦點歸還是手寫的，沒有加其他套件。

## Owner 決定的外觀

- 按鈕和單行輸入都是 32px 高。
- 全介面只有一種開關：36×20，強調色。點擊範圍是 44×28。
- 淺色主題的開關圓鈕是白色。
- 停用的按鈕和開關保留自己的顏色，變成半透明。不是 daisyUI 的灰色。
- 下拉和選單的列是方角。
- 文字連結只在滑過和鍵盤焦點時出現底線。
- 刪除這類危險的確認：用擋住頁面的 `Dialog`，確認鈕用 `danger` 變化型。
- 所有控制項用同一個鍵盤焦點框，顏色跟著主題。

## 代號

- 顏色、字級、間距、圓角都用 `tokens.css` 的代號。畫面的樣式檔不寫死數值。
- 顏色：`--sai-*`。要加透明度時寫 `rgb(var(--sai-x-rgb) / 0.4)`。每個顏色都有 `-rgb` 的版本。
- 字級：`--sai-fs-*`。字重：`--sai-fw-*`。
- 間距：`--sai-space-*`。圓角：`--sai-radius-*`。
- 工作區的外殼用 `--v-*`。淺色主題在 `.v84-workspace[data-theme=light]` 改這些值。
- `tokens.lint.test.ts` 在 CI 檢查：寫死的顏色只能減少；字級一律用代號；間距和圓角不寫 px；焦點框不用虛線。
- 需要新的值時，先在 `tokens.css` 加代號，再使用。

## 資訊層級

- 字的層級用語意代號：`--sai-fs-display`（30）、`--sai-fs-primary`（17）、`--sai-fs-body`（14）、`--sai-fs-label` 和 `--sai-fs-meta`（11.5）。每個都有對應的字重代號。
- 一個區塊最多一個 `primary` 按鈕。其他動作用 `secondary` 或 `text`。
- `danger` 只放在確認危險動作的地方。
- 確定的狀態用 `Badge` 的色調。還沒定下來的狀態用 `dashed`。
- 一列放不下的動作收進 `Menu`，不要讓列折行。

## 深色和淺色主題

- 主題由 `.v84-workspace` 的 `data-theme` 決定。元件不自己判斷主題。
- daisyUI 的主題變數接在 `.v84-workspace` 上，所以兩個主題共用一個區塊，數值跟著代號變。
- 浮層（下拉、選單、提示）畫在 `.v84-workspace` 裡，所以跟著主題。
- 新的樣式只用代號。這樣兩個主題自動都對。
- 每個元件和變化型都要在展示頁的兩個主題看過。

## 星圖引擎的字串

- 星圖引擎（`ui/src/features/v84/replica/`）用字串組 HTML，不能放 React 元件。
- 引擎的字串用同一組類別，寫在原生標籤上，例如 `<button class="d-btn d-btn-primary">`。外觀和 React 元件相同，因為狀態都從 ARIA 屬性讀。
- `components.test.tsx` 的「the engine class contract」比對每個元件和引擎式字串的類別清單。
- Tailwind 不讀引擎的資料夾。所以每個共用的 `d-*` 類別都列在 `index.css` 的 `@source inline(...)`。`sharedClasses.test.ts` 檢查引擎寫的每個 `d-*` 類別都有樣式。
- `replica.css` 的按鈕重設和焦點框排除共用控制項：類別 `.d-btn`、`.d-toggle`、`.d-tab`、`.d-link`、`.sai-row`，和共用選單的列 `[role=menuitem]`、`[role=menuitemcheckbox]`。新的共用按鈕類別要加進這兩處排除清單。

## 自動檢查：原生控制項

- `nativeControls.lint.test.ts` 跟著 `npm test` 在 CI 執行。
- `ui/src/components` 以外的原始檔，不可以寫原生的 `<button>`、`<input>`、`<select>`、`<textarea>`。
- JSX 檔（`.tsx`、`.jsx`）：每一個原生標籤都算。要用元件。
- 字串檔（`.ts`、`.js`，例如引擎）：帶共用類別（`d-*` 或 `sai-row`）的標籤不算，沒有的才算。
- `document.createElement('button')` 這類用程式建立的原生控制項也算。
- 註解不算。只有在一行開頭或 `{/*` 開始的註解才當註解，所以字串裡的 `/*` 不會藏住後面的程式。測試檔不檢查。
- `ui/src/features` 底下的每個 CSS 檔，也不可以自己定義控制項的樣式。一條規則符合下面任一項，就算一條：
  - 選擇器寫到原生的 `button`、`input`、`select`、`textarea`。屬性是什麼都算，包括版面。
  - 選擇器寫到名稱以 `-switch` 或 `-toggle` 結尾的類別（共用的 `d-*` 除外）。
    - 限制：自己做的開關只靠類別名稱認出來。類別叫別的名字（例如 `.foo-sw`），或用 `role="switch"`、JSX 的行內 `style` 做開關，檢查都數不到，要靠審查擋。
  - 規則設定 `appearance`。
  - 選擇器寫到共用類別（`d-*` 或 `sai-row`），而且設定了版面以外的屬性。
- 版面屬性只有這些：`display`、`position`、`top`、`right`、`bottom`、`left`、`inset`、`z-index`、`width`、`height`（含 `min-`、`max-`）、`margin`、`flex`、`grid`、`align-self`、`justify-self`、`place-self`、`order`、`vertical-align`。例如 `.libsearch .d-input { width: 100% }` 不算，`.x .d-btn { color: red }` 算。
- 控制項的外觀只寫在 `components.css`。畫面要不同的外觀時，在共用元件加變化型。
- 例外列在 `native-controls.allowlist.json`。`entries` 管原始檔的標籤，`css` 管 CSS 檔的規則。每一筆有檔案、數量、原因。數量要和檔案裡的實際數量相同：多一個會失敗，少一個也會失敗。所以換掉控制項之後，要把數量降低；降到 0 就刪掉那一筆。數量不可以調高。
- `notCounted` 列出檢查數不到的例外（`<details>`、`<progress>`、`role="button"` 的 `div` 等）。檔案裡沒有那個標記時，檢查失敗，那一筆要刪掉。
- 新的例外要有理由。理由寫在那一筆的 `reason`，並在 PR 說明。

## 新增元件或變化型

1. 先確定現有的元件和變化型都不適用。
2. 一次只加一個元件或一個變化型。
3. 元件放在 `ui/src/components/`，外觀放在 `components.css`，只用代號。
4. 加進展示頁（`ui/src/components/showcase/`），深淺兩個主題都看過。
5. 在 `components.test.tsx` 加測試：鍵盤操作、ARIA、停用，以及和引擎式字串比對的類別清單。
6. 用到新的 `d-*` 類別時，加進 `index.css` 的 `@source inline(...)`；用到新的 daisyUI 零件時，加進 `include:`。
7. 畫面不另寫一次性的控制項。缺的時候擴充共用元件。

## React Bits

React Bits 只當互動設計的參考。不從它拿元件，也不加它的套件。
