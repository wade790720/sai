---
name: data-erase-restore
description: "Formally checks Sai's delete-all-data (sai/erase.py hold, runtimes, starting, run_pending; server serve and _erase_if_requested) and live backup restore (sai/backup.py restore_backup with replace_live): neither deletes or moves data/ while a runtime has it open, and an erase that clears its marker leaves no data behind. Use when changing sai/erase.py, restore_backup or runtime_listening in sai/backup.py, serve, _erase_if_requested or the /v1/data/erase routes in sai/runtime/server.py, or scripts/backup_data.py restore."
---

# data-erase-restore

## Property (plain)

**Promise 1.** Delete-all-data and a live restore never delete or move `data/` while a Sai runtime has it open. A runtime keeps rows in memory and writes them back, so data deleted under it comes back half-written.

**Promise 2.** When an erase removes the `data.erase-pending` marker, nothing of the person's data is left: not in `data/`, not in a `data.before-restore-*` copy, not in a `data.restoring-*` copy. A start that crashes half-way keeps the marker, so the next start tries again.

**Harm if broken.** 1: the person's data is torn or partly restored by a runtime's next write. 2: the person asked for everything to be deleted, and some of it stays with nothing left to retry.

## Why this tool

The question is about the order of steps across processes and crashes, which suits a model checker. The machine has no Java, so TLA+/TLC is out; like `verify-library-jobs-send-once`, the check is a breadth-first model checker in Python (stdlib only), under a second. Each modeled action is one step in the code, named in brackets in the counterexample.

The model is tied to the code: before exploring, `check.py` reads `run_pending`, `restore_backup`, `serve` and `_erase_if_requested` and checks that the code steps the model stands for are still there, in the model's order, and that `DEFAULT_PORTS` is still `(8787,)`. If not, it prints `MODEL_STALE`, names the function, and exits `2`.

## Coverage record

