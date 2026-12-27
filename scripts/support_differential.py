"""Compare the local support checks of the working tree with those of an older revision, pair by pair.

    python scripts/support_differential.py [--base REV] [--random N] [--stores N] [--seed S] [PAIRS ...]

The base is origin/main unless --base names another revision. The fixtures (tests/fixtures/support_pairs/*.yaml) and
the built-in perturbed pairs always run. PAIRS adds text
files with one `kind|gold|claim|quote` or `kind|gold|claim|quote|source` per line, gold E, C, N or ? and # for a
comment. `source` is the text the quote was cut from; each side reads the sentence around the quote with its own
sentence_around. Every pair also runs with claim and quote swapped. --random adds N made-up pairs, each a claim
against a quote cut from a source of three sentences (random_pairs); the first --stores of them (default 500) also run
through a claim store and as two sources. Every pair whose result differs from the base is printed with the reason. No
model, no network; the base comes from git.

A firm verdict is one no model can change: a local check failed and is not marked uncertain. A base verdict that became
uncertain is allowed: a model then reads the pair. The run fails on:

  new firm      the working tree is firm and the base was not;
  other firm    both are firm with different labels;
  stored        a claim store the base wrote reads firm in the working tree with another verdict than in the base
                (stored_rows), unless the quote is not in its source: a model's ENTAILED is no full support there;
  citation      the literal number check (understand_numbers.missing) lets through a number the base stopped, other than
                a 一 that may count nothing (一起, 一種) or begins a word (一直), or lets the first kind through beside a
                quote that holds a number the claim lacks and that counts no time and no people;
  guard         claim_guard reads the claim or the quote differently;
  sources       of the two texts, each the one sentence of a source of its own, the working tree counts a counter
                that no model called a contradiction (every listed pair is answered NEUTRAL), or its
                contradictions.to_ask leaves out a pair that the base tree listed or wrote by itself (ADR-137).
"""

from __future__ import annotations

import argparse
import collections
import importlib
import io
import itertools
import json
import random
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE = "origin/main"
FIXTURES = sorted((ROOT / "tests" / "fixtures" / "support_pairs").glob("*.yaml"))
RANK = {"CONTRADICTED": 0, "NEUTRAL": 1}
GOLD = {"ENTAILED": "E", "CONTRADICTED": "C", "NEUTRAL": "N"}
MAY_COUNT_NOTHING = ("一起", "一種", "一件", "一段", "一遍")
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
#: (kind, gold, claim, quote, source); source is "" when the pair names none.
Pair = tuple[str, str, str, str, str]


def base_modules(rev: str, folder: Path) -> tuple[Any, Any]:
    """(support, understand_numbers) as they are at `rev`, imported from a copy in `folder`."""
    package = folder / "support_at_base"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    for name in ("support", "understand_numbers"):
        shown = subprocess.run(
            ["git", "show", f"{rev}:sai/runtime/{name}.py"],
            cwd=ROOT,
            capture_output=True,
            check=True,
            creationflags=HIDDEN,
        )
        source = shown.stdout.decode("utf-8").replace(
            "from sai.runtime import understand_numbers as numbers",
            "from support_at_base import understand_numbers as numbers",
        )
        (package / f"{name}.py").write_text(source, encoding="utf-8")
    sys.path.insert(0, str(folder))
    support, numbers = (
        importlib.import_module(f"support_at_base.{name}") for name in ("support", "understand_numbers")
    )
    assert support.numbers is numbers, "the base support module did not load the base number module"
    return support, numbers


def base_tree(rev: str, folder: Path) -> Path:
    """The `sai` package as it is at `rev`, unpacked under `folder`."""
    packed = subprocess.run(
        ["git", "archive", "--format=zip", rev, "sai"], cwd=ROOT, capture_output=True, check=True, creationflags=HIDDEN
    )
    tree = folder / "tree_at_base"
    zipfile.ZipFile(io.BytesIO(packed.stdout)).extractall(tree)
    return tree


