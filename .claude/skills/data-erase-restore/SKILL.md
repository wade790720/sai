---
name: data-erase-restore
description: "Formally checks Sai's start on its data (sai/erase.py hold, runtimes, starting; server serve and _open_data), delete-all-data (run_pending, _erase_if_requested) and live backup restore (sai/backup.py restore_backup with replace_live, and _unpack): one Sai at most has data/ open, nothing deletes or moves data/ under it, and an erase that clears its marker leaves no data behind. Use when changing sai/erase.py, restore_backup or _unpack in sai/backup.py, serve, _open_data, _erase_if_requested or the /v1/data/erase routes in sai/runtime/server.py, or scripts/backup_data.py restore."
---

# data-erase-restore

## Property (plain)

**Promise 1.** Delete-all-data and a live restore never delete or move `data/` while a Sai runtime has it open. A runtime keeps rows in memory and writes them back, so data deleted under it comes back half-written.

**Promise 2.** When an erase removes the `data.erase-pending` marker, nothing of the person's data is left: not in `data/`, not in a `data.before-restore-*` copy, not in a `data.restoring-*` copy. A start that crashes half-way keeps the marker, so the next start tries again.

**Promise 3.** One Sai at most has `data/` open. Of two that start at the same moment, one runs and the other is refused; a start is refused only while another Sai holds its lock.

**Harm if broken.** 1: the person's data is torn or partly restored by a runtime's next write. 2: the person asked for everything to be deleted, and some of it stays with nothing left to retry. 3: two runtimes write their own memory over each other's rows, and what the person took away in one is still used in the other.

## Why this tool

The question is about the order of steps across processes and crashes, which suits a model checker. The machine has no Java, so TLA+/TLC is out; like `verify-library-jobs-send-once`, the check is a breadth-first model checker in Python (stdlib only), under a second. Each modeled action is one step in the code, named in brackets in the counterexample.

The model is tied to the code: before exploring, `check.py` reads `run_pending`, `restore_backup`, `_unpack`, `hold`, `_take`, `serve` and `_open_data` and checks that the code steps the model stands for are still there, in the model's order. If not, it prints `MODEL_STALE`, names the function, and exits `2`.

## Coverage record

| Item | Value |
|------|--------|
| Code | `sai/erase.py`: `request`, `cancel`, `real` (the folder behind a link; locks, marker and set-aside copies stand beside it), `hold` (waits up to `GRACE` while another lock is held, then refuses; else takes `data.runtimes/<port>.lock` by `_take`, which passes over a file that cannot be opened), `runtimes` (the ports whose lock is held, or whose lock file cannot be opened while a Sai on the same data answers on the port), `starting` (`data.runtimes/start.lock`), `run_pending` (data children, then before-restore copies, then restoring copies, then the marker). `sai/runtime/server.py`: `serve` (`_open_data` before the stores open), `_open_data` (every start enters `erase.starting`, then `erase.hold`, then `_erase_if_requested`, all inside the lock; refused, it ends the process), `_erase_if_requested` (`run_pending`, which checks the marker), the `POST` and `DELETE /v1/data/erase` routes. `sai/backup.py`: `restore_backup(replace_live=True)` (enters `erase.starting`, then `erase.runtimes(target)`, then `runtime_listening(ports)`, then `_unpack`: unpack, rename aside, `erase.cancel`, move, all inside the lock). `scripts/backup_data.py restore --replace-live` (passes `--port`, default 8787, as `ports`) |
| Last sync commit | the SAI-794 commit after the third review (`erase.py`, `server.py`, `backup.py`) |
| Model | Two starts on one data folder: A on 8787, B on 18850. A start waits for `start.lock`, looks for another lock, is refused or takes its own, then opens the stores (nothing pending) or erases. An erase can meet a file in use, keep the marker and open the stores. The one that runs can request erase, cancel or stop. A start can crash between any two steps; a crash drops its locks. The wait of `GRACE` is not modeled: a refused start is one that waited. One live restore run, which waits for `start.lock`, then checks every runtime lock, and can stop between any two steps. `--one-runtime` keeps only A. `--scope erase` leaves the restore out. |
| Out of scope | `create_backup` and its reads while the runtime writes, `verify_backup`, lock files that cannot be opened (`tests/test_one_sai_per_data_794.py` covers them), the KEPT folders and `.gitkeep` files `run_pending` keeps, Windows refusing to delete or rename open files (see Honest limits), a process other than `serve` that opens the stores without a lock (scripts, tests), and a runtime of a version from before the locks, which erase cannot see and restore sees only on the `--port` it checks |

Move the sync commit only after confirming the model still describes the code at the new commit (`/maintain-formal-verification-skill`).

