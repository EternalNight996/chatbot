import { spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = 9337;
const BASE = process.argv[2] || 'http://127.0.0.1:8789';
const profile = path.join(os.tmpdir(), 'ccp-net-' + Date.now());
const chrome = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu',
  '--remote-debugging-port=' + PORT, '--user-data-dir=' + profile, 'about:blank'], { stdio: 'ignore' });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/json/version`)).ok) break; } catch (e) {} await sleep(250); }

const fleet = await (await fetch(BASE + '/api/fleet/bots')).json();
const botId = (fleet.items && fleet.items[0] && fleet.items[0].id) || '';
const B = '#/bot/' + botId;
const routes = ['#/overview', '#/bots', '#/duty', '#/memory', '#/ops', '#/system', '#/settings',
  B + '/chat', B + '/shifts', B + '/memory', B + '/persona', B + '/bindings', B + '/ops'];

const t = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json();
const ws = new WebSocket(t.webSocketDebuggerUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let id = 0; const pend = new Map(); const bad = []; const consoleErrs = [];
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pend.has(m.id)) { const p = pend.get(m.id); pend.delete(m.id); m.error ? p.reject(m.error) : p.resolve(m.result); return; }
  if (m.method === 'Network.responseReceived') {
    const r = m.params.response;
    if (r.status >= 400) bad.push({ status: r.status, url: r.url, type: m.params.type });
  }
  if (m.method === 'Runtime.exceptionThrown') consoleErrs.push(String((m.params.exceptionDetails || {}).text || 'exception'));
};
const send = (method, params) => new Promise((res, rej) => { const i = ++id; pend.set(i, { resolve: res, reject: rej }); ws.send(JSON.stringify({ id: i, method, params: params || {} })); });
await send('Page.enable'); await send('Runtime.enable'); await send('Network.enable');
await send('Page.navigate', { url: BASE + '/' + routes[0] });
await sleep(3500);
for (const route of routes) {
  await send('Runtime.evaluate', { expression: `location.hash=${JSON.stringify(route)}` });
  await sleep(700);
}
await sleep(1000);
const uniq = {};
bad.forEach((b) => { uniq[b.status + ' ' + b.url] = (uniq[b.status + ' ' + b.url] || 0) + 1; });
console.log('HTTP >=400 count:', bad.length);
Object.keys(uniq).forEach((k) => console.log(' ', k, 'x' + uniq[k]));
console.log('JS exceptions:', consoleErrs.length, consoleErrs.slice(0, 5).join(' | '));
const errs = await send('Runtime.evaluate', { expression: 'JSON.stringify(window.__uiErrors||[])', returnByValue: true });
console.log('__uiErrors:', errs.result.value);
ws.close(); chrome.kill();
try { (await import('node:fs')).rmSync(profile, { recursive: true, force: true }); } catch (e) {}
