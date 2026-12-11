"""UI-I18N-001: localization foundation contracts (filesystem + pure helpers)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from sai.paths import get_sai_root

ROOT = get_sai_root()
UI = ROOT / "ui" / "src"
LOCALES = UI / "locales"
I18N = UI / "i18n"
PKG = ROOT / "ui" / "package.json"
APP = UI / "App.tsx"
MAIN = UI / "main.tsx"
BUNDLE_YAML = ROOT / "ui" / "fixtures" / "knowledge_universe_v01.yaml"


SUPPORTED = ("zh-TW", "en")
NAMESPACES = (
    "common",
    "home",
    "saiShell",
    "saiChat",
    "saiSetup",
    "saiHighlight",
    "saiKnowledge",
    "saiSelf",
    "saiWorkspace",
    "docs",
)


def detect_initial_locale(stored: str | None, browser_langs: list[str]) -> str:
    """Mirror of ui/src/i18n/locales.ts detectInitialLocale."""
    if stored in SUPPORTED:
        return stored
    for raw in browser_langs:
        lang = (raw or "").strip()
        if not lang:
            continue
        if lang in SUPPORTED:
            return lang
        lower = lang.lower()
        if lower.startswith("zh"):
            return "zh-TW"
        if lower.startswith("en"):
            return "en"
    return "zh-TW"


def test_locale_files_exist_for_supported_only():
    assert (LOCALES / "zh-TW").is_dir()
    assert (LOCALES / "en").is_dir()
    for lang in ("ja", "ko", "es"):
        assert not (LOCALES / lang).exists()
    for loc in SUPPORTED:
        for ns in NAMESPACES:
            path = LOCALES / loc / f"{ns}.json"
            assert path.is_file(), path
            data = json.loads(path.read_text(encoding="utf-8"))
            assert isinstance(data, dict)
            assert data, f"empty namespace {path}"


PLURAL = re.compile(r"_(zero|one|two|few|many|other)$")


def _keys(node: dict, prefix: str = "") -> set[str]:
    out: set[str] = set()
    for k, v in node.items():
        out |= _keys(v, f"{prefix}{k}.") if isinstance(v, dict) else {PLURAL.sub("", prefix + k)}
    return out


def test_zh_tw_has_every_key_en_has():
    """i18n/index.ts falls back to the bundled zh-TW and never loads English for a zh-TW start; this keeps that safe."""
    for ns in NAMESPACES:
        zh = _keys(json.loads((LOCALES / "zh-TW" / f"{ns}.json").read_text(encoding="utf-8")))
        en = _keys(json.loads((LOCALES / "en" / f"{ns}.json").read_text(encoding="utf-8")))
        assert en <= zh, f"{ns}: missing in zh-TW: {sorted(en - zh)[:5]}"


def test_zh_tw_and_en_translations_load_core_keys():
    zh = json.loads((LOCALES / "zh-TW" / "common.json").read_text(encoding="utf-8"))
    en = json.loads((LOCALES / "en" / "common.json").read_text(encoding="utf-8"))
    assert zh["nav"]["know"] == "知識"
    assert en["nav"]["know"] == "KNOW"
    assert zh["status"]["VERIFIED"] == "已驗證"
    assert en["status"]["VERIFIED"] == "Verified"
    assert zh["status"]["MOCK"] == "模擬資料"


def test_locale_switcher_and_i18n_wired():
    pkg = json.loads(PKG.read_text(encoding="utf-8"))
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    assert "i18next" in deps
    assert "react-i18next" in deps
    main = MAIN.read_text(encoding="utf-8")
    assert "I18nextProvider" in main
    assert "./i18n" in main
    settings = (UI / "features" / "sai-home" / "settings" / "SettingsView.tsx").read_text(encoding="utf-8")
    assert "LanguageSwitcher" in settings
    assert "useTranslation" in settings


def test_persistence_key_and_detect_order():
    src = (I18N / "locales.ts").read_text(encoding="utf-8")
    assert 'sai.ui.locale' in src
    assert "zh-TW" in src
    assert detect_initial_locale("en", ["zh-TW"]) == "en"
    assert detect_initial_locale(None, ["fr-FR", "en-US"]) == "en"
    assert detect_initial_locale(None, ["zh-CN"]) == "zh-TW"
    assert detect_initial_locale(None, ["ja-JP"]) == "zh-TW"
    assert detect_initial_locale("ja", ["en"]) == "en"
    assert detect_initial_locale(None, []) == "zh-TW"


def test_status_machine_value_unchanged_human_label_localized():
    zh = json.loads((LOCALES / "zh-TW" / "common.json").read_text(encoding="utf-8"))
    assert "VERIFIED" in zh["status"]
    assert "PARTIAL" in zh["status"]
    assert "NOT_IMPLEMENTED" in zh["status"]
    assert zh["status"]["VERIFIED"] != "VERIFIED"
    badge = (UI / "features" / "docs" / "components" / "StatusBadge.tsx").read_text(encoding="utf-8")
    assert "data-status={key}" in badge
    assert "formatStatus" in badge


def test_canonical_knowledge_yaml_unchanged_english():
    text = BUNDLE_YAML.read_text(encoding="utf-8")
    assert "canonical_name: Scarcity" in text
    assert "canonical_name: Loss Aversion" in text
    assert "損失規避" not in text
    assert "稀缺性" not in text


def test_lazy_routes_preserved():
    app = APP.read_text(encoding="utf-8")
    assert "lazy(() =>" in app
    assert "SaiWorkspace" in app and "SaiHomeNext" not in app
    assert "LegacyNextRedirect" in app
    assert "DocsRoutes" not in app
    assert "KnowledgeUniverseApp" not in app
    assert "/knowledge" not in app


def test_no_multilingual_fields_in_python_knowledge_models():
    models = (ROOT / "sai" / "knowledge" / "models.py").read_text(encoding="utf-8")
    assert "canonical_name" in models
    assert re.search(r"\bname_zh\s*:", models) is None
    assert re.search(r"\bname_en\s*:", models) is None
    assert re.search(r"\blabel_zh\s*:", models) is None


