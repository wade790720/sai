"""DOMAIN-REPORT-P0-001: five-phase Domain report as a Library job. Fake providers only (no model calls)."""

from __future__ import annotations

import hashlib
import json
import re
from types import SimpleNamespace

import pytest

from sai.knowledge import domain_report as dr
from sai.knowledge.library import Library
from sai.knowledge.library_jobs import (
    CANCELLED, PARTIAL, PENDING, RUNNING, SUCCEEDED, WAITING_APPROVAL, LibraryJobs,
)
from sai.knowledge.library_reorg import LibraryReorg, ReorgError
from sai.runtime.read_now import FAILED as READ_FAILED, READ, ReadSource
from sai.runtime.search import MockSearchAdapter, SearchBudget

WS = "workspace.local-default"
DOMAIN = SimpleNamespace(id="dom_1", label="skool", display_name="Skool 經營", description="一人公司社群", workspace_id=WS)
QUESTION = "一人公司如何系統化經營 Skool 達到 MRR 30k？"
FAKE_THEORY = "Zorbian 留存定律"  # a name that exists nowhere: T4


class Crash(BaseException):
    """Stands in for the process dying while a request is out."""


class FakeRouter:
    """Two network-looking providers. Answers by step; records every prompt per provider."""

    def __init__(self, *, providers=("alpha", "beta"), mock=False, crash_on=None, on_call=None,
                 claims=None, ledger=True, relation="SUPPORTS", second_opinion=None) -> None:
        self.providers = {p: SimpleNamespace(base_url=f"https://api.{p}.example/v1", model=f"{p}-1") for p in providers}
        self.mock, self.crash_on, self.on_call, self.ledger = mock, crash_on, on_call, ledger
        self.relation, self.second_opinion = relation, second_opinion
        self.claims = claims or [("Skool 的 Pro 方案每月 99 美元", "existence"), (f"{FAKE_THEORY}可以預測流失", "existence")]
        self.calls: list[dict] = []

    def eligible_providers(self, **_kw):
        return list(self.providers)

    def model_chain(self, name, capability=None):
        return [f"{name}-1", f"{name}-2"]

    def route_refusal(self, *_a):
        return None

    def generate_request(self, request, *, provider=None, model=None, **_kw):
        p = request.prompt
        step = ("phase1" if "Independent Discovery" in p else "merge" if "請去重" in p else
                "crosscheck" if "第二位查核員" in p else "ledger" if "你是查核員" in p else "report" if "研究簡報" in p else "question")
        self.calls.append({"provider": provider, "model": model, "step": step, "prompt": p})
        if self.on_call:
            self.on_call(len(self.calls), step)
        if self.crash_on == len(self.calls):
            raise Crash()
        return SimpleNamespace(status="ok", text=self._answer(step, p), model=model or f"{provider}-1",
                               provider=provider, mock=self.mock, error=None, error_code=None, usage=None)

    def _answer(self, step, prompt):
        if step == "phase1":
            path = re.search(r'"path_id": "([ABC])"', prompt).group(1)
            return json.dumps({"path_id": path, "candidates": [
                {"name": f"{path}-MARK-{len(self.calls)}", "derivation": "鏈", "value": "v", "strongest_counterexample": "反例",
                 "falsifiable_prediction": "預測", "minimal_test": "測試", "premises": ["前提"]}], "gaps": []},
                ensure_ascii=False)
        if step == "merge":
            return json.dumps({"hypotheses": [
                {"statement": f"假說 {i}", "kind": "既有知識線索", "parents": ["p1.A.1", "p2.A.1"], "agreement": "shared",
                 "claims": [{"text": text, "kind": kind}],
                 "queries": {"existence": [f"q{i} exists"], "support": [f"q{i} support"], "counter": [f"q{i} counter"]}}
                for i, (text, kind) in enumerate(self.claims, 1)] + [
                {"statement": "沒有父的假說", "parents": ["p9.Z.9"], "claims": [{"text": "x", "kind": "support"}]}],
                "conflicts": ["c1"]}, ensure_ascii=False)
        if step == "crosscheck":
            n = int(re.search(r"剛好 (\d+) 個", prompt).group(1))
            return json.dumps({"verdicts": [self.second_opinion or self.relation] * n})
        if step == "ledger":
            if not self.ledger:
                return json.dumps({"entries": []})
            claims = re.findall(r"^- (.+)$", prompt.split("來源：")[0], re.M)
            entries = []
            for cid, body in re.findall(r"^\[([SL]\d+)\][^\n]*\n(.+)$", prompt, re.M):
                for claim in claims:
                    if claim in body:
                        entries.append({"claim": claim, "source": cid, "quote": claim, "relation": self.relation,
                                        "source_role": "PRIMARY", "period": "2026"})
            return json.dumps({"entries": entries}, ensure_ascii=False)
        if step == "report":
            return ("## 一句話答案\n答案。\n\n## 你可能沒想過的 3 件事\n- Pro 方案 99 美元 [S1] [S99]\n\n"
                    + "內容。" * 200 + "\n\n## 還不知道的\n- 有限制。")
        return json.dumps({"questions": ["Q1？", "Q2？", "Q3？"], "pick": 1, "reason": "代表性"}, ensure_ascii=False)


