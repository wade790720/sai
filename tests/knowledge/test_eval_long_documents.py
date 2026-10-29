"""LIB-IDEAL-003: the long-document coverage scorer. No model, no network."""

from __future__ import annotations

import yaml

from scripts import eval_long_documents as ev


def _claim(cid, text, **kw):
    return {"id": cid, "text": text, "citations": [{"quote": text, "page": None}], "label": "SUPPORTED",
            "flags": kw.get("flags", []), "contradicted_by": kw.get("contradicted_by", []),
            "because": kw.get("because", []), "conditions": []}


def test_score_counts_coverage_flags_contradictions_and_arguments():
    gold = yaml.safe_load((ev.FIXTURES / "gold.yaml").read_text(encoding="utf-8"))["documents"]["L001"]
    result = {"concepts": [{"id": "w0.k1", "name": "Cold brew", "definition": "", "citations": [], "label": "SUPPORTED"}],
              "claims": [
                  _claim("w0.c1", "The trial steeps coffee for 18 hours at 6 °C.", contradicted_by=["w2.c1"]),
                  _claim("w2.c1", "The trial steeps coffee for 12 hours.", contradicted_by=["w0.c1"]),
                  _claim("w0.c2", "Cold brew keeps for five days."),
                  _claim("w1.c1", "Cold brew may taste less bitter.", flags=["hedged"]),
                  _claim("w1.c2", "Water harder than 120 ppm lowers extraction."),  # the condition mark is missing
                  _claim("w2.c2", "Switch to cold brew every summer.", because=["w0.c2"]),
              ]}
    s = ev.score(gold, result)
    assert s["claims_missed"] == ["grind_size", "mara"]
    assert s["concepts_missed"] == ["grind"]
    assert (s["flags_expected"], s["flags_caught"]) == (3, 1)
    assert "hard_water:conditional" in s["flags_missed"]
    assert (s["contradictions_expected"], s["contradictions_caught"]) == (1, 1)
    assert (s["because_expected"], s["because_caught"]) == (2, 1)


def test_benchmark_documents_are_skipped_when_absent(tmp_path):
    gold = yaml.safe_load((ev.FIXTURES / "gold.yaml").read_text(encoding="utf-8"))
    docs = ev.documents(gold, tmp_path / "missing.py", tmp_path / "missing.yaml")
    assert list(docs) == ["L001"]
