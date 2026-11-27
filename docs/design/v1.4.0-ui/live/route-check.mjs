import { spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = 9334;
const profile = path.join(os.tmpdir(), 'ccp-route-prof-' + Date.now());
const chrome = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu',
  '--remote-debugging-port=' + PORT, '--user-data-dir=' + profile, 'about:blank'], { stdio: 'ignore' });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitEndpoint() {
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch(`http://127.0.0.1:${PORT}/json/version`)).ok) return; } catch (e) {}
    await sleep(250);
  }
  throw new Error('devtools not ready');
}

class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.pending = new Map(); }
  send(method, params) {
    return new Promise((resolve, reject) => {
      const id = ++this.id;
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params: params || {} }));
    });
  }
}

try {
  await waitEndpoint();
  const fleet = await (await fetch('http://127.0.0.1:8787/api/fleet/bots')).json();
  const botId = (fleet.items && fleet.items[0] && fleet.items[0].id) || 'bot_080846a0515c';
  const B = '#/bot/' + botId;
  const routes = ['#/overview', '#/bots', '#/duty', '#/memory', '#/ops', '#/system', '#/settings',
    B + '/chat', B + '/shifts', B + '/memory', B + '/persona', B + '/bindings', B + '/ops'];

  const t = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json();
  const ws = new WebSocket(t.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  const cdp = new CDP(ws);
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && cdp.pending.has(m.id)) {
      const p = cdp.pending.get(m.id); cdp.pending.delete(m.id);
      m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result);
    }
  };
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');
  await cdp.send('Page.navigate', { url: 'http://127.0.0.1:8787/' + routes[0] });
  await sleep(3200);

  let bad = 0;
  for (const route of routes) {
    await cdp.send('Runtime.evaluate', { expression: `location.hash=${JSON.stringify(route)}` });
    await sleep(500);
    const r = await cdp.send('Runtime.evaluate', {
      expression: `(function(){var m=document.getElementById('main');var t=m?m.innerText:'';return JSON.stringify({title:document.title,len:t.length,errs:(window.__uiErrors||[]).length,bad:/undefined|NaN/.test(t),head:t.slice(0,40).replace(/\\s+/g,' ')});})()`,
      returnByValue: true
    });
    const v = JSON.parse(r.result.value);
    const ok = v.len > 0 && !v.bad && v.errs === 0;
    if (!ok) bad++;
    console.log((ok ? 'PASS ' : 'FAIL ') + route + ' | ' + v.title + ' | len=' + v.len + ' errs=' + v.errs + ' | ' + v.head);
  }
  console.log(bad ? 'FAILED ' + bad : 'ALL PASS');
  ws.close();
} finally {
  chrome.kill();
}