## Run

From the repo root. Every setting is a gate and must pass:

```bash
python .claude/skills/data-erase-restore/model/check.py
python .claude/skills/data-erase-restore/model/check.py --one-runtime
python .claude/skills/data-erase-restore/model/check.py --scope erase
```

Exit `0` with `PASS(faithful)` means all three promises hold in every reachable state. Exit `1` with a path means a promise breaks. Exit `2` with `MODEL_STALE` means the code changed under the model; update the model first (below).

| Setting | Expected today |
|---|---|
| (all) | `PASS(faithful)`, 316 states |
| `--one-runtime` | `PASS(faithful)`, 156 states |
| `--scope erase` | `PASS(faithful)`, 54 states |

Prove the checker can still fail (required after any edit to the model). Each must print `PASS(broken-...)` and exit `0`:

```bash
python .claude/skills/data-erase-restore/model/check.py --scope erase --broken marker-first
python .claude/skills/data-erase-restore/model/check.py --scope erase --broken same-port-only
python .claude/skills/data-erase-restore/model/check.py --scope erase --broken no-start-lock
python .claude/skills/data-erase-restore/model/check.py --one-runtime --broken restore-no-lock
python .claude/skills/data-erase-restore/model/check.py --broken restore-one-port
```

| Break | Expected catch |
|---|---|
| `marker-first`: `run_pending` removes the marker before the data | `ERASE_INCOMPLETE` |
| `same-port-only`: a start does not see the lock of a runtime on another port (the rule before SAI-794) | `TWO_OPEN` |
| `no-start-lock`: starts do not wait for each other, so both look before either has its lock | `TWO_OPEN` |
| `restore-no-lock`: the restore checks the runtime locks but does not hold `start.lock`, so A starts during the unpack (finding 3 as it was) | `DELETED_UNDER_RUNTIME` |
| `restore-one-port`: the restore sees only the lock of 8787, so B on 18850 is missed (finding 2 as it was) | `DELETED_UNDER_RUNTIME` |

## Invariants (model)

- `DELETED_UNDER_RUNTIME`: `data/` goes from holding data to not, by erase or by the restore's rename, while a runtime other than the one acting is up.
- `TWO_OPEN`: two runtimes are erasing or up at the same time.
- `ERASE_INCOMPLETE`: an erase step clears the marker while `data/`, a before-restore copy or a restoring copy still holds data.

## Findings

1. **Fixed in SAI-578.** Erase deleted under a runtime that never touched the erase route: the marker listed only the ports that had pressed delete, so a start checked `[8787]` and deleted `data/` while B on 18850 had it open. Each runtime now holds a lock for its whole life, and the start checks every lock. Present from `15f8c9bd` to SAI-578.

2. **Fixed in SAI-579.** Live restore checked one port: `runtime_listening(ports)` with `DEFAULT_PORTS = (8787,)`, or the one `--port` given to `scripts/backup_data.py`. A runtime on any other port was not seen, and its data was moved aside under it. The restore now checks every runtime lock with `erase.runtimes(target)`. Present from `1a8d4bbc` to SAI-579.
3. **Fixed in SAI-580.** Live restore checked once, before unpacking: a runtime that started while the archive unpacked was not seen, and the rename moved `data/` aside under it. The restore now holds `erase.starting` from its check until the move is done, and every start waits for that lock. Present from `1a8d4bbc` to SAI-580.

Since SAI-794 a second Sai on the same data does not start at all, so finding 1 cannot come back while promise 3 holds.

## When the code changes

1. Run the gate. `MODEL_STALE` names the function whose steps moved, were renamed or disappeared.
2. Read the diff of that function. If the steps only moved text without changing order or meaning, update `SOURCE_ORDER` and `SOURCE_INSIDE` in `check.py`. If the order or a check changed, change the matching step list (`ERASE_STEPS`, `RESTORE_STEPS`, the start check in `successors`) to describe the code as it is now, then `SOURCE_ORDER`.
3. Rerun every setting and every `--broken` run. Never weaken an invariant or remove a step to get a pass.

## Reading a failure

Each step names the code in brackets. Replay it against the code. If a step cannot happen there, the model is wrong: fix `check.py` and say what was wrong. If every step can happen, it is a bug in the product: report the path, the harm and the commit that introduced it. Do not change product code from this skill unless the Owner asks.

## Honest limits

A pass covers this model: two starts, one restore, crashes between steps. On Windows, deleting or renaming a file another process holds open fails with an error, which `_erase_if_requested` reports and retries; the model treats deletes as always succeeding, so on Windows findings 2 and 3, before their fixes, could end in an error instead of torn data, depending on which files the runtime held open at that moment. Linux and macOS do not refuse.
