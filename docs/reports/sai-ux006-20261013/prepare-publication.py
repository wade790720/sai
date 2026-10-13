"""Prepare a scoped Git index; never replace the owner's working files."""
import hashlib, importlib.util, json, re, subprocess, sys
from datetime import datetime
from pathlib import Path

root = Path(__file__).resolve().parents[3]
report = Path(__file__).resolve().parent
scratch = root / 'ui/node_modules/.cache/sai-ui-publication'
def git(*args, **kwargs):
    if kwargs.get('text'):
        kwargs['encoding'] = 'utf-8'
    return subprocess.check_output(['git', '-c', 'core.quotePath=false', *args], cwd=root, **kwargs)
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def module(name):
    spec = importlib.util.spec_from_file_location('publication_' + name, root / 'scripts' / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SOURCE = scratch / 'docs/source'
    mod.SCENES = mod.SOURCE / 'scenes'
    return mod

if sys.argv[1] == 'prepare':
    state_path = root / 'docs/source/CURRENT_STATE.json'
    state = json.loads(state_path.read_text(encoding='utf-8'))
    state['last_updated'] = datetime.now().astimezone().isoformat(timespec='seconds')
    state['ui']['knowledge_sphere006']['publication'] = {
        'authorization': 'Owner explicitly requested commit/push on2026-10-13',
        'branch': 'codex/sai-core-contextual-hud',
        'scope': 'WORLD-UI-002/SAI-UX-005 UI dependencies plus SAI-UX-006 visual prototype and evidence',
        'status': 'Publication authorized; remote SHA verification recorded separately after push',
        'acceptance': 'Review; publication authorization is not Owner Product PASS or FINAL PASS',
        'excluded': ['sai/runtime/server.py', 'tests/test_reset_context_workspace.py', 'ui/src/generated/knowledge.bundle.json', 'pre-existing personal-context state note']
    }
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    excluded = ['sai/runtime/server.py', 'tests/test_reset_context_workspace.py', 'ui/src/generated/knowledge.bundle.json']
    manifest = {'branch': git('branch', '--show-current', text=True).strip(), 'starting_head': git('rev-parse', 'HEAD', text=True).strip(), 'excluded_hashes': {p: sha(root / p) for p in excluded}, 'owner_context_note': state['systems']['personal-context']['note']}
    (report / 'publication-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('Owner authorization recorded; unrelated files inventoried; Review retained')
elif sys.argv[1] in {'stage', 'stage-publication-result'}:
    assert not git('diff', '--cached', '--name-only', text=True).strip(), 'Preserve any existing staging'
    manifest = json.loads((report / 'publication-manifest.json').read_text(encoding='utf-8'))
    assert git('branch', '--show-current', text=True).strip() == manifest['branch'] == 'codex/sai-core-contextual-hud'
    is_result = sys.argv[1] == 'stage-publication-result'
    expected_head = manifest['implementation_commit'] if is_result else manifest['starting_head']
    assert git('rev-parse', 'HEAD', text=True).strip() == expected_head
    names = set() if is_result else set(git('diff', '--name-only', '--', 'ui/package.json', 'ui/src/features/knowledge-universe', 'ui/src/locales', 'tests/knowledge/test_knowledge_universe_layout.py', text=True).splitlines())
    if not is_result:
        names.update(git('ls-files', '--others', '--exclude-standard', '--', 'ui/src/features/knowledge-universe', 'ui/scripts/check-relationship-explorer.mjs', '.impeccable', text=True).splitlines())
    names.update(['docs/source/LOG.jsonl', 'data/dev/executions.jsonl'])
    for directory in ([] if is_result else ['sai-ux-round2-20261013', 'sai-ux006-20261013']):
        for p in (root / 'docs/reports' / directory).rglob('*'):
            if not p.is_file() or ('videos' in p.parts or 'raw' in p.parts):
                continue
            names.add(p.relative_to(root).as_posix())
    if is_result:
        names.update('docs/reports/sai-ux006-20261013/' + p for p in ['prepare-publication.py', 'record-publication.py', 'publication-manifest.json', 'publication-result-devlog.json', 'executor-report.md', 'evidence/publication-remote-proof.json'])
    assert not set(manifest['excluded_hashes']).intersection(names)
    assert all((root / p).is_file() for p in names)
    for name in names:
        p = root / name
        assert p.stat().st_size < 50 * 1024 * 1024, name
        if p.suffix not in {'.png', '.mp4', '.webm'}:
            body = p.read_bytes()
            assert not re.search(rb'(?:sk-[A-Za-z0-9_-]{30,}|gsk_[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)', body), 'Credential-looking content in ' + name
    # Stage canonical state with the unrelated pre-session context note excluded.
    state = json.loads((root / 'docs/source/CURRENT_STATE.json').read_text(encoding='utf-8'))
    head_state = json.loads(git('show', 'HEAD:docs/source/CURRENT_STATE.json'))
    state['systems']['personal-context']['note'] = head_state['systems']['personal-context']['note']
    source = scratch / 'docs/source'
    source.mkdir(parents=True, exist_ok=True)
    for name in git('ls-files', '--', 'docs/source', text=True).splitlines():
        p = scratch / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(git('show', 'HEAD:' + name))
    staged_state = source / 'CURRENT_STATE.json'
    staged_state.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (source / 'LOG.jsonl').write_bytes((root / 'docs/source/LOG.jsonl').read_bytes())
    validator = module('validate_docs')
    assert validator.main() == 0
    builder = module('build_docs_bundle')
    builder.OUT = scratch / 'ui/src/generated/docs.bundle.json'
    assert builder.main() == 0
    manifest['files'] = sorted(names | {'docs/source/CURRENT_STATE.json', 'ui/src/generated/docs.bundle.json'})
    manifest['selected_bytes'] = sum((root / p).stat().st_size for p in names)
    manifest['scope_note'] = 'Source, reports and final artifacts selected; raw/redundant automatic videos retained locally. Owner reset/runtime files and Knowledge generated timestamp excluded. CURRENT_STATE and bundle synthesized only in index; owner working bytes retained.'
    (report / 'publication-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    # Avoid Windows command-line length limits; literal NUL-separated paths.
    subprocess.run(['git', 'add', '--pathspec-from-file=-', '--pathspec-file-nul'], input=b''.join(p.encode('utf-8') + b'\0' for p in sorted(names)), cwd=root, check=True)
    for name, p in [('docs/source/CURRENT_STATE.json', staged_state), ('ui/src/generated/docs.bundle.json', builder.OUT)]:
        blob = git('hash-object', '-w', '--stdin', input=p.read_bytes().replace(b'\r\n', b'\n')).decode().strip()
        subprocess.run(['git', 'update-index', '--add', '--cacheinfo', '100644,' + blob + ',' + name], cwd=root, check=True)
    print(json.dumps({'staged_files': len(manifest['files']), 'selected_bytes': manifest['selected_bytes'], 'excluded': list(manifest['excluded_hashes']), 'owner_state_note_excluded': True}))
elif sys.argv[1] == 'normalize-derived':
    manifest = json.loads((report / 'publication-manifest.json').read_text(encoding='utf-8'))
    assert set(git('diff', '--cached', '--name-only', text=True).splitlines()) == set(manifest['files'])
    for name in ['docs/source/CURRENT_STATE.json', 'ui/src/generated/docs.bundle.json']:
        p = scratch / name
        blob = git('hash-object', '-w', '--stdin', input=p.read_bytes().replace(b'\r\n', b'\n')).decode().strip()
        subprocess.run(['git', 'update-index', '--add', '--cacheinfo', '100644,' + blob + ',' + name], cwd=root, check=True)
    subprocess.run(['git', 'add', '--', 'docs/reports/sai-ux006-20261013/prepare-publication.py'], cwd=root, check=True)
    print('Derived index JSON normalized to Git LF; working files unchanged')
elif sys.argv[1] == 'verify-preserved':
    manifest = json.loads((report / 'publication-manifest.json').read_text(encoding='utf-8'))
    assert all(sha(root / p) == value for p, value in manifest['excluded_hashes'].items())
    current = json.loads((root / 'docs/source/CURRENT_STATE.json').read_text(encoding='utf-8'))
    note_hash = hashlib.sha256(current['systems']['personal-context']['note'].encode('utf-8')).hexdigest()
    expected = manifest.get('owner_context_note_sha256') or hashlib.sha256(manifest['owner_context_note'].encode('utf-8')).hexdigest()
    assert note_hash == expected
    print('Unrelated Runtime/reset/Knowledge files and owner state note byte/value preserved')
else:
    raise SystemExit('Unknown mode')
