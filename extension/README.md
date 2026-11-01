# Sai Capture (browser extension, M5)

Highlight a YouTube transcript line or a passage on any web page, and keep it in your local Sai.
Contract: `docs/source/SPEC.yaml` → `capture_surface`, `excerpt`; ADR-067.

Plain JS, CSS and HTML. No bundler, no npm dependencies, no build step.

## Load it (Chrome or Edge, unpacked)

1. Open `chrome://extensions` (Edge: `edge://extensions`).
2. Turn on **Developer mode**.
3. Click **Load unpacked** and choose this `extension/` folder.
4. Pin **Sai Capture** to the toolbar.

## Connect to Sai

The extension speaks Chrome's UI language: Traditional Chinese (`_locales/zh_TW`, the default) or
English (`_locales/en`). Labels below are zh-TW first, English in brackets; they match the Sai UI.

1. Start Sai. By default the extension expects it at `http://127.0.0.1:8787`.
2. In Sai, open **設定 → 瀏覽器擴充功能** (Settings → Browser extension) and click **連線** (Connect).
   Sai shows a 6-digit **配對碼** (pairing code), valid 5 minutes.
3. Click the Sai toolbar button, type the code, click **連線** (Connect).
4. The popup shows **已連線** (Connected) and the Workspace label.

**中斷連線** (Disconnect) in the popup forgets the token in this browser. To revoke it in Sai as well,
click **中斷連線** under **設定 → 瀏覽器擴充功能** in Sai.

To use another address (a test runtime on another port, or a hosted Sai), open the extension
options (popup → **Change**). `http://127.0.0.1:<port>` and `http://localhost:<port>` are accepted
for a Sai on this computer; a hosted Sai must be `https://<host>`. Chrome asks you to allow that
one address. Changing the address disconnects; pair again. Pairing (the code and the HMAC proof)
works the same at every address.

## Use it

- **YouTube** (`youtube.com/watch`): the **Sai · 逐字稿** (Sai · transcript) panel sits beside the player.
  The current line follows the video. Click a timestamp to seek. Select text in a line, click
  **畫重點** (Highlight), add a note and pick **為什麼重要** (intent), click **存到知識庫** (Save).
  **把逐字稿送到 Sai** (Send transcript to Sai) stores the timed transcript in your Sai. It is sent only when you click.
- **Any other page**: select text, then right-click → **用 Sai 畫重點** (Highlight with Sai), or click the toolbar
  button → **替選取的文字畫重點** (Highlight the selected text). A note card opens on the page. Quotes longer than
  500 characters are refused with a message.

Colors and fonts copy the Sai Home tokens (`--sn-*`, `--i-*`, `--sai-font`); `test/i18n.test.js` fails if they drift.

## Permissions and why

| Permission | Why |
|---|---|
| `activeTab` | Read your selection on the current page, only after you click the toolbar button or the context-menu item. |
| `scripting` | Inject the selection reader and the note card into that page (same person action). Also re-inject the YouTube panel after in-app navigation. |
| `contextMenus` | The "Highlight with Sai" item on a selection. |
| `storage` | Keep the capture token and the runtime address in `chrome.storage.local`. |
| host `http://127.0.0.1:8787/*` | Talk to your local Sai. |
| host `https://www.youtube.com/watch*` | The transcript panel. Chrome ignores the path for host permissions, so the install prompt says "www.youtube.com". |
| optional host `http://127.0.0.1/*`, `http://localhost/*`, `https://*/*` | Requested only for the one address you type in options (another loopback port, or a hosted Sai over https). |

No "all sites" permission, no `tabs`, no `webRequest`, no cookies, no remote code, no analytics,
no `eval`. `lib/captions.js` and `lib/selector.js` are web-accessible on youtube.com only, so the
YouTube content script can import them.

## Privacy

- The extension talks only to your Sai (loopback by default, or the one address you set) and, on YouTube watch pages, to
  `www.youtube.com` itself (the watch page and its caption track, as your browser already does).
- It sends nothing until you act: a highlight is sent when you click **Save**; a transcript is sent
  when you click **Send transcript to Sai**.
- Sai stores the short quote, your note, and an anchor (video second, or page URL without its
  `#fragment` plus about 64 characters of context on each side). It never stores the page.
- The token is stored hashed in Sai and in plain form in this browser's extension storage. The
  extension never logs it.

## How the transcript is found (and why it can break)

The panel fetches `/watch?v=<id>` from youtube.com, reads `ytInitialPlayerResponse` from the HTML,
picks a caption track (a human track in your language first, then auto captions), and fetches its
`baseUrl` with `fmt=json3`. This is not an official API:

- YouTube can rename or move `ytInitialPlayerResponse` or `captionTracks`.
- YouTube sometimes answers the caption URL with an empty body (it may require a player-made
  token). The panel then says that YouTube did not send the captions and offers **Try again**.
- Videos without captions show an honest "no captions" message.
- The panel docks into `#secondary`; if YouTube changes that layout, it floats on the right instead.

## Test

```
node --test extension/test
```

`test/lib.test.js` covers the pure logic in `lib/` (TextQuoteSelector, json3 parsing, current-line
lookup, runtime-address rules, API error mapping, the runtime proof before any token is sent, payload checks). `test/static.test.js` checks the
manifest permissions, that no `eval`/`new Function`/remote script exists, and that shipped code names
only loopback and youtube.com URLs. `test/i18n.test.js` checks that zh_TW and en have the same keys,
that every key the code uses exists, that the pairing steps name the labels in `ui/src/locales/*/saiSetup.json`,
and that the colors match Sai Home. Tests read messages from `_locales/zh_TW` (`test/chrome-i18n-stub.js`).

Manual check against a test runtime (never port 8787, which is the real one):

1. Start a test Sai on another port, for example 9911, and set `http://127.0.0.1:9911` in options.
2. Pair with a code from that runtime's Settings.
3. On a YouTube video with captions: the panel loads, the active line follows playback, a
   timestamp click seeks, a highlight saves (toast "Saved to Sai." and a pin on the line), and
   **Send transcript to Sai** answers "Sent".
4. On an article: select a sentence → right-click → Highlight with Sai → Save.
5. Stop the test runtime and try again: the card stays open and says "Sai isn't running".
6. Revoke the pairing in Sai Settings and try again: the extension asks you to connect again.

Icons: `node extension/tools/make-icons.mjs` regenerates `icons/*.png`.
