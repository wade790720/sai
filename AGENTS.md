# Sai Agent Protocol

**Project root:** `C:\Users\Wade_TPE\Documents\Sai`

This is the first document any future agent, coding model, or human engineer must read before changing Sai.

---

## Before ANY implementation task

1. Read:
   - `AGENTS.md` (this file)
   - `docs/SPEC.md`
   - `docs/CURRENT_STATE.md`
   - the most recent relevant entries in `docs/LOG.md`
   - `docs/DECISIONS.md` if the task touches architecture

2. Inspect the existing code before proposing replacement architecture.

3. Never assume previous implementation succeeded simply because another model said so.

4. Verify through filesystem, source code, tests, runtime output, and/or build output where applicable.

5. **`docs/SPEC.md` is authoritative.**

6. A task prompt may extend SPEC.md, but may **not** silently contradict it.

7. If a requested task conflicts with SPEC.md: **STOP** and report the conflict.

8. Never modify SPEC.md merely because implementation is inconvenient.

9. Architectural changes require **explicit user approval**.

10. Every completed engineering session **MUST** append a new entry to `docs/LOG.md`.

11. Never rewrite old LOG entries. **`docs/LOG.md` is append-only.**

12. Update `docs/CURRENT_STATE.md` after meaningful implementation changes.

13. Record major architectural decisions in `docs/DECISIONS.md`.

14. Failures must be logged, not hidden.

15. Mock implementations must be explicitly labeled **MOCK**.

16. Never report something as complete unless it was actually verified.

---

## Document roles (do not mix)

| Document | Role |
|----------|------|
| `docs/SPEC.md` | What Sai **should** be (constitution) |
| `docs/CURRENT_STATE.md` | What Sai **currently** is (snapshot) |
| `docs/LOG.md` | What **happened** (append-only diary) |
| `docs/DECISIONS.md` | **Why** important choices were made |
| `data/dev/executions.jsonl` | Machine-readable append-only execution records |

---

## Completion sequence (mandatory)

```
IMPLEMENT → VERIFY → UPDATE STATE → APPEND LOG → REPORT
```

Never:

```
IMPLEMENT → CLAIM SUCCESS
```

At the end of every meaningful implementation task:

1. Run relevant verification.
2. Update `docs/CURRENT_STATE.md` if system state changed.
3. Append an execution record using `scripts/devlog.py` (writes `docs/LOG.md` and `data/dev/executions.jsonl`).
4. Only then report task completion to the user.

### Logging helper

```bat
python scripts/devlog.py add --task "TASK-ID" --agent "Cursor" --objective "..." --result SUCCESS
```

Or:

```bat
python scripts/devlog.py add --from-json path\to\report.json
```

---

## Evidence standard

- Prefer **EXISTS — NOT VERIFIED** over false SUCCESS claims.
- Prefer **MOCK** labels over implying live backend connectivity.
- Prefer filesystem / build / test evidence over chat history.

A new model with no prior chat must be able to understand Sai by reading:

1. `AGENTS.md`
2. `docs/SPEC.md`
3. `docs/CURRENT_STATE.md`
4. recent `docs/LOG.md`
5. `docs/DECISIONS.md` when necessary
