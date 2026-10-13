import json, pathlib, subprocess, yaml
r=pathlib.Path.cwd(); b=json.loads((r/'ui/src/generated/docs.bundle.json').read_text(encoding='utf-8')); checks=[]
def check(label, passed, detail=None): checks.append({'label':label,'pass':bool(passed),'detail':detail})
for key,file in [('spec','SPEC.yaml'),('state','CURRENT_STATE.json'),('decisions','DECISIONS.json')]:
 p=r/'docs/source'/file; actual=yaml.safe_load(p.read_text(encoding='utf-8')) if file.endswith('.yaml') else json.loads(p.read_text(encoding='utf-8')); check('bundle parsed '+file,b[key]==actual)
rows=[json.loads(x) for x in (r/'docs/source/LOG.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()]
check('bundle complete LOG parsed rows retained independent of display chronology',len(rows)==len(b['log']) and sorted(map(lambda x:json.dumps(x,sort_keys=True),rows))==sorted(map(lambda x:json.dumps(x,sort_keys=True),b['log'])),len(rows))
for k,p in b['handbook']['pages'].items(): check('handbook original '+k,p['body']==(r/'docs/handbook'/p['path']).read_text(encoding='utf-8'))
for k,v in b['content'].items(): check('content original '+k,v==(r/'docs/content'/f'{k}.md').read_text(encoding='utf-8'))
for f in ['docs/source/SPEC.yaml','docs/source/DECISIONS.json']:
 original=subprocess.check_output(['git','show','9dd0e8e:'+f]).decode('utf-8'); check('published HEAD canonical unchanged '+f,original.replace('\r\n','\n')==(r/f).read_text(encoding='utf-8').replace('\r\n','\n'))
manifest=json.loads((r/'docs/reports/sai-release-001-20261013/selection-manifest.json').read_text()); owner=pathlib.Path('C:/Users/Wade_TPE/Documents/Sai')
for f in manifest['selected_ui']:
 if '/docs/' in f: check('selected source identical '+f,(r/f).read_bytes()==(owner/f).read_bytes())
result={'task':'SAI-UX-008-VERIFY-001','scope':'Fresh independent source preservation; no source mutation','pass':all(x['pass'] for x in checks),'checks':checks}; (r/'docs/reports/sai-release-001-20261013/docs-source-preservation-independent.json').write_text(json.dumps(result,indent=2),encoding='utf-8'); print(json.dumps({'pass':result['pass'],'checks':len(checks),'failed':[x for x in checks if not x['pass']]}))