def firm_label(checks: list[dict[str, Any]]) -> str | None:
    labels = [c["label"] for c in checks if c.get("result") == "fail" and not c.get("uncertain")]
    return min(labels, key=RANK.__getitem__) if labels else None


def read_pairs(path: Path) -> list[Pair]:
    text = path.read_text(encoding="utf-8")
    if path.suffix in (".yaml", ".yml"):
        import yaml

        return [
            (p.get("kind") or "", GOLD[p["gold"]], p["claim"], p["quote"], p.get("text") or p.get("context") or "")
            for p in yaml.safe_load(text)["pairs"]
        ]
    rows = [line.split("|") for line in text.splitlines() if line.strip() and not line.startswith("#")]
    return [(row[0], row[1], row[2], row[3], row[4] if len(row) > 4 else "") for row in rows]


def perturbed() -> list[Pair]:
    """Pairs whose remainder differs by one small thing: determiner, measure word, subject, period, ordinal, or a
    word that holds a trigger character. Gold is the reading of a person, given only where the pair leaves no
    doubt. A pair of kind "same text", "question", "mixed marks" or "part of a sentence" names its source."""
    out: list[tuple[str, ...]] = []
    drinks = [("飲料", "糖"), ("咖啡", "糖"), ("湯", "鹽"), ("豆漿", "糖"), ("茶", "咖啡因")]
    heads = ["這款", "這杯", "這瓶", "該款", "本款", "此", "這", "那款", "有些", "某款"]
    for (who, what), (mine, theirs) in itertools.product(drinks, itertools.combinations(heads, 2)):
        out.append(("determiner", "N", f"{mine}{who}無{what}。", f"{theirs}{who}含{what}。"))
    for (who, what), head in itertools.product(drinks, heads[:7]):
        quote = f"{head}{who}含{what}"
        out.append(("same text", "C", f"{head}{who}無{what}。", f"{quote}。", f"{quote}。"))
        out.append(("no source", "C", f"{head}{who}無{what}。", f"{quote}。"))
        out.append(("question", "N", f"{head}{who}無{what}。", quote, f"{quote}？不，完全沒有加。"))
        out.append(("question", "N", f"{head}{who}無{what}。", quote, f"有人問：{quote}?"))
        out.append(("part of a sentence", "N", f"{head}{who}無{what}。", quote, f"去年{quote}。"))
        out.append(("extra word", "N", f"{head}{who}無{what}。", f"{head}{who}原本含{what}。"))
    for (claim, quote), mark in itertools.product(WHOLE, MIXED_MARKS):
        out.append(("mixed marks", "N", claim, quote, f"{quote}{mark}後面還有別的話。"))
    bodies = ["公司", "協會", "基金會", "組織", "機構"]
    owners = ["本", "該", "這家", "這個", "那家", "多家", ""]
    for body, (mine, theirs) in itertools.product(bodies, itertools.permutations(owners, 2)):
        out.append(("subject", "N", f"{mine}{body}是非營利組織。", f"{theirs}{body}是營利組織。"))
    for verb_a, verb_b in itertools.product(["使用", "採用", "用"], repeat=2):
        gold = "C" if verb_a == verb_b else "N"
        out.append(("recipe", gold, f"這份配方{verb_a}無鹽奶油。", f"這份配方{verb_b}加鹽奶油。"))
        out.append(("recipe", "N", f"配方{verb_a}無鹽奶油。", f"這份配方{verb_b}加鹽奶油。"))
    periods = [
        "in the third quarter",
        "in the second half of the year",
        "last quarter",
        "this quarter",
        "in the first half",
        "in the fourth quarter of 2024",
        "by the tenth of May",
        "in the fifth week",
        "in March",
    ]
    for period, (said, held) in itertools.product(periods, [(15, 12), (25, 10), (50, 40), (20, 30), (10, 25)]):
        out.append(("period", "C", f"Revenue rose {said}% {period}.", f"Revenue rose {held}% {period}."))
    words = [
        "第三季",
        "第一成長階段",
        "下半年",
        "成長期",
        "這十二成員",
        "第二成長曲線",
        "五成熟客",
        "三分之一地區",
        "成立五年後",
    ]
    for word, (said, held) in itertools.product(words, [(30, 40), (10, 20), (20, 50), (50, 30)]):
        out.append(("period zh", "C", f"{word}的出席率是 {said}%。", f"{word}的出席率是 {held}%。"))
    shares = [("half", 50), ("a quarter", 25), ("a fifth", 20), ("a tenth", 10)]
    for (share, value), other in itertools.product(shares, [30, 40]):
        out.append(("share", "?", f"{value}% of users renewed.", f"{other}% of users renewed, {share} of them in May."))
        out.append(("share", "C", f"{other}% of users renewed.", f"{value}% of users renewed, {share} of them in May."))
        out.append(("share", "E", f"{share.capitalize()} of users renewed.", f"{value}% of users renewed."))
        out.append(("share", "N", f"{share.capitalize()} of users renewed.", f"{value}% of staff renewed."))
    for claim, quote in [
        ("Sleep matters for recovery.", "Sleep matters most for recovery."),
        ("What matters is sleep.", "What matters most is sleep."),
        ("Price matters to buyers.", "Price matters most to buyers."),
        ("This tool helps when the file is large.", "This tool helps most when the file is large."),
        (
            "Taichung is the second city of Taiwan by population.",
            "Taichung is the second most populous city of Taiwan.",
        ),
        ("The firm raised prices in May.", "The firm most recently raised prices in May."),
        ("Drink enough water.", "Most importantly, drink enough water."),
        ("Rain falls in June.", "Rain falls most in June."),
        ("It is the third visited museum.", "It is the third most visited museum."),
        ("The tool is used by students.", "The tool is used most by students."),
        ("Paris is a visited city.", "Paris is a most visited city."),
        ("We like the red one.", "We like the red one most."),
    ]:
        out.append(("most", "E", claim, quote))
    nouns = ["爆炸", "槍擊", "併購", "訴訟", "通報", "外洩", "停電", "收購"]
    for noun, measure, count in itertools.product(nouns, "次筆場件宗樁例起案項回", ["兩", "3 ", "十二"]):
        for quote in (
            f"今年有{count}{measure}{noun}。",
            f"今年{noun}共{count}{measure}。",
            f"今年{noun}了{count}{measure}。",
            f"今年有{count}{noun}{measure}。",
        ):
            out.append(("count", "C", f"今年有一起{noun}。", quote))
    for claim, quote in [
        ("計畫一直接通過。", "計畫二通過。"),
        ("他高一起就住校。", "他高二就住校。"),
        ("方案一定價 300 元。", "方案二定價 300 元。"),
        ("表一致使誤解。", "表二致使誤解。"),
        ("週一定期開會。", "週二定期開會。"),
        ("組一直接進入。", "組二直接進入。"),
        ("選項一直接採用。", "第二個選項直接採用。"),
        ("選項一定價較高。", "第二個選項定價較高。"),
        ("表一致使誤解。", "第二張表致使誤解。"),
    ]:
        out.append(("label", "N", claim, quote))
    for claim, quote in [
        ("大家一起搬家。", "大家共同搬家。"),
        ("他一直住在台中。", "他始終住在台中。"),
        ("意見一致。", "意見相同。"),
        ("他一定會來。", "他肯定會來。"),
        ("成員一起成長。", "成員共同成長。"),
        ("他非常準時。", "他很準時。"),
        ("無論晴雨都開放。", "不論晴雨都開放。"),
        ("這次非改不可。", "這次一定要改。"),
        ("申請無須附照片。", "申請不必附照片。"),
    ]:
        out.append(("word", "E", claim, quote))
    return [(row[0], row[1], row[2], row[3], row[4] if len(row) > 4 else "") for row in out]


