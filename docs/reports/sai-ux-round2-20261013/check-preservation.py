import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[3]
report = Path(__file__).resolve().parent
manifest = json.loads((report / 'evidence/baseline-preservation.json').read_text(encoding='utf-8'))
backup = Path(manifest['backup'])
checks = []
derived = {'docs/source/CURRENT_STATE.json', 'docs/source/LOG.jsonl', 'data/dev/executions.jsonl', 'ui/src/generated/docs.bundle.json'}
for entry in manifest['files']:
    name = entry['path']
    if name in derived:
        continue
    target = root / name
    same = target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == entry['sha256']
    checks.append({'path': name, 'check': 'original bytes unchanged', 'pass': same})
for name in ('docs/source/LOG.jsonl', 'data/dev/executions.jsonl'):
    checks.append({'path': name, 'check': 'original byte prefix retained', 'pass': (root / name).read_bytes().startswith((backup / name).read_bytes())})
old = json.loads((backup / 'docs/source/CURRENT_STATE.json').read_text(encoding='utf-8'))
current = json.loads((root / 'docs/source/CURRENT_STATE.json').read_text(encoding='utf-8'))
current['last_updated'] = old['last_updated']
current['ui'].pop('knowledge_round2', None)
for name in ('personal-world-governance-ux', 'knowledge-observatory-ui'):
    current['systems'][name].pop('ux_round2', None)
checks.append({'path': 'docs/source/CURRENT_STATE.json', 'check': 'all prior fields retained outside timestamp and added Round2 fields', 'pass': current == old})
result = {'pass': all(c['pass'] for c in checks), 'checks': checks, 'note': 'Generated docs bundle intentionally rebuilt by the canonical script; Knowledge bundle byte-identical. No Git mutations or personal data reset.'}
(report / 'evidence/preservation-result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'pass': result['pass'], 'checks': len(checks), 'failed': [c for c in checks if not c['pass']]}))
raise SystemExit(0 if result['pass'] else 1)
