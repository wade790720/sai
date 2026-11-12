"""SAI-394: how well region formation alone puts each benchmark source in the right region.

Same test set, import and activation as the LIB-IDEAL-001 benchmark (scripts/library_benchmark.py),
with a real growth grant per folder, then NO library reorganisation: the shelf domain each source
gets comes only from region placements (Library.domain_name). Scored with the same domain_ok.

  SAI_TEST_REAL_PROVIDERS=1 SAI394_ENV_FILE=<dotenv with DASHSCOPE_API_KEY> \
  SAI394_OUT=<result.json> python -m pytest -q -s tests/knowledge/test_sai394_region_formation_accuracy.py

SAI394_DOCS=N measures only the first N documents (a smoke slice). The runtime is an isolated
SAI_ROOT under the test's tmp folder, on a free port; only Qwen answers (Groq and local are off).

SAI-396 adds test_accepted_placement_suggestions_accuracy: after activation, request placement
suggestions and accept them all (Bench.do_classify), then score with the same domain_ok over the same
denominator. Accepting everything is a measuring device, not product behaviour. Growth is not what it
measures, so by default it activates without a growth grant (SAI396_GROWTH=1 grows as above):

  SAI_TEST_REAL_PROVIDERS=1 SAI394_ENV_FILE=<dotenv> SAI396_OUT=<result.json> python -m pytest -q -s \
    tests/knowledge/test_sai394_region_formation_accuracy.py -k suggestions

SAI-408 adds test_organise_under_default_limits: the same scoring through the product path (grant for the planned
calls, background job, the shipped 120 s per-call timeout):

  SAI_TEST_REAL_PROVIDERS=1 SAI394_ENV_FILE=<dotenv> SAI408_OUT=<result.json> python -m pytest -q -s \
    tests/knowledge/test_sai394_region_formation_accuracy.py -k default_limits
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import library_benchmark as lb  # noqa: E402

pytestmark = pytest.mark.real_provider


def _rows(root: Path, name: str) -> list[dict]:
    return [json.loads(line) for path in root.rglob(name)
            for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class RunByRun(lb.Bench):
    """Activation as Bench.do_activate (one growth grant per folder), but one run per request.

    A folder of 11 to 14 sources in one POST /v1/collections/{id}/activate can pass the client's
    1800 s timeout at ~100 s per growth. POST /v1/knowledge/{run}/activate runs the same growth
    (_grow_from_activated_bundle) and shelving (_shelve_activated) for one run.
    """

    #: False: activate without a growth grant, so growth sends nothing (SAI-396's suggestion step).
    grow = True

    def do_activate(self) -> None:
        from sai.knowledge.ingestion.quality import is_low_quality

        per = []
        staged = [i for i in self.items if i.get("status") == "STAGED" and i.get("run_id")]
        for folder in sorted({i.get("folder") or "" for i in staged}):
            grant = self._growth_grant(folder) if self.grow else None
            for item in (i for i in staged if (i.get("folder") or "") == folder):
                if is_low_quality(item.get("text_quality")):  # held, as the collection route does
                    per.append({"folder": folder, "run_id": item["run_id"], "held": True})
                    continue
                if self.grow:
                    self.wait()
                start = time.perf_counter()
                status, body = self.rt.call("POST", f"/v1/knowledge/{item['run_id']}/activate",
                                            {"grant_id": grant["id"]} if grant else {})
                growth = body.get("growth") or {}
                ran = bool(growth.get("ok") and growth.get("ran"))
                per.append({"folder": folder, "run_id": item["run_id"], "doc": self._doc(item), "status": status,
                            "seconds": round(time.perf_counter() - start, 1), "growth_ok": int(ran),
                            "created": len(growth.get("created_ids") or []), "error": body.get("error"),
                            "growth": {k: v for k, v in growth.items() if not isinstance(v, list)}})
                self.log(f"  {per[-1]['doc']} {status} {per[-1]['seconds']} s created {per[-1]['created']}")
                if self.grow and not ran:  # a timed-out route cools down; the next source waits instead of failing at once
                    per[-1]["waited"] = self.rt.wait_ready("qwen", limit=900)
        _, col = self.rt.call("GET", f"/v1/collections/{self.cid}")
        for item in col["collection"]["items"]:
            doc = self._doc(item)
            if doc and item.get("run_id"):
                self.source_of[doc] = f"source.ingest.{item['run_id']}"
        self.doc_of = {s: d for d, s in self.source_of.items()}
        self.result["activate"] = {"folders": per, "sources": len(self.source_of)}


def test_region_formation_accuracy(tmp_path):
    env_file = os.environ.get("SAI394_ENV_FILE")
    if not env_file:
        pytest.skip("set SAI394_ENV_FILE to a dotenv file with DASHSCOPE_API_KEY")
    corpus, _ = lb.load()
    if os.environ.get("SAI394_DOCS"):
        corpus = {**corpus, "docs": corpus["docs"][: int(os.environ["SAI394_DOCS"])]}
    root = tmp_path / "rt"
    # The benchmark's isolated-config knob (180 s): a long growth answer passed it and the route cooled down.
    lb.QWEN_TIMEOUT = int(os.environ.get("SAI394_QWEN_TIMEOUT") or 900)
    proc, base = lb.spawn(root, Path(env_file), tmp_path / "runtime.log")
    try:
        rt = lb.Runtime(base, root)
        bench = RunByRun(rt, corpus, [], ["qwen"])
        result = bench.run(prepare=True, phases=set())  # import and activate only: no reorganisation
        shelves = bench._shelves()
    finally:
        proc.terminate()
        proc.wait(timeout=30)
        lb.restore_config(root)

    gold = {d["id"]: d["gold"] for d in corpus["docs"]}
    per_doc = [{"doc": doc, "source": s["id"], "domain": s.get("domain"),
                "gold_domain": corpus["domains"][gold[doc]["domain"]]["label"],
                "domain_ok": lb.domain_ok(s.get("domain"), gold[doc]["domain"], corpus)}
               for doc, s in sorted(shelves.items())]
    pred = {d: str(s.get("domain")) for d, s in shelves.items()}
    activate = result.get("activate") or {}
    out = {
        "models": result.get("models"), "stages": result.get("stages"), "activate": activate,
        "per_doc": per_doc, "shelved": len(per_doc),
        "domain_accuracy": lb._rate([r["domain_ok"] for r in per_doc]),
        "unplaced": sorted(d for d, s in shelves.items() if s.get("domain") == lb.UNPLACED),
        "domain_pairs": lb.pairwise(pred, {d: gold[d]["domain"] for d in shelves}),
        "regions": _rows(root, "domain_candidates.jsonl"),
        "placements": _rows(root, "domain_placements.jsonl"),
        "signals": _rows(root, "domain_signals.jsonl"),
        "source_of": bench.source_of,
    }
    Path(os.environ.get("SAI394_OUT") or tmp_path / "sai394.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nSAI-394 domain accuracy {out['domain_accuracy']:.1%} over {out['shelved']} sources; "
          f"unplaced {len(out['unplaced'])}; regions {len(out['regions'])}; placements {len(out['placements'])}; "
          f"growth ok {sum(f['growth_ok'] for f in activate.get('folders', []))}")
    # A run where growth never called a model measures nothing (the 2026-10-30 0/98 case).
    assert sum(f["growth_ok"] for f in activate.get("folders", [])) > 0, activate


def _score(bench: RunByRun, corpus: dict, shelves: dict) -> dict:
    """The SAI-394 scoring: domain_ok on each listed document's region name, 未歸屬 counted wrong."""
    gold = {d["id"]: d["gold"] for d in corpus["docs"]}
    per_doc = [{"doc": doc, "source": s["id"], "domain": s.get("domain"),
                "gold_domain": corpus["domains"][gold[doc]["domain"]]["label"],
                "domain_ok": lb.domain_ok(s.get("domain"), gold[doc]["domain"], corpus)}
               for doc, s in sorted(shelves.items())]
    return {"per_doc": per_doc, "shelved": len(per_doc),
            "domain_accuracy": lb._rate([r["domain_ok"] for r in per_doc]),
            "unplaced": sorted(d for d, s in shelves.items() if s.get("domain") == lb.UNPLACED),
            "domain_pairs": lb.pairwise({d: str(s.get("domain")) for d, s in shelves.items()},
                                        {d: gold[d]["domain"] for d in shelves})}