#: Claim and quote that are one statement of one thing, with and without one property.
WHOLE = [
    ("這款飲料無糖", "這款飲料含糖"),
    ("這杯咖啡無糖", "這杯咖啡有糖"),
    ("這杯咖啡有糖", "這杯咖啡無糖"),
    ("協會是非營利組織", "協會是營利組織"),
    ("本公司是營利組織", "本公司是非營利組織"),
    ("配方使用無鹽奶油", "配方使用加鹽奶油"),
]
#: Closing marks of which only one is a question mark, or which hold one after another mark.
MIXED_MARKS = ["！？", "!?", "?!", "？！", "。？", "！?", "…？"]
# fmt: off
_ZH = [
    "這款", "這杯", "本公司", "該公司", "協會", "飲料", "咖啡", "無糖", "含糖", "有糖", "加糖", "不含糖", "沒有糖", "無鹽奶油", "加鹽奶油", "無", "有", "含",
    "非", "非營利組織", "營利組織", "是", "不是", "並非", "配方", "使用", "一起", "一直", "一定", "一些", "一致", "一起事故", "兩起事故", "3件事故", "兩次爆炸",
    "第三季", "兩成", "五分之一", "20%", "30%", "成員", "續約", "合約", "約", "大約", "大多數", "多數", "大部分", "會員", "可能", "如果", "除非", "，",
    "，", "每週", "3次", "12小時", "24小時", "增加", "減少", "至少", "別", "非得", "非常", "無論", "不", "的", "嗎", "週一起", "方案一直接", "方案二",
    "而不是",
]
_EN = [
    "a fifth of", "half of", "20% of", "30% of", "a quarter of", "the second half of", "most", "the majority of",
    "at most", "users", "staff", "renewed", "did not", "left", "early", "in the third quarter", "Of 500 users,",
    "20%", "30%", "nearly", "about", "probably", "without notice", "if", ",", "more than", "12 hours", "24 hours",
    "not", "the", "matters", "increased", "decreased", "rather than",
]
# fmt: on
_MARKS = ["？", "?", "。", "！", "!", "；", "\n", "？？", "", "。 ", "」", "?」", *MIXED_MARKS]


