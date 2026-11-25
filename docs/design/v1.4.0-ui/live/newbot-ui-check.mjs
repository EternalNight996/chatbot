import { spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = 9339;
const profile = path.join(os.tmpdir(), 'ccp-nb-' + Date.now());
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
const ev = async (expr) => (await send('Runtime.evaluate', { expression: expr, returnByValue: true })).result.value;

await send('Page.enable'); await send('Runtime.enable');
await send('Page.navigate', { url: 'http://127.0.0.1:8787/#/overview' });
await sleep(3000);
console.log('button exists:', await ev(`!!document.querySelector('[data-act="modal"][data-kind="newbot"]')`));
await ev(`document.querySelector('[data-act="modal"][data-kind="newbot"]').click()`);
await sleep(500);
console.log('modal:', await ev(`JSON.stringify({modal:!!document.querySelector('.modal-wrap'),proto:(document.getElementById('nbProtocol')||{}).value,personal:!document.getElementById('nbPersonal').hidden,official:!document.getElementById('nbOfficial').hidden,opts:(document.getElementById('nbProtocol')||{options:[]}).options.length,text:(document.querySelector('.modal')||{}).innerText.slice(0,80)})`));
await ev(`(function(){var s=document.getElementById('nbProtocol');s.value='official';s.dispatchEvent(new Event('change',{bubbles:true}));})()`);
await sleep(200);
console.log('after official:', await ev(`JSON.stringify({personalHidden:document.getElementById('nbPersonal').hidden,officialHidden:document.getElementById('nbOfficial').hidden,hasSecret:!!document.getElementById('nbSecret')})`));
await ev(`document.querySelector('[data-act="close-modal"]').click()`);
await sleep(300);
console.log('closed:', await ev(`!document.querySelector('.modal-wrap')`));
ws.close(); chrome.kill();
try { (await import('node:fs')).rmSync(profile, { recursive: true, force: true }); } catch (e) {}
