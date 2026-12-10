---
name: data-erase-restore
description: "Formally checks Sai's delete-all-data (sai/erase.py run_pending, server _erase_if_requested) and live backup restore (sai/backup.py restore_backup with replace_live): neither deletes or moves data/ while a runtime has it open, and an erase that clears its marker leaves no data behind. Use when changing sai/erase.py, restore_backup or runtime_listening in sai/backup.py, _erase_if_requested or the /v1/data/erase routes in sai/runtime/server.py, or scripts/backup_data.py restore."
---

# data-erase-restore

## Property (plain)

**Promise 1.** Delete-all-data and a live restore never delete or move `data/` while a Sai runtime has it open. A runtime keeps rows in memory and writes them back, so data deleted under it comes back half-written.

**Promise 2.** When an erase removes the `data.erase-pending` marker, nothing of the person's data is left: not in `data/`, not in a `data.before-restore-*` copy, not in a `data.restoring-*` copy. A start that crashes half-way keeps the marker, so the next start tries again.

**Harm if broken.** 1: the person's data is torn or partly restored by a runtime's next write. 2: the person asked for everything to be deleted, and some of it stays with nothing left to retry.

## Why this tool

The question is about the order of steps across processes and crashes, which suits a model checker. The machine has no Java, so TLA+/TLC is out; like `verify-library-jobs-send-once`, the check is a breadth-first model checker in Python (stdlib only), under a second. Each modeled action is one step in the code, named in brackets in the counterexample.

The model is tied to the code: before exploring, `check.py` reads `run_pending`, `restore_backup` and `_erase_if_requested` and checks that the code steps the model stands for are still there, in the model's order, and that `DEFAULT_PORTS` is still `(8787,)`. If not, it prints `MODEL_STALE`, names the function, and exits `2`.

## Coverage record

| Item | Value |
|------|--------|
| Code | `sai/erase.py`: `request`, `cancel`, `run_pending` (data children, then before-restore copies, then restoring copies, then the marker). `sai/runtime/server.py`: `_erase_if_requested` (checks `runtime_listening([port, *erase.ports_in_use(data_dir)])`), the `POST` and `DELETE /v1/data/erase` routes. `sai/backup.py`: `restore_backup(replace_live=True)` (one `runtime_listening(ports)` check, unpack, rename aside, `erase.cancel`, move), `DEFAULT_PORTS`. `scripts/backup_data.py restore --replace-live --port` |
| Last sync commit | `71633946` (`erase.py` and `backup.py` last changed in `15f8c9bd`, `server.py` in `68cec216`) |
| Model | Two runtimes share one data folder: A on 8787, B on 18850. Each can start, request erase, cancel, stop, or crash while erasing. One live restore run, which can stop between any two steps. `--one-runtime` keeps only A. `--scope erase` leaves the restore out. `--assume-known-runtimes` writes every runtime that is up at the request into the marker, which rules out finding 1 and checks the rest of the erase design. |
| Out of scope | `create_backup` and its reads while the runtime writes, `verify_backup`, the KEPT folders and `.gitkeep` files `run_pending` keeps, Windows refusing to delete or rename open files (see Honest limits), two starts racing between the check and the bind |

Move the sync commit only after confirming the model still describes the code at the new commit (`/maintain-formal-verification-skill`).

## Run

From the repo root. The gate for a change is the erase setting with known runtimes, which must pass:

```bash
python .claude/skills/data-erase-restore/model/check.py --scope erase --assume-known-runtimes
```

Exit `0` and `PASS(faithful)`: holds in every reachable state. Exit `1` and a path: a promise breaks. Exit `2` and `MODEL_STALE`: the code changed under the model; update the model first (below).

The other three settings fail today on the findings below. Run them too and compare with the expected path; a different path, or a pass, means something changed:

```bash
python .claude/skills/data-erase-restore/model/check.py
python .claude/skills/data-erase-restore/model/check.py --scope erase
python .claude/skills/data-erase-restore/model/check.py --one-runtime
```

| Setting | Expected today |
|---|---|
| `--scope erase --assume-known-runtimes` | `PASS(faithful)`, 157 states |
| `--scope erase` | Finding 1: `B:start` before the request, A requests and restarts, `A:erase live` while B is up |
| `--one-runtime` | Finding 3: restore checks 8787, A starts during the unpack, `restore: aside` while A is up |
| (all) | Finding 2: B runs on 18850, restore checks only 8787, `restore: aside` while B is up |

Prove the checker can still fail (required after any edit to the model). Each must print `PASS(broken-...)` and exit `0`:

```bash
python .claude/skills/data-erase-restore/model/check.py --scope erase --assume-known-runtimes --broken marker-first
python .claude/skills/data-erase-restore/model/check.py --scope erase --assume-known-runtimes --broken check-own-port-only
```

| Break | Expected catch |
|---|---|
| `marker-first`: `run_pending` removes the marker before the data | `ERASE_INCOMPLETE` |
| `check-own-port-only`: a start checks only its own port, not the ports in the marker | `DELETED_UNDER_RUNTIME` |

## Invariants (model)

- `DELETED_UNDER_RUNTIME`: `data/` goes from holding data to not, by erase or by the restore's rename, while a runtime other than the one acting is up.
- `ERASE_INCOMPLETE`: an erase step clears the marker while `data/`, a before-restore copy or a restoring copy still holds data.

## Findings (open, reported to the Owner, not fixed here)

1. **Erase deletes under a runtime that never touched the erase route.** A runs on 8787 and B on 18850 with the same `SAI_ROOT`. The person presses delete all data in A, so the marker holds only 8787. A stops and starts again: `_erase_if_requested` checks `[8787]`, nobody answers, `run_pending` deletes `data/` while B has it open. Present since the port list was added in `15f8c9bd`.
2. **Live restore checks one port.** `restore_backup` checks `runtime_listening(ports)` with `DEFAULT_PORTS = (8787,)`, or the one `--port` given to `scripts/backup_data.py`. A runtime on any other port, alone, is not seen, and its data is moved aside under it. Present since `1a8d4bbc`.
3. **Live restore checks once, before unpacking.** A runtime that starts while the archive unpacks is not seen, and the rename moves `data/` aside under it. Present since `1a8d4bbc`.

## When the code changes

1. Run the gate. `MODEL_STALE` names the function whose steps moved, were renamed or disappeared.
2. Read the diff of that function. If the steps only moved text without changing order or meaning, update `SOURCE_ORDER` in `check.py`. If the order or a check changed, change the matching step list (`ERASE_STEPS`, `RESTORE_STEPS`, the start check in `successors`) to describe the code as it is now, then `SOURCE_ORDER`.
3. Rerun every setting and the two `--broken` runs. Never weaken an invariant or remove a step to get a pass.

## Reading a failure

Each step names the code in brackets. Replay it against the code. If a step cannot happen there, the model is wrong: fix `check.py` and say what was wrong. If every step can happen, it is a bug in the product: report the path, the harm and the commit that introduced it. Do not change product code from this skill unless the Owner asks.

## Honest limits

A pass covers this model: two runtimes, one restore, crashes between steps. On Windows, deleting or renaming a file another process holds open fails with an error, which `_erase_if_requested` reports and retries; the model treats deletes as always succeeding, so on Windows findings 1 to 3 may end in an error instead of torn data, depending on which files the runtime holds open at that moment. Linux and macOS do not refuse.