def random_pairs(count: int, seed: int) -> list[Pair]:
    """`count` different pairs: a claim, and a quote cut from a source of three sentences that each end with one of
    _MARKS. One in four is built from the statements of WHOLE, the others from loose words. The quote is one of the
    sentences, sometimes only a part of it and sometimes with the character after it."""
    rnd = random.Random(seed)
    whole = [text for pair in WHOLE for text in pair]

    def words(vocabulary: list[str], joint: str) -> str:
        return joint.join(rnd.choice(vocabulary) for _ in range(rnd.randint(1, 6)))

    out: dict[Pair, None] = {}
    while len(out) < count:
        kind = rnd.randrange(12)
        if kind < 3:
            claim, parts = rnd.choice(whole), [rnd.choice(whole) for _ in range(3)]
        elif kind < 9:
            claim, parts = words(_ZH, ""), [words(_ZH, "") for _ in range(3)]
        else:
            claim, parts = words(_EN, " "), [words(_EN, " ") for _ in range(3)]
        source = "".join(part + rnd.choice(_MARKS) for part in parts)
        quote = rnd.choice(parts)
        if len(quote) > 4 and rnd.random() < 0.3:
            first = rnd.randrange(len(quote) - 3)
            quote = quote[first : rnd.randrange(first + 3, len(quote) + 1)]
        if rnd.random() < 0.2:
            at = source.find(quote)
            quote = source[at : at + len(quote) + 1]
        if quote.strip():
            out["random", "?", claim, quote, source] = None
    return list(out)


def _library(folder: Path, texts: dict[str, str]) -> Any:
    """A library of `texts` by source id, all in one region, for the claim store of the `sai` on sys.path."""
    from sai.knowledge.primary_region import RegionIndex

    class Library:
        workspace_id = "workspace.local-default"
        file = folder / "library" / "shelves.jsonl"

        def region_index(self, shelves: Any = None) -> Any:
            return RegionIndex(source_ids=tuple(texts), names={"r": "r"}, primary=dict.fromkeys(texts, "r"))

        def _text(self, source_id: str) -> str:
            return texts[source_id]

        def headed(self, source_id: str) -> Any:
            from sai.runtime.source_passage import headed_markdown

            return headed_markdown(texts[source_id])

    return Library()


