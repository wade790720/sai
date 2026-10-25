> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\sai-release-001-20261013\`

# SAI-RELEASE-001 — Independent Engineering and Security Gate

Engineering: **PASS at the selected UI release scope**. Security: **PASS WITH LIMITATIONS at that scope**. No release-blocking source finding. This is not the Chief Architect final release decision.

## Source reviewed

Read original AGENTS.md, release SPEC/CURRENT_STATE/recent LOG contracts, existing API, isolation guards, provider-key tests and runtime settings tests. Reviewed the 34 exact selected UI paths in selection-manifest.json, including new files (ordinary git diff omits untracked files). The source snapshot and SHA-256 values are in engineering-security-gate.json. The full selected diff against 9dd0e8ea14a981fe5299ffa3efbd3b8a2a7f39ef is engineering-security-selected-source.diff; the complete tracked origin/main diff is engineering-security-origin-main.diff. Previous approved UI commits are included in the latter.

Read-only git confirms zero published-to-release diff under sai/, config/, SPEC.yaml, DECISIONS.json, ui/src/lib/, and ui/vite.config.ts. No API or architecture change is introduced. The pre-existing relationship-explorer npm check script is an additive UI verifier, not a dependency/provider change. Original dirty server.py and personal-context note were excluded.

## Named cases

| Case | Result | Evidence |
|---|---|---|
| ENG-01 | PASS | 34 selected UI source paths inspected including new untracked paths; saved exact source diff and hashes |
| ENG-02 | PASS | Published-to-release backend/config/SPEC/ADR/API/Vite unchanged; previous approved UI-only commits included |
| SEC-01 | PASS | Password inputs, ephemeral key draft, allowlisted existing runtimeSaveProviderKeys flow, masked four-character server hint; no browser key persistence or logging added |
| SEC-02 | PASS | Web search permission separate from per-run search consent; YouTube transcription potential upload/cost disclosed; no implicit API action introduced |
| ENG-03 | PASS | Unknown settings render unknown with retry; missing active provider health uses UNKNOWN; ModelPicker observed UNKNOWN stays unchecked |
| ENG-04 | PASS | Process state from dev status independent of real runtimeStatus connection; ensure/restart preserve existing guarded endpoints |
| ENG-05 | PASS | Saved feedback follows awaited server ACK; enable rollback on failure retained; stale error prevents saved display |
| ENG-06 | PASS_SOURCE | Drawer focus containment, Escape defaultPrevented guard, opener restoration, password masking; nested ModelPicker Escape respected. Browser execution belongs to separate reviewer gate |
| SEC-03 | PASS | Docs text rendered by React and default ReactMarkdown; Mermaid strict security and htmlLabels false retained; storage additions hold reading position/selection only |
| ENG-07 | PASS | Independent relevant settings/provider/i18n suite 110/110; no real_provider opt-in or Owner runtime used |
| SEC-04 | LIMITED | Supplemental unchanged HTTP malformed-input suite 11 passed, 7 failed; six explicit AdGuard responses, oversize actual body status 0 unresolved environment path. Not a UI-change blocker; no claim of successful HTTP input gate |

## Independent tests

`python -m pytest tests/test_runtime_settings_002.py tests/test_runtime_settings_002_1.py tests/test_runtime_settings_002_2.py tests/test_runtime_settings_002_3.py tests/test_runtime_settings_002_4.py tests/test_runtime_settings_002_5.py tests/test_runtime_settings_003.py tests/test_runtime_settings_groq_001.py tests/test_provider_keys.py tests/ui/test_ui_i18n.py -q --basetemp .pytest-release-eng-scratch-confirm --junitxml docs/reports/sai-release-001-20261013/engineering-security-tests.xml`

**110 passed in 6.86s**. Existing suite-wide sandbox remained active: isolated per-test SAI_ROOT, removed provider credentials, no non-loopback provider egress, no real-provider opt-in. The settings tests include mocked route health, disabled provider persistence, quota truth, model list behavior and independent process/connection presentation contracts. Provider-key tests verify isolated .env.local writes, allowlist, four-character hints and response scrubbing. i18n tests verify language wiring, stable machine values and routes.

The supplemental `tests/test_sec_runtime_input_001.py` run: **11 passed, 7 failed in 13.34s**. Exact output and all named test cases are preserved in security-input-environment-tests.txt/XML and gate JSON. The earlier combined run also yielded 121 passed / 7 failed, reproducing the same failure set.

Failed cases: `test_2_3_limit_is_exact`; five parametrizations of `test_4_5_invalid_content_length` (abc, -5, 12x, 1e3, blank); `test_16_slow_and_truncated_bodies`. Six return an explicit AdGuard blocking page instead of Sai JSON. The one-byte-over-limit body case returns status 0; there is no payload proving its exact cause, so it remains unresolved. The same suite successfully rejects huge declared bodies without reading and passes the bounded-read unit case. The HTTP input and server files are identical to published main; the UI does not modify malformed-body handling. These are nonblocking limitations of this UI-only change gate, not successful HTTP-security verification. No environment security setting was changed or bypassed.

## Limits and custody

This reviewer did not run independent browser interactions or visual screenshots; native browser/release reviewers own those results. Focus behavior is a source audit here, not a claim of live browser execution. The inherited graph mobile clipping judgment belongs to the Docs review and is not expanded here.

Initial scratch directory names were not ignored by the repository. Only those test-created directories were moved within the verified release root to .pytest_cache/release-engineering, which git check-ignore confirms is ignored. No source, backend, canonical state, Owner data, credential or environment-security modification was made. Report artifacts are the only deliverables. The orchestration session owns canonical release devlog/state reporting; no separate duplicate release state claim was appended by this read-only reviewer.