| Item | Value |
|------|--------|
| Code | `sai/erase.py`: `request`, `cancel`, `hold` (each runtime's lock in `data.runtimes/<port>.lock`), `runtimes` (the ports whose lock someone else holds), `starting` (`data.runtimes/start.lock`), `run_pending` (data children, then before-restore copies, then restoring copies, then the marker). `sai/runtime/server.py`: `serve` (`erase.hold` before `_erase_if_requested`, which comes before the stores open), `_erase_if_requested` (every start, marker or not, enters `erase.starting`, then checks the marker, then `erase.runtimes(data_dir, but=port)`, then `run_pending`), the `POST` and `DELETE /v1/data/erase` routes. `sai/backup.py`: `restore_backup(replace_live=True)` (one `runtime_listening(ports)` check, unpack, rename aside, `erase.cancel`, move), `DEFAULT_PORTS`. `scripts/backup_data.py restore --replace-live --port` |
| Last sync commit | the SAI-578 commit (`erase.py` and `server.py`; `backup.py` last changed in `15f8c9bd`) |
| Model | Two runtimes share one data folder: A on 8787, B on 18850. A start takes its lock, then waits for `start.lock`, then opens the stores (nothing pending) or checks the other locks and erases or opens the stores. Each runtime can request erase, cancel, stop, or crash while starting, checking or erasing; a crash drops its locks. One live restore run, which can stop between any two steps. `--one-runtime` keeps only A. `--scope erase` leaves the restore out. |
| Out of scope | `create_backup` and its reads while the runtime writes, `verify_backup`, the KEPT folders and `.gitkeep` files `run_pending` keeps, Windows refusing to delete or rename open files (see Honest limits), a process other than `serve` that opens the stores without a lock (scripts, tests) |

Move the sync commit only after confirming the model still describes the code at the new commit (`/maintain-formal-verification-skill`).

## Run

From the repo root. The gate for a change is the erase setting, which must pass:

```bash
python .claude/skills/data-erase-restore/model/check.py --scope erase
```

Exit `0` and `PASS(faithful)`: holds in every reachable state. Exit `1` and a path: a promise breaks. Exit `2` and `MODEL_STALE`: the code changed under the model; update the model first (below).

The other two settings fail today on the findings below. Run them too and compare with the expected path; a different path, or a pass, means something changed:

```bash
python .claude/skills/data-erase-restore/model/check.py
python .claude/skills/data-erase-restore/model/check.py --one-runtime
```

| Setting | Expected today |
|---|---|
| `--scope erase` | `PASS(faithful)`, 96 states |
| `--one-runtime` | Finding 3: restore checks 8787, A starts during the unpack, `restore: aside` while A is up |
| (all) | Finding 3 again, the shortest path; finding 2 (B on 18850, restore checks only 8787) is the next once 3 is fixed |

Prove the checker can still fail (required after any edit to the model). Each must print `PASS(broken-...)` and exit `0`:

```bash
python .claude/skills/data-erase-restore/model/check.py --scope erase --broken marker-first
python .claude/skills/data-erase-restore/model/check.py --scope erase --broken no-hold
python .claude/skills/data-erase-restore/model/check.py --scope erase --broken no-start-lock
```

| Break | Expected catch |
|---|---|
| `marker-first`: `run_pending` removes the marker before the data | `ERASE_INCOMPLETE` |
| `no-hold`: a runtime runs without its lock, so `erase.runtimes` never sees it (finding 1 as it was) | `DELETED_UNDER_RUNTIME` |
| `no-start-lock`: starts do not wait for each other, so one opens its stores while another erases | `DELETED_UNDER_RUNTIME` |

## Invariants (model)

- `DELETED_UNDER_RUNTIME`: `data/` goes from holding data to not, by erase or by the restore's rename, while a runtime other than the one acting is up.
- `ERASE_INCOMPLETE`: an erase step clears the marker while `data/`, a before-restore copy or a restoring copy still holds data.

## Findings

1. **Fixed in SAI-578.** Erase deleted under a runtime that never touched the erase route: the marker listed only the ports that had pressed delete, so a start checked `[8787]` and deleted `data/` while B on 18850 had it open. Each runtime now holds a lock for its whole life, and the start checks every lock. Present from `15f8c9bd` to SAI-578.

Open, for SAI-579 and SAI-580. Every start, with or without a marker, waits for `start.lock`, so a restore that holds `erase.starting` from its `erase.runtimes(data_dir)` check until the move is done closes both:

2. **Live restore checks one port.** `restore_backup` checks `runtime_listening(ports)` with `DEFAULT_PORTS = (8787,)`, or the one `--port` given to `scripts/backup_data.py`. A runtime on any other port, alone, is not seen, and its data is moved aside under it. Present since `1a8d4bbc`.
3. **Live restore checks once, before unpacking.** A runtime that starts while the archive unpacks is not seen, and the rename moves `data/` aside under it. Present since `1a8d4bbc`.

## When the code changes

1. Run the gate. `MODEL_STALE` names the function whose steps moved, were renamed or disappeared.
2. Read the diff of that function. If the steps only moved text without changing order or meaning, update `SOURCE_ORDER` in `check.py`. If the order or a check changed, change the matching step list (`ERASE_STEPS`, `RESTORE_STEPS`, the start check in `successors`) to describe the code as it is now, then `SOURCE_ORDER`.
3. Rerun every setting and the two `--broken` runs. Never weaken an invariant or remove a step to get a pass.

## Reading a failure

Each step names the code in brackets. Replay it against the code. If a step cannot happen there, the model is wrong: fix `check.py` and say what was wrong. If every step can happen, it is a bug in the product: report the path, the harm and the commit that introduced it. Do not change product code from this skill unless the Owner asks.

## Honest limits

A pass covers this model: two runtimes, one restore, crashes between steps. On Windows, deleting or renaming a file another process holds open fails with an error, which `_erase_if_requested` reports and retries; the model treats deletes as always succeeding, so on Windows findings 2 and 3 may end in an error instead of torn data, depending on which files the runtime holds open at that moment. Linux and macOS do not refuse.