#: SAI-396 bar, written before the run: the old flow's 91.5% minus 5 points, as SAI-394.
SAI396_BAR = 0.865


def test_accepted_placement_suggestions_accuracy(tmp_path):
    env_file = os.environ.get("SAI394_ENV_FILE")
    if not env_file:
        pytest.skip("set SAI394_ENV_FILE to a dotenv file with DASHSCOPE_API_KEY")
    corpus, _ = lb.load()
    if os.environ.get("SAI394_DOCS"):
        corpus = {**corpus, "docs": corpus["docs"][: int(os.environ["SAI394_DOCS"])]}
    root = tmp_path / "rt"
    lb.QWEN_TIMEOUT = int(os.environ.get("SAI394_QWEN_TIMEOUT") or 900)
    proc, base = lb.spawn(root, Path(env_file), tmp_path / "runtime.log")
    try:
        rt = lb.Runtime(base, root)
        bench = RunByRun(rt, corpus, [], ["qwen"])
        bench.grow = os.environ.get("SAI396_GROWTH") == "1"
        # import, activate, then suggestions accepted all (do_classify); no other stage
        result = bench.run(prepare=True, phases={"classify"})
        shelves = bench._shelves()
        # The list hides same-bytes copies (LIB-IDEAL-002); read each copy's own page for the 98-source view.
        every = dict(shelves)
        for doc, sid in bench.source_of.items():
            if doc not in every:
                _, page = rt.call("GET", f"/v1/library/sources/{sid}")
                region = ((page.get("source") or {}).get("primary_region") or {}).get("name")
                every[doc] = {"id": sid, "domain": region or lb.UNPLACED, "hidden_copy": True}
    finally:
        proc.terminate()
        proc.wait(timeout=30)
        lb.restore_config(root)

    classify = result.get("classify") or {}
    out = {
        "grow": bench.grow, "models": result.get("models"), "stages": result.get("stages"),
        "activate": result.get("activate"), "rounds": classify.get("rounds"),
        **_score(bench, corpus, shelves),
        "regions": _rows(root, "domain_candidates.jsonl"),
        "placements": _rows(root, "domain_placements.jsonl"),
        "proposals": _rows(root, "proposals.jsonl"),
        "source_of": bench.source_of,
        "all_sources": _score(bench, corpus, every),
    }
    Path(os.environ.get("SAI396_OUT") or tmp_path / "sai396.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    verdict = "PASS" if out["domain_accuracy"] >= SAI396_BAR else "FAIL"
    print(f"\nSAI-396 domain accuracy {out['domain_accuracy']:.1%} over {out['shelved']} sources "
          f"(bar {SAI396_BAR:.1%}: {verdict}); with hidden copies {out['all_sources']['domain_accuracy']:.1%} over "
          f"{out['all_sources']['shelved']}; unplaced {len(out['unplaced'])}; regions {len(out['regions'])}; "
          f"rounds {[(r.get('proposals'), r.get('placed'), r.get('error')) for r in out['rounds'] or []]}")
    # A run where no suggestion came back measures nothing.
    assert any(r.get("proposals") for r in out["rounds"] or []), out["rounds"]


#: SAI-408 bar, written before the run: the same as SAI-396.
SAI408_BAR = 0.865


def _keep_library_timeout(tune):
    """lb.spawn's scratch config raises library_call_timeout_seconds with the Qwen timeout. SAI-408 measures the
    shipped per-call timeout, so it is put back to the copied value; the Qwen provider timeout stays raised,
    which a library call does not use (the router hands each library call the library timeout)."""
    import yaml

    def tuned(root: Path) -> dict:
        out = tune(root)
        path = root / "config" / "models.yaml"
        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
        if out.get("library_timeout_before") is None:
            cfg.pop("library_call_timeout_seconds", None)
        else:
            cfg["library_call_timeout_seconds"] = out["library_timeout_before"]
        path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return {**out, "library_timeout_after": cfg.get("library_call_timeout_seconds")}

    return tuned


def _press_organise(rt) -> dict:
    """The 整理 button: preview, a grant for exactly the calls the preview names, a background job, polled."""
    _, view = rt.call("GET", "/v1/library/reorganize/preview")
    if not view.get("count") or not view.get("provider"):
        return {"preview_error": view.get("error"), "catalogue": view.get("count")}
    consent = {"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"],
               **({"chain": view["chain"]} if view.get("chain") else {"model": view.get("model")})}
    start = time.perf_counter()
    status, made = rt.call("POST", "/v1/library/grants", {"consent": consent, "max_calls": view["max_calls"],
                                                          "ttl_hours": 24})
    if status != 201:
        return {"grant_error": made.get("error"), "catalogue": view["count"]}
    grant = made["grant"]
    _, made = rt.call("POST", "/v1/library/jobs", {"grant_id": grant["id"]})
    job = made["job"]
    while job["state"] in ("PENDING", "RUNNING"):
        time.sleep(3)
        _, got = rt.call("GET", f"/v1/library/jobs/{job['id']}")
        job = got["job"]
    _, grant = rt.call("GET", f"/v1/library/grants/{grant['id']}")
    return {"seconds": round(time.perf_counter() - start, 1), "catalogue": view["count"],
            "planned_batches": view["batches"], "max_calls": view["max_calls"],
            "used_calls": grant["grant"]["used_calls"], "state": job["state"], "reason": job["reason"],
            "result": job.get("result"),
            "batches": [{k: b.get(k) for k in ("status", "reason", "error_code", "model", "calls", "seconds",
                                                "proposals", "missing", "skipped")} | {"sources": len(b["source_ids"])}
                        for b in job["batches"]]}


