import hashlib,json,subprocess,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[3]
report=Path(__file__).resolve().parent
backup=root/'ui/node_modules/.cache/sai-ux006-baseline'
manifest=report/'baseline.json'
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
if not manifest.exists():
 paths=subprocess.check_output(['git','ls-files','--modified','--others','--exclude-standard'],cwd=root,text=True).splitlines()
 files={}
 for name in paths:
  if name.startswith('docs/reports/sai-ux006-20261013/'): continue
  p=root/name
  if not p.is_file(): continue
  files[name]=digest(p)
  dest=backup/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
 manifest.write_text(json.dumps({'head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),'files':files},indent=2)+'\n',encoding='utf-8')
 print('Saved',len(files),'pre-existing files into ignored backup')
else:
 m=json.loads(manifest.read_text(encoding='utf-8'))
 allowed={'ui/src/features/knowledge-universe/KnowledgeUniverseApp.tsx','docs/source/CURRENT_STATE.json','docs/source/LOG.jsonl','data/dev/executions.jsonl','ui/src/generated/docs.bundle.json','ui/src/locales/en/knowledge.json','ui/src/locales/zh-TW/knowledge.json'}
 failed=[x for x,h in m['files'].items() if x not in allowed and (not (root/x).is_file() or digest(root/x)!=h)]
 for name in ['docs/source/LOG.jsonl','data/dev/executions.jsonl']:
  if not (root/name).read_bytes().startswith((backup/name).read_bytes()): failed.append(name+' prefix')
 old=json.loads((backup/'docs/source/CURRENT_STATE.json').read_text(encoding='utf-8'));now=json.loads((root/'docs/source/CURRENT_STATE.json').read_text(encoding='utf-8'))
 old.pop('last_updated',None);now.pop('last_updated',None);now.get('ui',{}).pop('knowledge_sphere006',None)
 if now!=old: failed.append('old CURRENT_STATE fields')
 head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
 if head!=m['head']: failed.append('HEAD')
 result={'pass':not failed,'unchangedFiles':len(m['files'])-len(allowed),'failed':failed,'head':head}
 (report/'preservation-result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 print(json.dumps(result));assert not failed
