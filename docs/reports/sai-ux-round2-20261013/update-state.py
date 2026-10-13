"""Record a stage only after the root has verified its engineering/browser gate."""
import json
from datetime import datetime
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[3]
report = Path(__file__).resolve().parent
stage = sys.argv[1]
assert stage in {'WORLD-UI-002', 'SAI-UX-005'}
gate = json.loads((report / f'evidence/{stage}-gate.json').read_text(encoding='utf-8'))
assert gate['pass'] is True, 'Do not record an unverified stage as complete'
path = root / 'docs/source/CURRENT_STATE.json'
state = json.loads(path.read_text(encoding='utf-8'))
state['last_updated'] = datetime.now().astimezone().isoformat(timespec='seconds')
entry = {
    'task': stage,
    'implementation': 'implemented; internal engineering and browser gate passed',
    'acceptance': 'REVIEW — Chief Architect and Owner acceptance pending; not Done or FINAL PASS',
    'evidence': 'docs/reports/sai-ux-round2-20261013/',
    'runtime': 'guarded scratch MOCK :8792; synthetic fixtures; no provider calls or Owner :8787 requests',
    'data_boundary': 'existing shared Personal Universe and curated example; no backend/schema/governance/Source Trust change',
}
if stage == 'WORLD-UI-002':
    entry['behavior'] = 'Selected Inspector ahead of the object list; desktop disclosure and mobile sticky cue; explicit keyboard focus/return; runtime Candidate handoff to original review panel'
    state['systems']['personal-world-governance-ux']['ux_round2'] = entry
else:
    entry['behavior'] = 'Read-only bounded 1/2-hop relationship workspace inside existing Concept depth; existing ReactFlow; source/claim/evidence inspection and list access; explicit presentation-only MOCK source demo'
    entry['limits'] = ['No complete Runtime canonical semantic graph bundle API', 'K-003B extraction not implemented', 'Two seed Claim/Evidence attribution inconsistencies disclosed; mismatches excluded from support', 'Physical mobile Safari keyboard/browser chrome not tested']
    state['systems']['knowledge-observatory-ui']['ux_round2'] = entry
round2 = state['ui'].setdefault('knowledge_round2', {'tasks': {}, 'stop_after': 'SAI-UX-005', 'git': 'No merge, commit or push', 'next': 'Chief Architect independent review and Owner product direction'})
round2['tasks'][stage] = entry['acceptance']
path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(f'Recorded internally verified {stage}; acceptance remains Review')
