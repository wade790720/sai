"""Add the verified visual-only delivery state without altering prior entries."""
import json
from datetime import datetime
from pathlib import Path

report = Path(__file__).resolve().parent
root = report.parents[2]
qa = json.loads((report / 'evidence/final-qa.json').read_text(encoding='utf-8'))
assert qa['pass'] and qa['checkCount'] == 110 and qa['failedChecks'] == 0
review = (report / 'finish-review.md').read_text(encoding='utf-8')
assert review.rstrip().endswith('disposition: ship')
assert (report / 'design-adherence.md').is_file()
state_path = root / 'docs/source/CURRENT_STATE.json'
state = json.loads(state_path.read_text(encoding='utf-8'))
assert 'knowledge_sphere006' not in state['ui'], 'Do not rerun completion mutation'
state['ui']['knowledge_sphere006'] = {
    'task': 'SAI-UX-006',
    'status': 'REVIEW - visual prototype internally verified; Owner acceptance pending',
    'scope': 'Visual/UI UX only; genuine R3F spheres, same Home identity, on-demand inspector',
    'composition': 'Owner chose concentrated initially; manually authored sparse alternative available; no automatic organizing/growth',
    'data': 'Explicit isolated in-memory MOCK18/90 visual fixture; normal scene reuses recorded IDs/edges; no new authority store or inference',
    'hierarchy': 'Universe/Galaxy3D; original Concept2D and005 source/governance assets retained',
    'verification': {
        'typescript_build': 'PASS; latest Vite15.92s; export prehooks skipped to preserve Knowledge bytes',
        'scoped_lint': 'PASS; zero warnings/errors',
        'existing_regressions': 'knowledge-merge, circuit-geometry, relationship-explorer147 PASS; i18n12PASS',
        'browser': '110/110PASS from four complete desktop/mobile en/zh-TW contexts and two cold no-WebGL contexts; physical handset unverified',
        'final_label_fix': 'All four comparisons recaptured; independent second bounded verdict resolved remaining collision; original five fixes resolved',
        'review_scope': 'Original five repairs only; not whole-surface or Owner/Chief Architect acceptance',
        'recordings': 'Complete actual WebGL2 mouse/touch interaction, camera trace; desktop26.12s/mobile16.88s'
    },
    'delivery': {
        'local_prototype': 'http://127.0.0.1:5173/knowledge?network=mock',
        'review_archive': 'http://127.0.0.1:8796/',
        'report': 'docs/reports/sai-ux006-20261013/executor-report.md',
        'notion_ticket': 'https://app.notion.com/p/3f756cf4ab038179ae3cdb08c4bc5b11',
        'git_head': '87986a08d6852bf934ab2b3b370434e51024d239'
    },
    'boundary': 'No backend/API/schema/extraction/graph algorithm/governance/reset changes; Owner8787/data untouched; no provider calls; no merge/commit/push',
    'stop_after': 'SAI-UX-006',
    'next': 'Wait for Owner visual/product acceptance; Claude may take functional work later under separate authorization; no SAI-UX-004'
}
state['last_updated'] = datetime.now().astimezone().isoformat(timespec='seconds')
state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
entry = {
    'task_id': 'SAI-UX-006',
    'agent': 'Codex',
    'objective': 'Deliver Home-aligned interactive Knowledge3D Sphere Network visual prototype and stop for Owner acceptance',
    'starting_state': 'Existing Home/Knowledge visual mismatch; branch HEAD87986a08;793pre-existing uncommitted files backed up;006Notion spec and canonical docs read',
    'changes': ['Home tokens/classes and idle Core-derived material reused with existing R3F/Fresnel/camera seams', 'Concentrated default per Owner; sparse manual comparison; explicit MOCK18/90 nodes', 'On-demand near-node/mobile summary, accessible DOM picker, real orbit/zoom/pan/focus/reset and WebGL fallback', 'Original Concept2D,005 source/claim/evidence and candidate governance branches retained', 'Actual side-by-side multilingual/desktop/mobile captures, untrimmed interaction videos and source-boundary reports', 'CURRENT_STATE additive ui.knowledge_sphere006 entry; historical fields retained'],
    'verification': [
        {'command': 'npm --ignore-scripts run build', 'result': 'PASS; TypeScript/Vite15.92s; existing chunk warning'},
        {'command': 'Scoped Oxlint including KnowledgeCanvas', 'result': 'PASS zero errors/warnings'},
        {'command': 'Existing knowledge-merge/circuit-geometry/relationship-explorer suites', 'result': 'PASS; relationship-explorer147 assertions'},
        {'command': 'pytest tests/ui/test_ui_i18n.py -q', 'result': '12PASS; exit0; existing pyreadline teardown warning'},
        {'command': 'evidence/final-qa.json', 'result': '110/110PASS six complete contexts; incomplete fallback excluded; mobile touch emulation'},
        {'command': 'Independent finish-review verdict2 and final design-adherence source readback', 'result': 'Original five material fixes resolved; bounded ship; Owner pending'},
        {'command': 'ffprobe operation-final MP4 files', 'result': 'H2641440x1000 26.12s and390x84416.88s; full clips below20MiB'},
        {'command': 'preserve.py and additive App/locale comparisons', 'result': '786unchanged files plus historical log prefixes/prior state fields/HEAD; old App lines retained and locale values unchanged'}
    ],
    'result': 'SUCCESS',
    'verified': True,
    'spec_version': '0.3',
    'spec_impact': 'NONE - presentation-only opt-in camera/declutter; canonical semantics unchanged',
    'successes': ['Operational 3D spheres match existing Home brand', 'Actual touch/pinch/mouse camera motion recorded', 'Prior local changes preserved; no commit/push/merge'],
    'failures': ['Initial JSX and translation-key issues repaired before valid gate', 'Early screenshots/remount settlement and mobile picker interception repaired; failed captures retained outside final evidence', 'Five independent visual findings repaired in two bounded passes; late iframe labels fixed after DOM/font/resize settlement', 'Fallback harness innerWidth ReferenceError after102 complete primary checks; corrected dedicated8-check fallback passed; incomplete run excluded', 'Windows pyreadline destructor warning after12PASS and exit0'],
    'technical_debt': ['Visual fixture supplies no new ingestion/extraction/semantic layout or graph runtime capability', 'Physical handset/iOS Safari/native60fps and unbounded graph scale unverified', 'Owner visual/product acceptance pending'],
    'next_action': 'STOP at SAI-UX-006Review. Complete Notion evidence readback; wait Owner. Real functionality may be handed to Claude later. Do not run SAI-UX-004.'
}
(report / 'devlog.json').write_text(json.dumps(entry, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
gallery = report / 'index.html'
gallery.write_text(gallery.read_text(encoding='utf-8').replace('視覺檢查中。Owner 驗收尚未完成。', 'Review · 內部驗證完成，等待 Owner 視覺與產品驗收。'), encoding='utf-8')
print('Added verified006 state, prepared append-only log and Review gallery')