def source_rows(pairs: list[list[str]]) -> list[dict[str, Any]]:
    """What the source-against-source pass of the `sai` on sys.path does with each pair of texts, each the one sentence
    of its own source in one region: the pairs to_ask lists, and the counter rows there are once every pair still listed
    has got the answer NEUTRAL. The base tree also writes a literal difference by itself (record_local)."""
    from sai.knowledge import contradictions
    from sai.knowledge.claims import ClaimStore, EvidenceRef
    from sai.runtime import support

    out: list[dict[str, Any]] = []
    for texts in pairs:
        with tempfile.TemporaryDirectory() as folder:
            by_id = {f"s{n}": text for n, text in enumerate(texts)}
            library = _library(Path(folder), by_id)
            store = ClaimStore.for_library(library)
            for sid, text in by_id.items():
                claim = text.rstrip("。.")
                context = support.sentence_around(text, claim)
                ref = EvidenceRef(source_id=sid, quote=claim, independence_key=sid, context=context, origin="essence")
                store.propose(claim, [ref], [{"label": "SUPPORTED", "basis": "differential"}])
            listed = sorted([row["text"], row["citations"][0]["quote"]] for row in contradictions.to_ask(store, "r"))
            if hasattr(contradictions, "record_local"):
                contradictions.record_local(library)
            write = contradictions.writer(store, library)
            for row in contradictions.to_ask(store, "r"):
                write(row, "NEUTRAL", "differential/model")
            rows = sorted([c.text, k.ref.quote, k.support_label, k.counted] for c in store.list() for k in c.counter)
            out.append({"listed": listed, "rows": rows})
    return out


def stored_rows(cases: list[list[str]], folder: Path, phase: str) -> list[dict[str, Any]]:
    """One claim store per (claim, quote, source) of `cases` under `folder`, with the `sai` on sys.path. Phase "write"
    stores the claim with the quote and the sentence around it in the source. Phase "read" opens the store that is
    there and gives the evidence rows as read, how many the region check would send to a model, and the rows after a
    model has answered ENTAILED on each: a row that is not ENTAILED then holds a firm local verdict."""
    from sai.knowledge.claims import ClaimStore, EvidenceRef
    from sai.runtime import support

    out: list[dict[str, Any]] = []
    for n, (claim, quote, source) in enumerate(cases):
        store = ClaimStore.for_library(_library(folder / str(n), {"s0": source}))
        if phase == "write":
            context = support.sentence_around(source, quote) if source else None
            ref = EvidenceRef(source_id="s0", quote=quote, independence_key="s0", context=context, origin="essence")
            store.propose(claim, [ref], [{"label": "SUPPORTED", "basis": "differential"}])
            continue

        before = [k for c in store.list() for k in (*c.support, *c.counter)]
        listed = len(store.to_check("r"))
        for k in before:
            store.set_support(k.id, "ENTAILED", "differential/model", support.SUPPORT_VERSION)
        after = [k for c in store.list() for k in (*c.support, *c.counter)]
        read, answered = ([[k.support_label, k.counted] for k in ks] for ks in (before, after))
        out.append({"read": read, "listed": listed, "answered": answered})
    return out


def _ask(tree: Path, mode: str, asked: Path, *more: str) -> Any:
    """Starts this script for the `sai` under `tree`; `mode` is "sources", "write" or "read"."""
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--rows-of", str(tree), "--mode", mode, str(asked), *more],
        stdout=subprocess.PIPE,
        creationflags=HIDDEN,
    )


def _answers(runs: list[Any], size: int) -> list[Any]:
    answers = [json.loads(run.communicate()[0].decode("utf-8")) for run in runs]
    assert all(run.returncode == 0 for run in runs) and all(len(a) == size for a in answers)
    return answers


