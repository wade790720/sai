# Build the Owner's Windows installer

Sai desktop opens the existing loopback interface in one Tauri 2 window. It uses local Python and the Owner's stable Sai checkout. Python and its dependencies must already be installed. This package is unsigned and has no updater.

Run these commands from the repository root in PowerShell.

```powershell
npm ci --prefix ui
Push-Location ui
npx vite build
Pop-Location
npm ci --prefix desktop
node desktop/scripts/prepare-release.mjs 'C:/Users/Wade_TPE/Documents/Sai'
Push-Location desktop
npm run tauri -- build
Pop-Location
```

The installer is under `desktop/src-tauri/target/release/bundle/nsis/`. The generated, ignored `desktop/src-tauri/resources/launch.json` points to the stable checkout. Preparation validates that this directory contains Sai, its configuration, and a main Git checkout. If the path argument is omitted, `SAI_DESKTOP_REPOSITORY` takes precedence over the confirmed Git common directory's parent. Nothing infers a repository path at runtime.

The installer contains the native executable, local loading page, `launch.json`, and built UI under `ui/`. It contains no Python, data, dotenv files, or repository source. The build worktree can be archived after installation. The configured stable repository must remain available.

## Configure the local runtime

The installed `launch.json` sits beside the executable. `SAI_DESKTOP_CONFIG` selects a replacement JSON file for the entire configuration. Other environment variables do not merge individual fields into this file. Do not put credentials in it.

```json
{
  "version": 1,
  "executable": "python",
  "args": ["-m", "sai.runtime.server"],
  "working_directory": "C:/Users/Wade_TPE/Documents/Sai",
  "sai_root": "C:/Users/Wade_TPE/Documents/Sai",
  "port": 8787,
  "ui_dist": null
}
```

`working_directory` is the code directory. `sai_root` is the existing data and configuration root. Both must be existing absolute directories. `ui_dist: null` uses the installed UI. An explicit `ui_dist` must be an absolute directory containing `index.html`. Python receives that directory as `SAI_UI_DIST`. An attached runtime continues serving its own UI files.

`executable` and `args` run directly without a shell. Use the Python executable itself, not `cmd`, PowerShell, or a process wrapper. The launcher appends `--host 127.0.0.1 --port <port>`. Do not repeat those flags in `args`. Future packaged runtimes can replace the executable and arguments through the same configuration.

The shell attaches only after a valid `/v1/status` response. Only connection refusal permits a new child. A timeout, malformed response, occupied non-Sai port, missing executable, or failed startup stays visible with a correction and the selected configuration path. When a Sai on another port already has the same data open, the new runtime does not start and the window names that port, or says that the port is not known. There is no automatic retry. Close the window, correct the configuration, and reopen Sai.

Closing an attached window leaves its runtime running. Closing an owned window requests authenticated shutdown, then uses a bounded kill and wait on the retained child handle if needed. Normal close waits for cleanup. Forced termination or a native crash has no child-cleanup guarantee. A second launch focuses the existing window and does not read its new configuration.

## Sai's own retrieval service

Finding archive passages by meaning needs Sai's embed and rerank server. The Python runtime starts it, not the shell, and only once a person has turned on 「用語意找資料」 (a retrieval grant). It listens on `127.0.0.1:8091` (`SAI_RETRIEVAL_BASE_URL` moves it) and exits with the runtime that started it; another runtime that needs it starts it again.

The server runs in its own virtualenv. The installer ships none. After the consent, Sai builds it in the background with its own Python (64-bit, 3.10 to 3.13) in `%USERPROFILE%\.sai\retrieval`, where every checkout and runtime of the user finds it. `SAI_RETRIEVAL_HOME` moves that folder; an isolated runtime (`SAI_REQUIRE_ISOLATED_ROOT=1`) without it uses `<sai_root>\retrieval`. The environment is `env-<pins>` in there. Changed pins ask for a new consent and build beside the old one, which you can delete by hand. With an NVIDIA card of 4 GB or more, driver 527 or later and no RTX 50 (torch 2.6.0 does not support it) it downloads about 2.7 GB from pypi.org and download.pytorch.org and needs 10 GB free, the models included. Without such a card it downloads about 0.3 GB and needs 5 GB free, and most turns are too slow for the 10-second limit. The library shows the step. After a failure it shows the reason, the path of `install.log` and 「重試」. After a crash 「重試」 first checks every installed file, which can take a few minutes, and builds a damaged environment again. When `nvidia-smi` fails, it keeps the packages it had, GPU or CPU. To build the environment again, for example after adding a graphics card, close Sai, delete the folder and open Sai.

`SAI_RETRIEVAL_PYTHON` in `.env.local`, or a `.venv-retrieval` in the stable checkout, is used instead when it exists. `python scripts/run_local_retrieval.py` (the server alone, by hand) uses the same three places and installs nothing. The first start downloads the two Qwen3 0.6B models, about 2.4 GB, into the Hugging Face cache, never into the repository. Its output is in `<sai_root>/data/logs/retrieval_server.log`. While it is loading or not answering, chat turns match words only and say so; the next turn that needs it starts it again, and a stopped download resumes. When a model no longer loads from the cache, the server downloads its damaged files again.

The remote interface has no native shell, filesystem, or IPC permissions. Navigation remains within its exact configured loopback origin. External windows are blocked.

## Verify without touching the Owner's runtime

Use a scratch data directory and a free port other than 8787. Keep `working_directory` on the code checkout. Set `sai_root` to scratch and add `--mock` to `args`. Set `SAI_DESKTOP_CONFIG` to that file, `SAI_REQUIRE_ISOLATED_ROOT=1`, and `SAI_REAL_ROOT` to the Owner's stable checkout. Disable model startup checking and credentials in the isolated environment. The desktop rejects port 8787 before probing when `SAI_REQUIRE_ISOLATED_ROOT=1` or `SAI_AUTOSTART=isolated`.

```powershell
cargo fmt --manifest-path desktop/src-tauri/Cargo.toml --check
cargo test --manifest-path desktop/src-tauri/Cargo.toml -- --test-threads=1
pytest -q -m quick
python scripts/ctx.py brief --write
python scripts/validate_docs.py
```

Rust lifecycle tests use real MOCK Python helper processes on ephemeral ports. Native installer, single-instance focus, page rendering, and close behavior also need an installed-app check with the scratch configuration. Never launch the default app or `tauri dev` as an isolated smoke.
