"""Upload one explicitly selected synthetic UI evidence file to connected Notion."""
import base64
import json
from pathlib import Path
import sys
import httpx

report = Path(__file__).resolve().parent
job = json.loads(base64.b64decode(sys.argv[1]))
target = (report / job['path']).resolve()
assert target.is_relative_to(report.resolve()) and target.is_file()
assert job['upload_method'] == 'POST' and job['upload_form_field'] == 'file'
assert job['upload_url'].startswith('https://')
assert target.stat().st_size <= 20 * 1024 * 1024
with target.open('rb') as source:
    response = httpx.post(job['upload_url'], headers=job['upload_headers'], files={'file': (job['filename'], source, job['content_type'])}, timeout=60, follow_redirects=False)
response.raise_for_status()
body = response.json()
# Preserve only attachment identifiers/content references, never auth headers.
safe = {key: value for key, value in body.items() if key in {'file_upload_id', 'markdown_source', 'suggested_markdown', 'filename', 'status', 'url'}}
output = report / 'evidence' / ('notion-' + job['filename'] + '.json')
output.write_text(json.dumps(safe, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'http': response.status_code, 'artifact': str(output), 'attachment': safe}, ensure_ascii=False))
