# Google Drive 連線設定（LIVING-002B / ADR-072）

這份說明讓 Sai 的 Google Drive connector 能真的連上你的 Drive。
只要做一次，大約 10 分鐘。做完之後，連線就是「按連線 → 登入 Google → 允許」。

你會拿到四個值，最後填進 `.env.local`：

| `.env.local` 名稱 | 從哪裡來 |
|---|---|
| `GOOGLE_DRIVE_CLIENT_ID` | 第 5 步，桌面 OAuth client |
| `GOOGLE_DRIVE_CLIENT_SECRET` | 第 5 步，同一個 client |
| `GOOGLE_DRIVE_API_KEY` | 第 6 步，給 Google Picker 用的 API key |
| `GOOGLE_DRIVE_APP_ID` | 第 7 步，project number（純數字） |

> 這些值不要貼到聊天、LOG、Notion 或 git。只放在 `.env.local`。

---

## 1. 建立 project

1. 打開 <https://console.cloud.google.com/>，用你要連 Drive 的 Google 帳號登入。
2. 按左上角的 project 選單，選「New project」。
3. 名稱填 `Sai`，按「Create」。
4. 確認左上角已切換到 `Sai` 這個 project。

## 2. 開啟兩個 API

1. 左側選單：「APIs & Services」→「Library」。
2. 搜尋 **Google Drive API**，按「Enable」。
3. 回到 Library，搜尋 **Google Picker API**，按「Enable」。

## 3. 設定 OAuth consent screen

1. 左側選單：「Google Auth Platform」（舊介面叫「OAuth consent screen」），按「Get started」。
2. App name 填 `Sai`。User support email 選你自己。
3. Audience 選 **External**。
4. Contact email 填你自己，勾選同意，按「Create」。
5. 「Data access」→「Add or remove scopes」→ 勾選 `.../auth/drive.file` → 「Update」→「Save」。
   - 只勾這一個。不要勾 `drive` 或 `drive.readonly`。

## 4. 把 app 改成「In production」（重要）

1. 「Audience」頁 → Publishing status →「Publish app」→ 確認。
2. 狀態要顯示 **In production**。

為什麼：app 留在「Testing」時，Google 發的 refresh token 7 天就過期，你每週都要重新連線。
`drive.file` 是非敏感 scope，改成 In production 不需要 Google 審核。

## 5. 建立桌面 OAuth client

1. 「Google Auth Platform」→「Clients」→「Create client」。
2. Application type 選 **Desktop app**。名稱填 `Sai Desktop`。
3. 按「Create」。畫面會顯示 **Client ID** 和 **Client secret**。
4. 把這兩個值記下來（第 8 步要用）。之後也可以在 Clients 清單裡再看到。

- 一定要選 Desktop app。選 Web application 的話，連線時會出現 `redirect_uri_mismatch`。
- 桌面 client 不需要填 redirect URI。Sai 用的是 `http://127.0.0.1:<port>/v1/connectors/gdrive/callback`，Google 對桌面 client 接受任何本機 port。

## 6. 建立 Picker 用的 API key

1. 「APIs & Services」→「Credentials」→「Create credentials」→「API key」。
2. 建好後按「Edit API key」（或鉛筆圖示），設定限制：
   - Application restrictions：選 **Websites**，加入
     - `http://localhost:5173/*`
     - `http://127.0.0.1:5173/*`
   - API restrictions：選 **Restrict key**，只勾 **Google Picker API**。
3. 按「Save」，記下這個 key。

## 7. 找 project number

1. 左上角 project 選單旁的「Dashboard」，或「IAM & Admin」→「Settings」。
2. 找 **Project number**（一串純數字，不是 project ID）。記下來。

## 8. 填進 `.env.local`

打開 `C:\Users\Wade_TPE\Documents\Sai\.env.local`，加入四行（換成你的值）：

```
GOOGLE_DRIVE_CLIENT_ID=<第 5 步的 Client ID>
GOOGLE_DRIVE_CLIENT_SECRET=<第 5 步的 Client secret>
GOOGLE_DRIVE_API_KEY=<第 6 步的 API key>
GOOGLE_DRIVE_APP_ID=<第 7 步的 project number>
```

存檔後重新啟動 Sai runtime。

