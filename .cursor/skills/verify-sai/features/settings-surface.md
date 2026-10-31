# Settings surface

The Owner opens Settings from the dock and sees configuration sections without triggering paid provider calls.

## Sub-features

- `settings-open` opens Settings from `Main navigation`.
- `settings-sections` shows expected section headings (e.g. Sandbox, providers) as read-only observation.

## How to get to it (user POV)

- Dock → `Settings`.

## Driving it with Playwright

Preconditions:

- Doctor passed; English locale seed.
- `--mock` runtime (no live key test buttons).

- **Open.** Click dock `Settings`. Expect Settings chrome / sections.
- **Observe.** Locate a stable heading such as `Sandbox` (exact) without clicking `Try the sandbox` unless a separate feature covers sandbox (sandbox spawns another runtime — out of scope for baseline verify-sai unless explicitly extended).
- **Proof.** Screenshot of Settings; ARIA snapshot; `meta.json`. Do not click provider “test connection” or save real keys.

## Gotchas

- Sandbox start is a separate, heavier journey (`ui/e2e/m7-sandbox.spec.ts`); do not start it from this feature without extending launch/cleanup for the child sandbox port.
- Never paste Owner API keys into an isolated verify run.
