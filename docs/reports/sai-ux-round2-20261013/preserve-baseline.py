import hashlib
import json
from pathlib import Path
import shutil
import subprocess

root = Path(__file__).resolve().parents[3]
report = Path(__file__).resolve().parent
backup = root / 'ui/node_modules/.cache/sai-ux-round2-backup'
backup.mkdir(parents=True, exist_ok=True)
tracked = subprocess.check_output(['git', 'diff', '--name-only'], cwd=root, text=True).splitlines()
untracked = subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard'], cwd=root, text=True).splitlines()
original = sorted(set(tracked + [p for p in untracked if not p.startswith('docs/reports/sai-ux-round2-20261013/')]))
records = []
for name in original:
    path = root / name
    if not path.is_file():
        continue
    payload = path.read_bytes()
    records.append({'path': name, 'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload), 'tracked_dirty': name in tracked})
    if name in tracked or name == 'tests/test_reset_context_workspace.py':
        destination = backup / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
(report / 'evidence').mkdir(exist_ok=True)
(report / 'evidence/baseline-preservation.json').write_text(json.dumps({'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(), 'backup': str(backup), 'files': records}, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'files_hashed': len(records), 'tracked_dirty_backed_up': len(tracked), 'reset_test_backed_up': True}))