## 9. 在 Sai 連線

1. 打開 Sai → 設定 → **Google Drive**。狀態應顯示「未連線」，旁邊有「連線」。
2. 按「連線」。新分頁會打開 Google 登入。
3. 選你的帳號。如果出現「Google 尚未驗證這個應用程式」，按「進階」→「前往 Sai（不安全）」。這是你自己的 app。
4. 按「允許」。分頁會顯示「Google Drive 已連線」，可以關掉。
5. 回到 Sai 設定頁。幾秒內狀態變成「已連線」。

## 10. 挑檔案

1. 到檔案庫，按「從 Google Drive 挑選」。Google Picker 會打開，只顯示 Google 文件、PDF、純文字和 Markdown。
2. 選一個或多個檔案，按「Select」。
3. 結果顯示在按鈕下方。放進檔案庫的檔案直接啟用，已經成為 Knowledge。沒有匯入的檔案會寫出原因。
4. 不想讓 Sai 用的檔案，打開它的來源頁，在「⋯」選「停用」。Sai 不再把它整理成筆記，回答也不會用它。再挑一次仍是停用。要再使用，打開它的來源頁，按「重新啟用」。當初一起停用的那幾份也會回來。停用只處理這份檔案的每個版本，和內容相同的副本。另一份檔案後來的新版本照常使用（ADR-159）。檔案在 Drive 上改過、再挑一次時，新版本照你對這份檔案的選擇。新版本的內容和你停用的另一份檔案相同時，Sai 會存下它，但不使用，較早的版本照常使用。停用的內容不管之後從哪裡再進來，都維持停用，直到你按「重新啟用」。刪除 Drive 檔案之後，再挑一次也不會回來（ADR-149）。從電腦加入的檔案也照停用的規則，但刪除之後再加入，就當成新的檔案（ADR-155）。
5. 較早匯入的 Drive 檔案，Sai 會用檔案大小和文字，找出從電腦加入的同一份檔案。停用、刪除或改為個人時，兩份一起離開。重新挑選一次也可以。Google 文件沒有檔案大小，用文字比對。掃描檔的文字太少，看不出是哪一份時，改看檔案內容，或檔案大小和文字都相同才算同一份（ADR-175）。Sai 換過讀 PDF 的套件之後，少數較早匯入的 PDF 會認不出來。刪除或停用時，畫面會列出大小相同、Sai 無法確定的 Drive 檔案，勾選就一起處理。

## 中斷連線

設定頁按「中斷連線」。Sai 會向 Google 撤銷授權，再刪掉本機的 refresh token。
如果畫面說「本機已中斷」，表示向 Google 撤銷沒有成功。請到 <https://myaccount.google.com/permissions> 手動移除 Sai。

---

## 常見問題

| 現象 | 原因與處理 |
|---|---|
| 設定頁顯示「尚未設定」 | `GOOGLE_DRIVE_CLIENT_ID` 或 `GOOGLE_DRIVE_CLIENT_SECRET` 沒填，或填完沒重啟 runtime。 |
| 已連線，但檔案庫沒有「從 Google Drive 挑選」，設定頁說還不能挑選檔案 | `GOOGLE_DRIVE_API_KEY` 或 `GOOGLE_DRIVE_APP_ID` 沒填。 |
| Google 頁面顯示 `redirect_uri_mismatch` | 第 5 步建成了 Web application。重建一個 Desktop app client。 |
| Picker 開成空白或顯示錯誤 | Google Picker API 沒開（第 2 步）、API key 的網站限制不含 `localhost:5173`（第 6 步），或 `GOOGLE_DRIVE_APP_ID` 填成 project ID 而不是 project number。 |
| 大約 7 天後又變成「未連線」 | app 還在 Testing（第 4 步）。改成 In production 後重新連線。 |
| 匯入時顯示「Google Drive 沒有讓 Sai 讀這份檔案」 | `drive.file` 只開放你在 Picker 裡挑的檔案。請從「從 Google Drive 挑選」選它，並確認你有下載權限。 |
| 匯入 PDF 時顯示「讀不出文字」 | 檔案可能損壞、加密，或是沒有文字層的掃描檔。Sai 不替 Drive 的掃描檔做文字辨識。 |
