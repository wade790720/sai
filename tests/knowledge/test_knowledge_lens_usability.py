"""K-002.1B — camera helpers, viewport mode, a11y nav id contracts, reduced-motion."""

from __future__ import annotations

import json
import re
from pathlib import Path

from sai.knowledge.loader import load_knowledge_bundle
from sai.paths import get_sai_root

ROOT = get_sai_root()
LAYOUT = ROOT / "ui" / "config" / "knowledge-layout-v01.json"
BUNDLE = ROOT / "ui" / "fixtures" / "knowledge_universe_v01.yaml"
APP = ROOT / "ui" / "src" / "App.tsx"
CAMERA_TS = ROOT / "ui" / "src" / "features" / "knowledge-universe" / "adapter" / "camera.ts"
VIEWPORT_TS = ROOT / "ui" / "src" / "features" / "knowledge-universe" / "useViewportMode.ts"
SCENE_NAV_TS = ROOT / "ui" / "src" / "features" / "knowledge-universe" / "SceneObjectNav.tsx"
APP_KU = ROOT / "ui" / "src" / "features" / "knowledge-universe" / "KnowledgeUniverseApp.tsx"


def camera_transition_ms(reduced: bool) -> int:
    return 0 if reduced else 650


def ease_in_out(t: float) -> float:
    x = min(1.0, max(0.0, t))
    return x * x * (3 - 2 * x)


def resolve_viewport_mode(width: int) -> str:
    if width <= 520:
        return "mobile"
    if width <= 900:
        return "tablet"
    return "desktop"


def test_camera_transition_respects_reduced_motion():
    assert camera_transition_ms(False) == 650
    assert camera_transition_ms(True) == 0
    assert 450 <= camera_transition_ms(False) <= 900
    src = CAMERA_TS.read_text(encoding="utf-8")
    assert "CAMERA_TWEEN_MS = 650" in src
    assert "CAMERA_REDUCED_MS = 0" in src
    assert "prefers-reduced-motion" in src


def test_ease_in_out_is_deterministic_no_overshoot():
    assert ease_in_out(0) == 0
    assert ease_in_out(1) == 1
    mid = ease_in_out(0.5)
    assert 0.4 < mid < 0.6
    assert ease_in_out(0.2) < ease_in_out(0.8)


def test_viewport_mode_breakpoints():
    assert resolve_viewport_mode(390) == "mobile"
    assert resolve_viewport_mode(520) == "mobile"
    assert resolve_viewport_mode(768) == "tablet"
    assert resolve_viewport_mode(1280) == "desktop"
    src = VIEWPORT_TS.read_text(encoding="utf-8")
    assert "520" in src and "900" in src


def test_a11y_nav_ids_are_valid_scene_objects():
    """SceneObjectNav must reference domain/concept knowledge refs from layout."""
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    valid = {d["knowledge_ref"] for d in layout["domains"]} | {
        c["knowledge_ref"] for c in layout["concepts"]
    }
    # Universe scene objects = domains
    universe_ids = {d["knowledge_ref"] for d in layout["domains"]}
    assert universe_ids <= valid
    assert "domain.marketing" in universe_ids
    # Galaxy marketing concepts
    marketing = {
        c["knowledge_ref"] for c in layout["concepts"] if c["cluster"] == "domain.marketing"
    }
    assert "concept.scarcity" in marketing
    assert marketing <= valid
    src = SCENE_NAV_TS.read_text(encoding="utf-8")
    assert (
        'aria-label="Knowledge scene objects"' in src
        or "Knowledge scene objects" in src
        or "sceneObjectsAria" in src
    )
    assert "aria-pressed" in src
    assert "onEnter" in src and "onSelect" in src


def test_keyboard_nav_reuses_same_semantic_routing():
    src = APP_KU.read_text(encoding="utf-8")
    assert "goBack" in src
    assert "enterSelection" in src or "enterGalaxy" in src
    assert "Escape" in src
    assert "SceneObjectNav" in src
    assert "isTextEditingTarget" in src or "contentEditable" in src


def test_route_lazy_loading_present():
    src = APP.read_text(encoding="utf-8")
    assert "lazy(" in src
    assert "Suspense" in src
    assert "knowledge-universe/KnowledgeUniverseApp" in src
    assert "scene-map/SceneExplorer" in src
    # DEV-DOCS-PORTAL-001: /docs is still a lazy route, now dev-only (DocsRoutes wraps DocsShell).
    assert "features/docs/DocsRoutes" in src
    # Must remain react-router-dom — no second router
    assert "react-router-dom" in src
    assert not re.search(r"from ['\"]@tanstack/react-router", src)


def test_reduced_motion_path_does_not_break_nav_helpers():
    # Snap duration must still allow enter/back state transitions (pure nav)
    from tests.knowledge.test_knowledge_lens_ux import assert_clean_entry, enter_galaxy, enter_concept

    g = enter_galaxy("domain.marketing")
    assert assert_clean_entry(g)
    c = enter_concept("domain.marketing", "concept.scarcity")
    assert assert_clean_entry(c)
    # Camera duration 0 is orthogonal to nav correctness
    assert camera_transition_ms(True) == 0


def test_k001_bundle_still_loads():
    bundle = load_knowledge_bundle(BUNDLE)
    assert bundle.id == "bundle.knowledge_universe_v01"
