"""UI-I18N-001 — localization foundation contracts (filesystem + pure helpers)."""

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
NAMESPACES = ("common", "knowledge", "architecture", "docs", "knowledgeEntities")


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


def display_knowledge_name(overlay: dict, entity_id: str, canonical: str) -> str:
    """Mirror of presentation overlay fallback."""
    localized = overlay.get(entity_id)
    if not localized or str(localized).startswith("_"):
        return canonical
    return str(localized)


def test_locale_files_exist_for_supported_only():
    assert (LOCALES / "zh-TW").is_dir()
    assert (LOCALES / "en").is_dir()
    # No fake empty ja/ko/es directories
    for lang in ("ja", "ko", "es"):
        assert not (LOCALES / lang).exists()
    for loc in SUPPORTED:
        for ns in NAMESPACES:
            path = LOCALES / loc / f"{ns}.json"
            assert path.is_file(), path
            data = json.loads(path.read_text(encoding="utf-8"))
            assert isinstance(data, dict)
            assert data, f"empty namespace {path}"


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
    settings = (UI / "features" / "settings" / "ProviderKeysPage.tsx").read_text(encoding="utf-8")
    assert "LanguageSwitcher" in settings
    assert "useTranslation" in settings
    hud = (UI / "features" / "system" / "SystemHUD.tsx").read_text(encoding="utf-8")
    assert "LanguageSwitcher" not in hud
    # No inline language ternaries for Knowledge labels in HUD
    assert 'language === "zh"' not in hud


def test_persistence_key_and_detect_order():
    src = (I18N / "locales.ts").read_text(encoding="utf-8")
    assert 'sai.ui.locale' in src
    assert "zh-TW" in src
    assert detect_initial_locale("en", ["zh-TW"]) == "en"
    assert detect_initial_locale(None, ["fr-FR", "en-US"]) == "en"
    assert detect_initial_locale(None, ["zh-CN"]) == "zh-TW"
    assert detect_initial_locale(None, ["ja-JP"]) == "zh-TW"  # prototype default
    assert detect_initial_locale("ja", ["en"]) == "en"  # unsupported stored → browser
    assert detect_initial_locale(None, []) == "zh-TW"


def test_status_machine_value_unchanged_human_label_localized():
    zh = json.loads((LOCALES / "zh-TW" / "common.json").read_text(encoding="utf-8"))
    # Machine enum strings remain keys
    assert "VERIFIED" in zh["status"]
    assert "PARTIAL" in zh["status"]
    assert "NOT_IMPLEMENTED" in zh["status"]
    # Human labels differ
    assert zh["status"]["VERIFIED"] != "VERIFIED"
    badge = (UI / "features" / "docs" / "components" / "StatusBadge.tsx").read_text(encoding="utf-8")
    assert "data-status={key}" in badge
    assert "formatStatus" in badge


def test_knowledge_overlay_by_stable_id():
    zh = json.loads((LOCALES / "zh-TW" / "knowledgeEntities.json").read_text(encoding="utf-8"))
    en = json.loads((LOCALES / "en" / "knowledgeEntities.json").read_text(encoding="utf-8"))
    assert zh["concept.scarcity"] == "稀缺性"
    assert zh["concept.loss_aversion"] == "損失規避"
    assert zh["domain.marketing"] == "行銷"
    assert en["concept.scarcity"] == "Scarcity"
    assert display_knowledge_name(zh, "concept.scarcity", "Scarcity") == "稀缺性"
    assert display_knowledge_name(zh, "concept.unknown_future", "Future Concept") == "Future Concept"


def test_canonical_knowledge_yaml_unchanged_english():
    text = BUNDLE_YAML.read_text(encoding="utf-8")
    assert "canonical_name: Scarcity" in text
    assert "canonical_name: Loss Aversion" in text
    assert "損失規避" not in text
    assert "稀缺性" not in text


def test_relation_enum_keys_remain_canonical():
    zh = json.loads((LOCALES / "zh-TW" / "knowledge.json").read_text(encoding="utf-8"))
    rel = zh["relationTypes"]
    assert "RELATED_TO" in rel
    assert "ANALOGOUS_TO" in rel
    assert rel["RELATED_TO"] == "相關"
    assert rel["CHALLENGES"] == "反駁"
    fmt = (I18N / "formatters.ts").read_text(encoding="utf-8")
    assert "formatRelationType" in fmt
    assert "formatEdgeLabel" in fmt


def test_breadcrumb_ids_stable_in_build_scene():
    src = (UI / "features" / "knowledge-universe" / "adapter" / "buildScene.ts").read_text(
        encoding="utf-8"
    )
    assert "id: 'sai'" in src
    assert "id: 'knowledge'" in src
    # Labels localized in KnowledgeBreadcrumb, not via language ternary in adapter
    crumb = (UI / "features" / "knowledge-universe" / "KnowledgeBreadcrumb.tsx").read_text(
        encoding="utf-8"
    )
    assert "displayKnowledgeName" in crumb
    assert "language ===" not in crumb


def test_lazy_routes_preserved():
    app = APP.read_text(encoding="utf-8")
    assert "lazy(() =>" in app
    assert "KnowledgeUniverseApp" in app
    assert "SceneExplorer" in app
    assert "DocsRoutes" in app  # the dev-only /docs portal (DEV-DOCS-PORTAL-001)


def test_no_multilingual_fields_in_python_knowledge_models():
    models = (ROOT / "sai" / "knowledge" / "models.py").read_text(encoding="utf-8")
    assert "canonical_name" in models
    # No bilingual field definitions on Concept / Knowledge objects
    assert re.search(r"\bname_zh\s*:", models) is None
    assert re.search(r"\bname_en\s*:", models) is None
    assert re.search(r"\blabel_zh\s*:", models) is None


def test_entity_overlay_count_covers_curated_prototype():
    zh = json.loads((LOCALES / "zh-TW" / "knowledgeEntities.json").read_text(encoding="utf-8"))
    keys = [k for k in zh if not k.startswith("_")]
    assert len(keys) >= 17  # 3 domains + 14 concepts
    assert all(k.startswith("domain.") or k.startswith("concept.") for k in keys)