class FakeRead:
    """Pages by URL. Same text on two hosts = a copied report."""

    def __init__(self, pages: dict[str, str]) -> None:
        self.pages, self.reads = pages, []

    def read(self, url, *, run_id="", workspace_id="", record_failures=True):
        self.reads.append(url)
        text = self.pages.get(url)
        host = url.split("/")[2]
        if text is None:
            return ReadSource(url=url, kind="web", status=READ_FAILED, host=host, failure_code="HTTP_404")
        return ReadSource(url=url, kind="web", status=READ, host=host, ref=f"web:{url}", final_url=url,
                          title=f"page {host}", site_name=host, text=text, fetched_at="2026-11-03T00:00:00+00:00",
                          published_at="2026-05-01", content_hash=hashlib.sha256(text.encode()).hexdigest())


_OWN_WORDS = ["Our survey of forty communities found churn falls after onboarding calls.",
              "A creator interview series describes weekly live sessions and a members-only archive.",
              "Platform changelog notes from the spring release list discovery ranking changes."]


def _pages(claim, hosts, *, same_text=False):
    out = {}
    for i, h in enumerate(hosts):
        body = f"Report about pricing. {claim}. Observed in 2026." if same_text else \
            f"{_OWN_WORDS[i % 3]} {claim}. {_OWN_WORDS[(i + 1) % 3][::-1]}"
        out[f"https://{h}/p"] = body
    return out


def _setup(tmp_path, router, *, read=None, leads=None, search_available=True, library_items=(), jev=None):
    library = Library(WS, root=tmp_path / "knowledge", staging_root=tmp_path / "staging")
    jobs = LibraryJobs(LibraryReorg(library, router=router))
    if read is None:
        read = FakeRead(_pages("Skool 的 Pro 方案每月 99 美元", ["a.example", "b.example", "c.example"]))
    if leads is None:
        leads = {"q1 exists": list(read.pages)}
    core = SimpleNamespace(
        router=router,
        domain_candidates=SimpleNamespace(get=lambda i: DOMAIN if i == DOMAIN.id else None),
        research_service=SimpleNamespace(search_status=lambda: {"available": search_available, "provider": "mock-search",
                                                                 "egress_host": "search.mock.invalid"}),
        search_adapter=MockSearchAdapter(leads),
        search_budget=SearchBudget(None, monthly_limit=1000, cost_per_search=1),
        read_now=read,
    )
    reports = dr.DomainReports(core, jobs)
    reports.jev = jev
    reports.retrieve = lambda text, ws: list(library_items)
    jobs.domain_reports = reports
    return jobs, reports, core


def _consent(reports, question=QUESTION):
    p = reports.preview(DOMAIN.id, question)
    return {"purpose": dr.PURPOSE, "domain_id": DOMAIN.id, "question": question, "scope": p["scope"],
            "providers": [{"provider": x["provider"]} for x in p["providers"]], "search": p["search"]}


def _run(jobs, reports, question=QUESTION, **grant_kw):
    grant = jobs.grant(consent=_consent(reports, question), **grant_kw)
    job = jobs.create(grant["id"])
    return grant, jobs.process(job["id"])


def _report(reports, job):
    return reports.report(job["result"]["report_id"])


# -- model choice -------------------------------------------------------------------------------


class FakeJev:
    model = "jev-test"

    def __init__(self, scores):
        self.scores, self.asked = scores, 0

    def ask(self, state, questions):
        self.asked += 1
        out = {}
        for key, q in questions.items():
            m = re.search(r'model "([^"]+)"', q["instructions"]).group(1)
            out[key] = {"noul": self.scores.get(m, 0.1)}
        return out