def sources(pairs: list[Pair], trees: tuple[Path, Path]) -> dict[tuple[str, str], tuple[Any, Any]]:
    """{(a, b): (base result, head result)} of source_rows, for each two texts of `pairs` in one order. Each tree
    answers in a process of its own, because both are the package `sai`."""
    texts = sorted({tuple(sorted((claim, quote))) for _kind, _gold, claim, quote, _source in pairs if claim != quote})
    with tempfile.TemporaryDirectory() as folder:
        asked = Path(folder) / "pairs.json"
        asked.write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
        answers = _answers([_ask(tree, "sources", asked) for tree in trees], len(texts))
    return {(a, b): (was, now) for (a, b), was, now in zip(texts, *answers)}


def stored(pairs: list[Pair], trees: tuple[Path, Path]) -> dict[tuple[str, str, str], tuple[Any, Any]]:
    """{(claim, quote, source): (base result, head result)} of stored_rows in phase "read". The base tree writes every
    store, twice, and each tree reads one of the two copies, because reading it with a model answer rewrites it."""
    cases = list(dict.fromkeys((claim, quote, source) for _kind, _gold, claim, quote, source in pairs))
    with tempfile.TemporaryDirectory() as folder:
        asked = Path(folder) / "cases.json"
        asked.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
        copies = [str(Path(folder) / name) for name in ("read_by_base", "read_by_head")]
        _answers([_ask(trees[0], "write", asked, copy) for copy in copies], 0)
        answers = _answers([_ask(tree, "read", asked, copy) for tree, copy in zip(trees, copies)], len(cases))
    return dict(zip(cases, zip(*answers)))


def same_or_asked(was: dict[str, Any], now: dict[str, Any]) -> bool:
    """True when the working tree asks a model about every pair the base listed or wrote, and counts none by itself."""
    known = [*was["listed"], *(row[:2] for row in was["rows"])]
    return all(pair in now["listed"] for pair in known) and all(row[3] != "counter" for row in now["rows"])


def firm_row(result: dict[str, Any]) -> list[Any]:
    """The rows of a stored_rows result that hold a firm local verdict: as read, and after the model's ENTAILED."""
    firm = [n for n, row in enumerate(result["answered"]) if row[0] != "ENTAILED"]
    return [[result["read"][n], result["answered"][n]] for n in firm]


def closed_by(checks: list[dict[str, Any]]) -> str:
    """The firm failures of a result, in words: which rule closed the pair to a model."""
    return "; ".join(
        f"{c['check']} {c['label']} ({c['detail']})"
        for c in checks
        if c.get("result") == "fail" and not c.get("uncertain")
    )


def citation_fault(opened: list[str], claim: str, quote: str, numbers: Any) -> bool:
    """True when the literal check lets through more than a 一 that begins a word (一直), or that may count nothing (一起,
    一種) beside a quote with no count of its own."""
    counts = [s for s in opened if not re.match("一[直定些致]", s)]
    mine = {v for span in numbers.tokens(claim) for v, _after in numbers._values(span)}
    said = re.sub("[幾數多餘十百千萬]+個?(?:[年月日天週周季秒晚夜代歲位名人]|分鐘|小時|星期|禮拜|世紀)", " ", quote)
    others = [v for span in numbers.tokens(said) for v, after in numbers._values(span) if after not in set("年月日")]
    return bool(counts) and (any(s[:2] not in MAY_COUNT_NOTHING for s in counts) or any(v not in mine for v in others))


