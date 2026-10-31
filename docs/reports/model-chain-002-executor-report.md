# MODEL-CHAIN-002 executor report

Branch: `fix/model-chain-002` (worktree). **Do not push/merge to main without Owner nod** (ticket).

## Did

1. `ModelRouter.model_chain`: capability without own chain → same provider GENERAL (primary first); GENERAL missing → `[model]`.
2. Own chain (even one model) never overridden by GENERAL (GRANT-CHAIN N3).
3. `generate_request`: skip mock unless caller asked (`provider=mock` / `only_providers` / SaiCore `prefer_mock` pin); exhausted real chain returns existing error, `result.mock` false. Removed silent `mock.generate` hop.
4. `provider_chain.provider_chain` delegates to `model_chain` (removed len&lt;2 GENERAL widen).
5. SPEC `0.21` → `0.22`; `model_chain.config` + `exhausted_chain`; ADR-090 proposed.
6. Tests: MODEL-CHAIN-002 acceptance + N3; touchpoints in exit-prototype auth, `test_model_router`, `test_runtime_settings_002`.

## Did not

- `config/models.yaml` unchanged.
- Vision routes unchanged.
- No `data/` writes; did not touch `:8787`.
- Did not push or merge to `main`.
- Did not edit protected handbook / ROADMAP / validate_docs / 05-tester.

## Needs a decision

- Owner nod before main (ticket + ADR-090 acceptance).
- ADR-090 stays **proposed** until Owner accepts (Fable already approved the SPEC lift on the ticket).

## Verification (this session)

| Check | Result |
|---|---|
| Focused routing/provider (model_chain, grant-chain, exit-prototype, model_router, settings_002, pinning) | **145 passed** |
| `pytest -q -m quick` (developer) | **480 passed**, 1 skipped; 2 failures fixed (F09 local_only + ROADMAP task id), rechecked those 2 passed |
| `pytest -q -n 4 --dist loadgroup` (executor full; no separate verifier on ticket) | **4225 passed**, 1 skipped; then fixed `test_legacy_mock_router_still_works`. Remaining first-pass fails were 4 timing flakes + 1 intake flake (passed on re-run). |
| `python scripts/validate_docs.py` | **PASS** |
| `npx vitest run --dir src` (ui) | **258 passed** (45 files) |
| `npx vite build` (ui) | **PASS** (built in 31.62s) |

**Do not push/merge to main** — Owner must nod first (ticket).

## 測試指引：無

No visible UI/product change; routing contract only.