def test_jev_ranks_once_picks_two_houses_and_reranks_only_for_a_new_provider(tmp_path):
    jev = FakeJev({"alpha-1": 0.95, "alpha-2": 0.94, "beta-2": 0.9, "beta-1": 0.5})
    cache = tmp_path / "rank.json"
    router = FakeRouter()
    ranking = dr.rank_models(dr.candidate_models(router), jev=jev, cache_file=cache)
    picked = dr.pick_two(ranking, router)
    # The two best are both alpha: the second pick must come from another provider.
    assert [(p["provider"], p["model"]) for p in picked] == [("alpha", "alpha-1"), ("beta", "beta-2")]
    assert picked[1]["models"] == ["beta-2", "beta-1"]
    dr.rank_models(dr.candidate_models(router), jev=jev, cache_file=cache)
    assert jev.asked == 1  # cached
    bigger = FakeRouter(providers=("alpha", "beta", "gamma"))
    dr.rank_models(dr.candidate_models(bigger), jev=jev, cache_file=cache)
    assert jev.asked == 2  # a new provider: ranked again


def test_a_provider_whose_models_are_all_refused_is_not_picked(tmp_path):
    router = FakeRouter(providers=("alpha", "beta", "gamma"))
    router.route_refusal = lambda p, m: "QUOTA_EXHAUSTED" if p == "beta" else None
    ranking = dr.rank_models(dr.candidate_models(router), jev=None, cache_file=tmp_path / "r.json")
    assert [p["provider"] for p in dr.pick_two(ranking, router)] == ["alpha", "gamma"]


def test_without_jev_routing_order_is_named_not_hidden(tmp_path):
    ranking = dr.rank_models(dr.candidate_models(FakeRouter()), jev=None, cache_file=tmp_path / "r.json")
    assert ranking["method"] == "ROUTING_ORDER_NO_JEV"


def test_one_provider_is_blocked_not_downgraded(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter(providers=("alpha",)))
    assert dr.BLOCKED_PROVIDER_REQUIREMENT in reports.preview(DOMAIN.id, QUESTION)["blocked"]
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent={"purpose": dr.PURPOSE, "domain_id": DOMAIN.id, "question": QUESTION})
    assert err.value.code == "blocked_provider_requirement"


def test_search_unavailable_refuses_the_grant(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter(), search_available=False)
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=_consent(reports))
    assert err.value.code == "search_unavailable"


def test_stale_consent_is_refused(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    consent = {**_consent(reports), "scope": "other"}
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=consent)
    assert err.value.code == "consent_mismatch"


# -- T1 phase 1 isolation ---------------------------------------------------------------------


def test_phase1_two_providers_three_paths_isolated_before_merge(tmp_path):
    router = FakeRouter()
    jobs, reports, _ = _setup(tmp_path, router)
    _, job = _run(jobs, reports)
    assert job["state"] == SUCCEEDED, job["reason"]
    p1 = [c for c in router.calls if c["step"] == "phase1"]
    assert sorted((c["provider"], re.search(r'"path_id": "(.)"', c["prompt"]).group(1)) for c in p1) == \
        [(p, x) for p in ("alpha", "beta") for x in "ABC"]
    first_merge = next(i for i, c in enumerate(router.calls) if c["step"] == "merge")
    assert all(i < first_merge for i, c in enumerate(router.calls) if c["step"] == "phase1")
    for c in p1:
        # Only the Domain name and the question: no other path's output, no page, no Library.
        assert "-MARK-" not in c["prompt"] and "http" not in c["prompt"] and "[L" not in c["prompt"]
        assert DOMAIN.display_name in c["prompt"] and QUESTION in c["prompt"]
    arts = {a["step"]: a for a in reports.artifacts(job["id"])}
    six = [arts[f"phase1.{s}.{p}"] for s in ("p1", "p2") for p in "ABC"]
    assert {(a["provider_id"], a["path_id"], a["prompt_version"]) for a in six} == \
        {(p, x, dr.PROMPT_VERSION) for p in ("alpha", "beta") for x in "ABC"}
    assert all(a["web_calls"] == 0 and a["library_calls"] == 0 for a in six)