def compare(
    pairs: list[Pair],
    base: tuple[Any, Any],
    head: tuple[Any, Any],
    between: dict[tuple[str, str], tuple[Any, Any]],
    kept: dict[tuple[str, str, str], tuple[Any, Any]],
) -> tuple[list[str], dict[str, int]]:
    rows: list[str] = []
    seen = collections.Counter({"pairs": 0, "base firm": 0, "head firm": 0, "became uncertain": 0})
    faults = dict.fromkeys(("new firm", "other firm", "stored", "citation", "guard", "sources"), 0)
    assert base[0] is not head[0] and base[1] is not head[1]
    for kind, gold, claim, quote, source in dict.fromkeys(pairs):
        context = [side.sentence_around(source, quote) if source else None for side in (base[0], head[0])]
        was = base[0].local_checks(claim, quote, context[0])
        now = head[0].local_checks(claim, quote, context[1])
        before, after = firm_label(was), firm_label(now)
        found, why = [], []
        if before != after:
            why.append(f"left to a model, closed before by {closed_by(was)}" if not after else closed_by(now))
        if after and after != before:
            found.append("other firm" if before else "new firm")
        in_store = kept.get((claim, quote, source))
        if in_store and in_store[0] != in_store[1]:
            why.append(f"store: {json.dumps(in_store[0])} -> {json.dumps(in_store[1])}")
            if head[0].sentence_around(source, quote) is None:
                why.append("the quote is not in its source")
            elif firm_row(in_store[1]) not in ([], firm_row(in_store[0])):
                found.append("stored")
        stopped = [side.missing(claim, quote) for side in (base[1], head[1])]
        if stopped[0] != stopped[1]:
            opened = [s for s in stopped[0] if s not in stopped[1]]
            why.append(f"citation: missing {stopped[0]} -> {stopped[1]}")
            seen["citation opened" if opened else "citation stopped"] += 1
            if citation_fault(opened, claim, quote, head[1]):
                found.append("citation")
        if any(base[0].claim_guard(text) != head[0].claim_guard(text) for text in (claim, quote)):
            found.append("guard")
        if (claim, quote) in between:
            left, right = between[claim, quote]
            if left != right:
                why.append(f"as two sources: listed {len(left['listed'])} -> {len(right['listed'])}")
            if not same_or_asked(left, right):
                found.append("sources")
        seen["pairs"] += 1
        seen["base firm"] += bool(before)
        seen["head firm"] += bool(after)
        seen["became uncertain"] += bool(before and not after)
        for fault in found:
            faults[fault] += 1
        if not found and not why:
            continue
        mark = "FAIL " + ", ".join(found) if found else "changed"
        rows.append(f"{mark} | {kind} | {gold} | {claim} | {quote} | {source!r} | {' | '.join(why)}")
    counts = {**seen, "source pairs": len(between), "stores": len(kept), **faults}
    return rows, {**counts, "violations": sum(faults.values())}


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--random", type=int, default=0, help="add this many made-up pairs")
    parser.add_argument("--stores", type=int, default=500, help="made-up pairs that also run through the stores")
    parser.add_argument("--seed", type=int, default=231)
    parser.add_argument(
        "--rows-of", type=Path, help="print source_rows or stored_rows of PAIRS (JSON) for the sai in this folder"
    )
    parser.add_argument("--mode", choices=("sources", "write", "read"), default="sources")
    parser.add_argument("pairs", nargs="*", type=Path)
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if args.rows_of:
        sys.path.insert(0, str(args.rows_of))
        import sai

        assert Path(sai.__file__).resolve().parent.parent == args.rows_of.resolve(), sai.__file__
        asked = json.loads(args.pairs[0].read_text(encoding="utf-8"))
        got = source_rows(asked) if args.mode == "sources" else stored_rows(asked, args.pairs[1], args.mode)
        print(json.dumps(got, ensure_ascii=False))
        return 0
    listed = [p for path in (*FIXTURES, *args.pairs) for p in read_pairs(path)] + perturbed()
    pairs = listed + [
        (kind, gold if gold == "C" else "?", quote, claim, claim if source == quote else "")
        for kind, gold, claim, quote, source in listed
    ]
    from sai.runtime import support, understand_numbers

    with tempfile.TemporaryDirectory() as folder:
        trees = (base_tree(args.base, Path(folder)), ROOT)
        made_up = random_pairs(args.random, args.seed)
        some = made_up[: args.stores]
        between, kept = sources(listed + some, trees), stored(pairs + some, trees)
        pairs += made_up
        rows, counts = compare(
            pairs, base_modules(args.base, Path(folder)), (support, understand_numbers), between, kept
        )
    print("\n".join(rows))
    print(f"\nbase {args.base}: " + ", ".join(f"{name} {count}" for name, count in counts.items()))
    return 1 if counts["violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
