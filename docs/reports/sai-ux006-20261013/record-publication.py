"""Record verified implementation publication, preserving unrelated state."""
import hashlib, json, subprocess, sys
from datetime import datetime
from pathlib import Path

root = Path(__file__).resolve().parents[3]
report = Path(__file__).resolve().parent
head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
assert head == sys.argv[1] == '779d840bbea996511c916a934e7117920aa4a212'
proof = {
    'branch': 'codex/sai-core-contextual-hud',
    'implementation_commit': head,
    'remote_verified_sha': sys.argv[1],
    'status': 'Normal push succeeded; GitHub branch SHA independently read back',
    'verified_at': datetime.now().astimezone().isoformat(timespec='seconds'),
    'tests': 'Exact staged snapshot TypeScript/Vite2.17sPASS; relationship147PASS, knowledge merge/circuit geometryPASS, i18n12PASS',
    'excluded': 'Unrelated Runtime/reset source, generated Knowledge timestamp and pre-existing context note preserved',
    'acceptance': 'Review retained; existing Owner visual feedback in Notion preserved; independent technical review is separate'
}
(report / 'evidence/publication-remote-proof.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
state_path = root / 'docs/source/CURRENT_STATE.json'
state = json.loads(state_path.read_text(encoding='utf-8'))
state['last_updated'] = proof['verified_at']
entry = state['ui']['knowledge_sphere006']
entry['status'] = 'REVIEW - visual implementation published; independent technical review remains separate'
entry['publication'].update({
    'status': proof['status'],
    'implementation_commit': head,
    'evidence': 'docs/reports/sai-ux006-20261013/evidence/publication-remote-proof.json',
    'acceptance': proof['acceptance']
})
entry['next'] = 'Stop006; preserve Owner visual acceptance recorded separately in Notion; wait independent technical review; Claude functional scope remains a separate ticket; no004'
state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
manifest_path = report / 'publication-manifest.json'
manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
manifest['implementation_commit'] = head
manifest['committed_files'] = subprocess.check_output(['git', '-c', 'core.quotePath=false', 'diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD'], cwd=root, text=True, encoding='utf-8').splitlines()
manifest['owner_context_note_sha256'] = hashlib.sha256(manifest.pop('owner_context_note').encode('utf-8')).hexdigest()
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
log = {
    'task_id': 'SAI-UX-006-PUBLICATION', 'agent': 'Codex',
    'objective': 'Record Owner-authorized UI commit/push and verified GitHub branch SHA',
    'starting_state': 'Review visual prototype; Owner explicitly requested commit/push; unrelated dirty files inventoried',
    'changes': ['Scoped UI implementation779d840 committed and normally pushed to existing codex/sai-core-contextual-hud', 'WORLD002/UX005 UI dependencies,006visual UI/reports/evidence included; no reset/runtime change', 'Published canonical state/bundle exclude unrelated personal-context note only in Git index; working state preserved', 'Publication manifest and remote SHA proof recorded; Review retained'],
    'verification': [{'command': 'Exact staged snapshot npm --ignore-scripts run build', 'result': 'TypeScript/VitePASS2.17s; original chunk warning'}, {'command': 'Staged snapshot pure regressions + i18n', 'result': 'relationship147PASS; knowledge merge/circuitPASS; i18n12PASSexit0'}, {'command': 'git push + git ls-remote', 'result': 'Normal fast-forward success; remote SHA779d840bbea996511c916a934e7117920aa4a212 matches HEAD'}, {'command': 'Publication preservation audit', 'result': 'Unrelated runtime/reset/Knowledge files and owner context note unchanged'}, {'command': 'Selected canonical/source diff check', 'result': 'validate_docsPASS; source diff checkPASS; original captured whitespace in report logs retained'}],
    'result': 'SUCCESS', 'verified': True, 'spec_version': '0.3', 'spec_impact': 'NONE',
    'failures': ['Windows quoted Chinese path and command-length errors occurred before index mutation; fixed with UTF8/unquoted paths and NUL pathspec stdin', 'Derived index JSON CRLF caused whitespace audit noise; normalized index-only JSON to LF; owner working bytes preserved', 'Existing pyreadline teardown warning after12PASSexit0'],
    'next_action': 'Push publication documentation follow-up, verify remote SHA; remain Review; no merge or further product work'
}
(report / 'publication-result-devlog.json').write_text(json.dumps(log, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('Recorded verified implementation push and Review checkpoint')