def test_merge_keeps_parents_and_drops_orphans(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    assert all(h["parents"] for h in rep["hypotheses"])
    assert "沒有父的假說" not in json.dumps(rep["hypotheses"], ensure_ascii=False)


# -- T4 / T5 / T6 evidence -------------------------------------------------------------------


def test_three_independent_sources_support_and_fake_name_stays_unverified(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    by_text = {c["text"]: c for c in rep["claims"]}
    real = by_text["Skool 的 Pro 方案每月 99 美元"]
    assert real["verdict"] == dr.SUPPORTED and real["independent_sources"] == 3
    fake = by_text[f"{FAKE_THEORY}可以預測流失"]
    assert fake["verdict"] == dr.UNVERIFIED and "NO_EVIDENCE_FOUND" in fake["limitations"]
    assert fake["cite_ids"] == []
    assert rep["phases"]["phase2"] == dr.WITH_LIMITS  # one core claim lacks evidence


def test_copies_of_one_report_count_once(tmp_path):
    read = FakeRead(_pages("Skool 的 Pro 方案每月 99 美元", ["a.example", "b.example", "c.example"], same_text=True))
    jobs, reports, _ = _setup(tmp_path, FakeRouter(), read=read)
    _, job = _run(jobs, reports)
    real = next(c for c in _report(reports, job)["claims"] if c["text"].startswith("Skool"))
    assert real["independent_sources"] == 1 and real["verdict"] == dr.UNVERIFIED
    assert "COPIED_REPORTING" in real["limitations"]


def test_zero_sources_never_invents_a_citation(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter(), leads={})
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    assert all(c["verdict"] == dr.UNVERIFIED and not c["cite_ids"] for c in rep["claims"])
    assert rep["sources"] == [] and "[S1]" not in rep["markdown"] and "S99" not in rep["markdown"]
    assert sorted(rep["removed_citations"]) == ["S1", "S99"]
    assert rep["phases"]["phase2"] == dr.WITH_LIMITS


def test_citations_are_clickable_and_unrelated_ones_removed(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    assert "[S1](https://" in rep["markdown"]
    assert "S99" in rep["removed_citations"]


def test_second_model_disagreement_removes_the_evidence(tmp_path):
    router = FakeRouter(second_opinion="INSUFFICIENT")
    jobs, reports, _ = _setup(tmp_path, router)
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    real = next(c for c in rep["claims"] if c["text"].startswith("Skool"))
    assert real["verdict"] == dr.UNVERIFIED and real["cite_ids"] == []
    assert "CROSS_MODEL_DISAGREE" in real["limitations"]
    check = [c for c in router.calls if c["step"] == "crosscheck"]
    assert [c["provider"] for c in check] == ["beta"]  # the other provider, claim and quote only
    assert "http" not in check[0]["prompt"]


def test_scope_mismatch_removes_the_evidence(tmp_path):
    # A true sentence about another audience or setting must not count as support.
    router = FakeRouter(second_opinion="SCOPE_MISMATCH")
    jobs, reports, _ = _setup(tmp_path, router)
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    real = next(c for c in rep["claims"] if c["text"].startswith("Skool"))
    assert real["verdict"] == dr.UNVERIFIED and real["cite_ids"] == []
    assert "SCOPE_MISMATCH" in real["limitations"] and "CROSS_MODEL_DISAGREE" not in real["limitations"]
    check = next(c for c in router.calls if c["step"] == "crosscheck")
    assert "SCOPE_MISMATCH" in check["prompt"]
    ledger = next(c for c in router.calls if c["step"] == "ledger")
    assert "範圍要一致" in ledger["prompt"]
    # Existence claims are labelled so the scope rule is not applied to them.
    assert "名稱主張：Skool" in check["prompt"] and "名稱主張（" in ledger["prompt"]


def test_agreeing_second_model_keeps_the_evidence(tmp_path):
    router = FakeRouter()
    jobs, reports, _ = _setup(tmp_path, router)
    _, job = _run(jobs, reports)
    real = next(c for c in _report(reports, job)["claims"] if c["text"].startswith("Skool"))
    assert real["verdict"] == dr.SUPPORTED and "CROSS_MODEL_DISAGREE" not in real["limitations"]


def test_context_only_sources_are_neither_cited_nor_listed(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter(relation="CONTEXT_ONLY"))
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    assert all(c["cite_ids"] == [] for c in rep["claims"])
    assert "S1" in rep["removed_citations"] and "[S1]" not in rep["markdown"]
    assert len(rep["sources"]) == 3 and "page a.example" not in rep["markdown"]  # kept on the row, not listed


def test_search_that_never_runs_fails_phase2(tmp_path):
    jobs, reports, core = _setup(tmp_path, FakeRouter())
    core.search_adapter = MockSearchAdapter({}, fail="HTTP_500", billed_on_error=False)
    _, job = _run(jobs, reports)
    assert job["state"] == "FAILED" and job["reason"].startswith("phase2_blocked")


def test_web_window_is_used_except_for_existence_checks(tmp_path):
    jobs, reports, core = _setup(tmp_path, FakeRouter())
    _run(jobs, reports)
    pairs = dict(zip(core.search_adapter.queries, core.search_adapter.time_ranges))
    assert pairs["q1 exists"] is None and pairs["q1 support"] == "year"


# -- T7 library -------------------------------------------------------------------------------


def _item(type_, title, text, oid):
    return SimpleNamespace(type=type_, title=title, excerpt=text, object_id=oid, source_id=f"src_{oid}",
                           bundle_id="b1", provenance_origin="")


def test_empty_library_is_skipped_honestly(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, job = _run(jobs, reports)
    assert _report(reports, job)["phases"]["phase3"] == dr.SKIPPED_NO_EVIDENCE


def test_library_cites_originals_only_and_never_votes(tmp_path):
    items = [_item("SOURCE", "我的課程筆記", "筆記：Skool 的 Pro 方案每月 99 美元，我自己付過。", "seg1"),
             _item("CONCEPT", "Sai 寫的概念", "Skool 的 Pro 方案每月 99 美元", "con1")]
    read = FakeRead(_pages("Skool 的 Pro 方案每月 99 美元", ["a.example"]))
    jobs, reports, _ = _setup(tmp_path, FakeRouter(), read=read, library_items=items)
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    claim = next(c for c in rep["claims"] if c["text"].startswith("Skool"))
    assert claim["library_cite_ids"] == ["L1"]
    assert [s["segment_id"] for s in rep["library"]] == ["seg1"]  # the Concept is not a source
    # One web source plus the person's own note is still one independent source.
    assert claim["independent_sources"] == 1 and claim["verdict"] == dr.UNVERIFIED
    assert rep["phases"]["phase3"] == dr.COMPLETE


# -- T8 persistence, versions, mock label ---------------------------------------------------------


def test_report_persists_and_regenerating_adds_a_version(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, first = _run(jobs, reports)
    _, second = _run(jobs, reports)
    assert first["state"] == second["state"] == SUCCEEDED
    again = dr.DomainReports(SimpleNamespace(), jobs)  # a fresh process reads the same files
    assert [r["version"] for r in again.reports(DOMAIN.id)] == [2, 1]
    assert again.report(first["result"]["report_id"])["markdown"].startswith(f"# {DOMAIN.display_name}")


def test_article_sections_are_checked(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    assert rep["missing_sections"] == [] and rep["phases"]["phase5"] == dr.COMPLETE
    assert rep["markdown"].index("一句話答案") < rep["markdown"].index("查核用附錄")
    # Phase states are for checking a run: only in the appendix, never above the article.
    assert rep["markdown"].index("查核用附錄") < rep["markdown"].index("階段狀態")


def test_candidate_refs_become_names():
    names = {"p1.A.1": "動態定價", "p2.B.1": "需求預測"}
    out = dr.name_refs("p1.A.1 和 [p2.B.1] 不同；p1.C.9 不在清單；[S1] 不動。", names)
    assert out == "「動態定價」 和 「需求預測」 不同；p1.C.9 不在清單；[S1] 不動。"


def test_mock_answers_are_labelled(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter(mock=True))
    _, job = _run(jobs, reports)
    rep = _report(reports, job)
    assert rep["mock"] is True and rep["title"].startswith("MOCK") and "MOCK" in rep["markdown"]


def test_sai_proposes_the_question_when_none_is_given(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, job = _run(jobs, reports, question="")
    rep = _report(reports, job)
    assert rep["question"] == {"text": "Q2？", "origin": "SAI_PROPOSED", "options": ["Q1？", "Q2？", "Q3？"],
                               "reason": "代表性"}


# -- failure, restart, cancel, duplicates ---------------------------------------------------------


def test_restart_with_a_sent_step_is_ambiguous_and_retry_resumes_without_repeating(tmp_path):
    router = FakeRouter(crash_on=3)
    jobs, reports, _ = _setup(tmp_path, router)
    grant = jobs.grant(consent=_consent(reports))
    job = jobs.create(grant["id"])
    with pytest.raises(Crash):
        jobs.process(job["id"])
    assert jobs.get(job["id"])["state"] == RUNNING
    jobs.recover()
    stuck = jobs.get(job["id"])
    assert stuck["state"] == PARTIAL and "not resent" in stuck["reason"]
    assert jobs.process(job["id"])["state"] == PARTIAL  # never resent on its own
    router.crash_on = None
    before = len(router.calls)
    jobs.retry(job["id"])
    done = jobs.process(job["id"])
    assert done["state"] == SUCCEEDED
    p1_after = [c for c in router.calls[before:] if c["step"] == "phase1"]
    assert len(p1_after) == 4  # the two answered steps are not asked again


def test_cancel_while_running_stops_before_the_next_step(tmp_path):
    holder = {}
    router = FakeRouter(on_call=lambda n, step: n == 2 and holder["jobs"].cancel(holder["id"]))
    jobs, reports, _ = _setup(tmp_path, router)
    grant = jobs.grant(consent=_consent(reports))
    job = jobs.create(grant["id"])
    holder.update(jobs=jobs, id=job["id"])
    out = jobs.process(job["id"])
    assert out["state"] == CANCELLED and len(router.calls) == 2


def test_a_second_click_returns_the_same_job(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    g1 = jobs.grant(consent=_consent(reports))
    g2 = jobs.grant(consent=_consent(reports))
    first = jobs.create(g1["id"])
    assert jobs.create(g1["id"])["id"] == first["id"]
    assert jobs.create(g2["id"])["id"] == first["id"]  # the same Domain is still running
    assert first["state"] == PENDING


def test_token_budget_waits_instead_of_overspending(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    grant = jobs.grant(consent=_consent(reports))
    jobs._append(jobs.grants_file, {**grant, "max_tokens": 20_000})
    job = jobs.process(jobs.create(grant["id"])["id"])
    assert job["state"] == WAITING_APPROVAL and job["reason"].startswith("token_budget")


def test_cost_cap_needs_the_owners_price(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=_consent(reports), max_cost_usd=2.0)
    assert err.value.code == "price_required"


def test_other_workspace_cannot_read_reports(tmp_path):
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, job = _run(jobs, reports)
    other = LibraryJobs(LibraryReorg(Library("workspace.other", root=tmp_path / "knowledge",
                                             staging_root=tmp_path / "staging"), router=None))
    assert dr.DomainReports(SimpleNamespace(), other).report(job["result"]["report_id"]) is None


# -- phase 4 rules ----------------------------------------------------------------------------


@pytest.mark.parametrize("status,groups,expected", [
    ("TEXTUALLY_SUPPORTED_MULTI_GROUP", [], dr.SUPPORTED),
    ("TEXTUALLY_SUPPORTED_SINGLE_SOURCE", [], dr.UNVERIFIED),
    ("CONTESTED", [], dr.CONTESTED),
    ("DIFFERENT_PERIODS", [], dr.CONTESTED),
    ("TEXTUALLY_CHALLENGED", ["a"], dr.CONTESTED),
    ("TEXTUALLY_CHALLENGED", ["a", "b"], dr.REFUTED),
    ("QUOTE_MISMATCH", [], dr.UNVERIFIED),
])
def test_verdict_is_deterministic(status, groups, expected):
    assert dr.verdict({"status": status, "challenging_groups": groups}) == expected


# -- checker input -------------------------------------------------------------------------------


def test_passages_reach_evidence_deep_in_a_page_within_budget():
    filler = "\n".join(f"Navigation item {i} about cookies, newsletters and site menus." for i in range(400))
    evidence = "Skool community churn averaged 8 percent monthly across paid groups we studied."
    text = filler + "\n" + evidence + "\n" + filler
    got = dr.passages(text, dr.terms("Skool paid community monthly churn"))
    assert evidence in got  # sits far past the old 6,000-character head
    assert len(got) <= dr.PAGE_CHARS + 50


def test_short_page_is_sent_whole():
    text = "First paragraph with enough words to count here.\nSecond paragraph also long enough to keep."
    assert dr.passages(text, set()) == text


def test_public_job_row_shows_phase_states(tmp_path):
    # The Domain page reads progress from the job row; the checkpoint stays private.
    jobs, reports, _ = _setup(tmp_path, FakeRouter())
    _, job = _run(jobs, reports)
    assert job["phases"]["phase1"]["status"] == dr.COMPLETE
    assert set(job["phases"]) >= {"phase1", "phase2", "phase3", "phase4", "phase5"}
