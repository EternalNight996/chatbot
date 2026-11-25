import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

const root = 'D:/Chatbot/staging/src/ccp/web';
const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.svg': 'image/svg+xml' };

const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://127.0.0.1');
  if (u.pathname.startsWith('/api/')) {
    const p = http.request({ host: '127.0.0.1', port: 8787, path: u.pathname + u.search, method: req.method, headers: { ...req.headers, host: '127.0.0.1:8787' } }, (r) => {
      res.writeHead(r.statusCode || 502, r.headers);
      r.pipe(res);
    });
    p.on('error', (e) => { res.writeHead(502); res.end(String(e.message)); });
    req.pipe(p);
    return;
  }
  let f = u.pathname === '/' ? '/index.html' : u.pathname.replace(/^\/static\//, '/');
  const full = path.join(root, f);
  fs.readFile(full, (e, buf) => {
    if (e) { res.writeHead(404); res.end('not found'); return; }
    res.writeHead(200, { 'content-type': types[path.extname(full)] || 'application/octet-stream' });
    res.end(buf);
  });
});
server.listen(8891, '127.0.0.1', () => console.log('ui-test on 8891'));

