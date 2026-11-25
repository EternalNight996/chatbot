import { spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = 9336;
const profile = path.join(os.tmpdir(), 'ccp-cache-' + Date.now());
const chrome = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu',
  '--remote-debugging-port=' + PORT, '--user-data-dir=' + profile, 'about:blank'], { stdio: 'ignore' });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/json/version`)).ok) break; } catch (e) {} await sleep(250); }
const t = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json();
const ws = new WebSocket(t.webSocketDebuggerUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let id = 0; const pend = new Map();
ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pend.has(m.id)) { const p = pend.get(m.id); pend.delete(m.id); m.error ? p.reject(m.error) : p.resolve(m.result); } };
const send = (method, params) => new Promise((res, rej) => { const i = ++id; pend.set(i, { resolve: res, reject: rej }); ws.send(JSON.stringify({ id: i, method, params: params || {} })); });
await send('Page.enable'); await send('Runtime.enable');
await send('Page.navigate', { url: 'http://127.0.0.1:8787/#/overview' });
await sleep(3500);
const first = await send('Runtime.evaluate', { expression: 'JSON.stringify({main:document.getElementById("main").innerText.length, hasCache:!!localStorage.getItem("chatbot.v14.live.v2")})', returnByValue: true });
console.log('first load:', first.result.value);
await send('Page.reload', { ignoreCache: false });
await sleep(800);
const second = await send('Runtime.evaluate', { expression: 'JSON.stringify({main:document.getElementById("main")?document.getElementById("main").innerText.length:0, splash:!!document.getElementById("live-splash"), title:document.title})', returnByValue: true });
console.log('reload after 800ms:', second.result.value);
ws.close(); chrome.kill();
try { (await import('node:fs')).rmSync(profile, { recursive: true, force: true }); } catch (e) {}
