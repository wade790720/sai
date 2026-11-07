# Ask on home

The Owner types a question on the V4 home orb, gets Sai's reply in the side answer panel, can open the full chat list, rename a thread, and delete it.

## Sub-features

- `ask-submit` sends from the home textbox and shows a reply in the answer panel.
- `ask-open-full` opens the conversations list from the panel.
- `ask-rename` renames the new thread.
- `ask-delete` deletes the thread and shows a status confirmation.

## How to get to it (user POV)

- Land on `/` with the home orb and the `Ask Sai…` textbox.
- Type a question and press Enter (or use the ask control the UI exposes).
- From the answer panel, choose `See the full chat` (name may include ellipsis variants; match `/See the full chat/`).

## Driving it with Playwright

Preconditions:

- Doctor passed; UI at `http://127.0.0.1:$VERIFY_UI_PORT/`.
- Locale English seed as in the map README.
- Runtime launched with `--mock` (fixed reply text is enough to prove the panel path).

- **Open home.** `page.goto('/')`. The textbox `Ask Sai…` is visible.
- **Ask.** Fill a unique question string, press Enter. Expect `complementary` named `Sai's answer` to show a Sai message (timeout up to 30s). With `--mock`, the panel still fills; assert the panel is visible and contains assistant content.
- **Open full chat.** Click button matching `/See the full chat/`. Expect `complementary` named `Conversations`.
- **Rename.** Open `More actions for…` on the new row → `Rename` → submit a unique title → title visible in the list.
- **Delete.** More actions → `Delete` → confirm in `Delete this chat?` → title gone; status containing `Chat deleted`.
- **Proof.** Write ARIA snapshot + screenshot under `artifacts/<run_id>/ask-on-home/` via the drive helper, with `meta.json` recording ports and the question string.

Or run the packaged helper:

```bash
.cursor/skills/verify-sai/scripts/drive-home-ask.mjs
```

## Gotchas

- Unless `GET /v1/first-run` is stubbed to `needed:false` (an empty Workspace needs it), the first-run flow can block the ask box.
- `localhost` vs `127.0.0.1` can hit a different Vite (Owner on `[::1]:5173`). Always use `127.0.0.1` and the verify UI port.
- A visible spinner is not proof; wait for panel Sai content and the conversations mutations.
- Do not use the Owner `:8787` stack for this journey.
