const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const root = __dirname;
const port = 8794;
const mime = { '.html':'text/html; charset=utf-8', '.png':'image/png', '.mp4':'video/mp4', '.webm':'video/webm', '.json':'application/json; charset=utf-8', '.md':'text/plain; charset=utf-8' };
http.createServer((req,res) => {
  try {
    const relative = decodeURIComponent(new URL(req.url, `http://127.0.0.1:${port}`).pathname).replace(/^\/+/, '') || 'index.html';
    const file = path.resolve(root, relative);
    const rel = path.relative(root, file);
    const type = mime[path.extname(file)];
    if (rel.startsWith('..') || path.isAbsolute(rel) || !type || !fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404); res.end('Not found'); return; }
    res.writeHead(200, {'Content-Type':type,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});
    fs.createReadStream(file).pipe(res);
  } catch { res.writeHead(400); res.end('Bad request'); }
}).listen(port, '127.0.0.1', () => process.stdout.write(`Round2 review archive http://127.0.0.1:${port} (synthetic UI evidence only)\n`));