def test_organise_under_default_limits(tmp_path, monkeypatch):
    """SAI-408: the product path. Each press is the button (grant for the planned calls, background job, the
    shipped 120 s per-call timeout); accept-all after it is the measuring device. Press again while sources
    without a suggestion remain and the last press placed something, at most 4 presses."""
    env_file = os.environ.get("SAI394_ENV_FILE")
    if not env_file:
        pytest.skip("set SAI394_ENV_FILE to a dotenv file with DASHSCOPE_API_KEY")
    corpus, _ = lb.load()
    if os.environ.get("SAI394_DOCS"):
        corpus = {**corpus, "docs": corpus["docs"][: int(os.environ["SAI394_DOCS"])]}
    root = tmp_path / "rt"
    lb.QWEN_TIMEOUT = int(os.environ.get("SAI394_QWEN_TIMEOUT") or 900)
    monkeypatch.setattr(lb, "tune_config", _keep_library_timeout(lb.tune_config))
    proc, base = lb.spawn(root, Path(env_file), tmp_path / "runtime.log")
    presses = []
    try:
        rt = lb.Runtime(base, root)
        bench = RunByRun(rt, corpus, [], ["qwen"])
        bench.grow = False  # growth sends nothing; the measured step is the suggestions (as SAI-396)
        result = bench.run(prepare=True, phases=set())

        def organise() -> None:
            for _ in range(4):
                press = _press_organise(rt)
                presses.append(press)
                if "batches" not in press:
                    break
                _, acc = rt.call("POST", "/v1/library/proposals/accept-all", {})
                press["accepted"] = len(acc.get("accepted") or [])
                press["placed"] = sum(1 for p in acc.get("accepted") or [] if p.get("region_id"))
                print(f"\npress {len(presses)}: {press['state']} {press['reason']} calls {press['used_calls']}/"
                      f"{press['max_calls']} placed {press['placed']} in {press['seconds']} s")
                if not press["placed"]:
                    break

        bench.stage("organise", organise)
        shelves = bench._shelves()
    finally:
        proc.terminate()
        proc.wait(timeout=30)
        lb.restore_config(root)

    tuning = json.loads((root / "config_tuning.json").read_text(encoding="utf-8"))
    out = {"ticket": "SAI-408", "isolated_config": tuning, "models": result.get("models"),
           "stages": bench.stages, "presses": presses, **_score(bench, corpus, shelves),
           "proposals": _rows(root, "proposals.jsonl"), "source_of": bench.source_of}
    Path(os.environ.get("SAI408_OUT") or tmp_path / "sai408.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    verdict = "PASS" if out["domain_accuracy"] >= SAI408_BAR else "FAIL"
    print(f"\nSAI-408 domain accuracy {out['domain_accuracy']:.1%} over {out['shelved']} sources "
          f"(bar {SAI408_BAR:.1%}: {verdict}); unplaced {len(out['unplaced'])}; library timeout "
          f"{tuning.get('library_timeout_after')}; presses {[(p.get('state'), p.get('used_calls')) for p in presses]}")
    assert tuning.get("library_timeout_after") == 120  # the shipped per-call timeout, not a raised one
    assert presses and "batches" in presses[0], presses
