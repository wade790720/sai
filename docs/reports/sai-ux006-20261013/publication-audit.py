import hashlib, json, subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[3]
report = Path(__file__).resolve().parent
def git_blob(name):
    return subprocess.check_output(['git', 'show', 'HEAD:' + name], cwd=root)
def changes(a, b, prefix=''):
    out = []
    for key in sorted(set(a) | set(b)):
        path = prefix + '/' + key
        if key not in a or key not in b:
            out.append(path)
        elif isinstance(a[key], dict) and isinstance(b[key], dict):
            out += changes(a[key], b[key], path)
        elif a[key] != b[key]:
            out.append(path)
    return out
base = json.loads((root / 'ui/node_modules/.cache/sai-ux-round2-backup/docs/source/CURRENT_STATE.json').read_text(encoding='utf-8'))
head = json.loads(git_blob('docs/source/CURRENT_STATE.json'))
now = json.loads((root / 'docs/source/CURRENT_STATE.json').read_text(encoding='utf-8'))
print(json.dumps({'preexisting_state_paths': changes(head, base), 'ui_session_state_paths': changes(base, now)}, indent=2))
for name in ['sai-ux-round2-20261013', 'sai-ux006-20261013']:
    files = [p for p in (root / 'docs/reports' / name).rglob('*') if p.is_file()]
    print(json.dumps({'report': name, 'files': len(files), 'bytes': sum(p.stat().st_size for p in files), 'largest': [(str(p.relative_to(root)), p.stat().st_size) for p in sorted(files, key=lambda p: p.stat().st_size, reverse=True)[:4]]}))
