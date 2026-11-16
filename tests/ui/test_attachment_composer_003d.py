"""RUNTIME-CHAT-003D — composer attachments: static UI contracts.

Behaviour of the pure state machine (limits, per-chip retry, send gating,
failure classification) is proven by ui/scripts/check-attachments.mjs, run
here; the rest are source-level contracts that must not regress silently.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sai.attachments.extract import REASONS

REPO = Path(__file__).resolve().parents[2]
UI = REPO / "ui"
HOME = UI / "src" / "features" / "home"
ATT = HOME / "attachments"
# RESEARCH-UI-V4-001: sticky chat composer moved; attachment paste/gating live there.
CHAT_COMPOSER = UI / "src" / "features" / "sai-home" / "chat" / "ChatComposer.tsx"


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _flat(d: dict, prefix: str = "") -> set[str]:
    out: set[str] = set()
    for k, v in d.items():
        out |= _flat(v, f"{prefix}{k}.") if isinstance(v, dict) else {prefix + k}
    return out


def _home(lang: str) -> dict:
    return json.loads(_src(UI / "src" / "locales" / lang / "home.json"))


def test_locale_parity_for_attachments_and_citations():
    zh, en = _home("zh-TW"), _home("en")
    for section in ("attachments", "citation"):
        assert _flat(zh[section]) == _flat(en[section]), section


def test_every_static_key_used_by_the_code_exists():
    keys = _flat(_home("zh-TW"))
    used: set[str] = set()
    for f in [*ATT.glob("*.tsx"), CHAT_COMPOSER, HOME / "CitationMark.tsx", HOME / "useConversation.ts"]:
        used |= set(re.findall(r"t\(\s*'((?:attachments|citation)\.[A-Za-z_.]+)'", _src(f)))
    assert used, "no keys found — the scan is broken"
    assert used <= keys, sorted(used - keys)


def test_dynamic_keys_cover_every_code():
    a = _home("zh-TW")["attachments"]
    model = _src(ATT / "model.ts")
    for family in ("text", "pdf", "image"):
        assert family in a["kind"]
    # frontend admission codes
    for code in re.findall(r"reject\('([a-z_]+)'\)", model) + ["too_large_text", "too_large_pdf", "too_large_image"]:
        assert code in a["error"], code
    # every backend attachment error code
    backend = set()
    for py in (REPO / "sai" / "attachments").glob("*.py"):
        backend |= set(re.findall(r'AttachmentError\(\d+, "([a-z_]+)"', _src(py)))
    assert backend and backend <= set(a["error"]), sorted(backend - set(a["error"]))
    # every read failure reason, incl. the two 003D consent codes
    assert {"VISION_CONSENT_REQUIRED", "VISION_ROUTE_CHANGED"} <= set(REASONS)
    assert set(REASONS) <= set(a["reason"]), sorted(set(REASONS) - set(a["reason"]))


def test_representation_labels_match_the_runtime():
    zh = _home("zh-TW")["citation"]["rep"]
    assert zh == {"ocr": "模型文字辨識", "vision_description": "模型視覺解析"}


def test_files_never_become_base64_or_persisted_bytes():
    code = "\n".join(_src(f) for f in ATT.glob("*.ts*")) + _src(CHAT_COMPOSER)
    for banned in ("readAsDataURL", "btoa(", "FileReader", "data:image"):
        assert banned not in code, banned
    # the only thing kept in localStorage is the per-route approval
    # M7: the key may be wrapped by modeKey() so sandbox and real consent never mix.
    assert re.findall(r"localStorage\.setItem\((?:modeKey\()?(\w+)", code) == ["CONSENT_KEY"]


def test_thumbnails_come_only_from_the_server_preview():
    hook = _src(ATT / "useAttachments.tsx")
    calls = re.findall(r"URL\.createObjectURL\((\w+)\)", hook)
    assert calls == ["blob"]
    assert "runtimeAttachmentPreview(receipt.attachment_id" in hook


def test_paste_takes_files_only():
    comp = _src(CHAT_COMPOSER)
    body = comp[comp.index("const onPaste"):comp.index("const dropHandlers")]
    # text paste falls through: preventDefault only after the no-files return
    assert body.index("if (!att || disabled || !files.length) return") < body.index("e.preventDefault()")


def test_send_gating_and_double_submit_guard():
    comp = _src(CHAT_COMPOSER)
    assert "!att?.busy" in comp and "att?.ids.length" in comp
    home = _src(HOME / "useConversation.ts")  # V4-M1: logic moved into the hook
    assert "inFlight.current) return" in home and "inFlight.current = false" in home
    # ambiguous failures reconcile; they never call runtimeChat again by themselves
    catch = home[home.index("} catch (err) {"):home.index("inFlight.current = false")]
    assert "runtimeChat" not in catch and "reconcileRef.current()" in catch


def test_remove_deletes_only_unsent_uploads():
    hook = _src(ATT / "useAttachments.tsx")
    body = hook[hook.index("const remove = useCallback"):hook.index("const reattach")]
    assert "chip.receipt?.state === 'UPLOADED'" in body
    assert "if (fresh.state === 'UPLOADED') await runtimeDeleteAttachment" in body
    assert "err instanceof RuntimeHttpError) break" in body  # HTTP answer = settled; only drops retry


def test_unknown_citation_markers_are_plain_text_and_links_are_http_only():
    md = _src(HOME / "MarkdownMessage.tsx")
    assert "citation ? <CitationMark" in md
    cite = _src(HOME / "CitationMark.tsx")
    assert "/^(https?:)/i.test(url)" in cite
    # dialog a11y: focus in, Esc returns focus to the mark, Tab contained
    assert "panelRef.current?.focus()" in cite and "close(true)" in cite and "e.key !== 'Tab'" in cite


def test_reduced_motion_and_mobile_rules_exist():
    css = _src(ATT / "attachments.css")
    assert "prefers-reduced-motion: reduce" in css and "max-width: 520px" in css


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.skipif(not (UI / "node_modules" / "typescript" / "package.json").is_file(),
                    reason="ui/node_modules has no typescript (fresh worktree: link or install ui/node_modules)")
def test_state_machine_checks_pass():
    out = subprocess.run(["node", "scripts/check-attachments.mjs"], cwd=UI, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "attachment composer checks passed" in out.stdout


def test_reattach_hides_only_when_the_runtime_says_gone():
    # a dropped connection is not expiry: the action stays (found in the 003D browser smoke)
    assert "=== 'gone') setGone" in _src(ATT / "MessageAttachments.tsx")
    hook = _src(ATT / "useAttachments.tsx")
    body = hook[hook.index("const reattach = useCallback"):hook.index("const markSent")]
    assert "err instanceof RuntimeHttpError) break" in body and "return 'retry'" in body


def test_reconcile_uses_the_runtime_turn_not_text_matching():
    # RUNTIME-DURABILITY-001: the send's own client_turn_id decides, not "same text, recent"
    home = _src(HOME / "useConversation.ts")  # V4-M1: logic moved into the hook
    body = home[home.index("const reconcile = useCallback"):home.index("reconcileRef.current = () => void reconcile()")]
    assert "runtimeTurn(sent.key, sent.threadId)" in body and "m.content === sent.text" not in body
    assert "client_turn_id: sent.key" in home and "pendingSend(lastSend.current" in home
