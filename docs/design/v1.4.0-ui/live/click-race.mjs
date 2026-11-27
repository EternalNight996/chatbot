import { spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = 9338;
const profile = path.join(os.tmpdir(), 'ccp-click-' + Date.now());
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
const evalJs = async (expr) => (await send('Runtime.evaluate', { expression: expr, returnByValue: true })).result.value;

await send('Page.enable'); await send('Runtime.enable');
await send('Page.navigate', { url: 'http://127.0.0.1:8787/#/overview' });
await sleep(2500);

// 1) 单次真实点击「查看值班台」
const box = await evalJs(`(function(){
  var a=[].slice.call(document.querySelectorAll('[data-href="/duty"]'));
  var el=a[a.length-1]; if(!el) return null;
  var r=el.getBoundingClientRect();
  return JSON.stringify({x:r.left+r.width/2,y:r.top+r.height/2});
})()`);
console.log('target box:', box);
const p = JSON.parse(box);
await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: p.x, y: p.y, button: 'left', clickCount: 1 });
await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: p.x, y: p.y, button: 'left', clickCount: 1 });
await sleep(400);
console.log('single click hash:', await evalJs('location.hash'));

// 2) 按住鼠标时强制触发一次刷新，松开后点击仍应生效
await send('Runtime.evaluate', { expression: `location.hash='#/overview'` });
await sleep(600);
const p2 = JSON.parse(await evalJs(`(function(){
  var el=document.querySelector('[data-href="/duty"]'); var r=el.getBoundingClientRect();
  return JSON.stringify({x:r.left+r.width/2,y:r.top+r.height/2});
})()`));
await evalJs(`window.__liveBuildAsync = function(){ var n=JSON.parse(JSON.stringify(window.__LIVE__)); n.fp='forced-'+Date.now(); return Promise.resolve(n); };`);
await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: p2.x, y: p2.y, button: 'left', clickCount: 1 });
await evalJs(`liveRefresh({toast:false})`);
await sleep(200);
console.log('pointerDown/pending:', await evalJs(`JSON.stringify({down:!!window.__pointerDown,pending:!!window.__pendingLive})`));
await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: p2.x, y: p2.y, button: 'left', clickCount: 1 });
await sleep(500);
console.log('click during refresh hash:', await evalJs('location.hash'));
console.log('pending cleared:', await evalJs('!window.__pendingLive'));

ws.close(); chrome.kill();
try { (await import('node:fs')).rmSync(profile, { recursive: true, force: true }); } catch (e) {}
