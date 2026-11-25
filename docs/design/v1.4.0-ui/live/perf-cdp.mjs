import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = 9333;
const profile = path.join(os.tmpdir(), 'ccp-perf-prof-' + Date.now());

const chrome = spawn(CHROME, [
  '--headless=new', '--no-sandbox', '--disable-gpu',
  '--remote-debugging-port=' + PORT,
  '--user-data-dir=' + profile, 'about:blank'
], { stdio: 'ignore' });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitEndpoint() {
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) return;
    } catch (e) {}
    await sleep(250);
  }
  throw new Error('chrome devtools not ready');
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

const STATS_EXPR = `(function(){
  var nav=performance.getEntriesByType('navigation')[0]||{};
  var L=window.__LIVE__||{};
  return JSON.stringify({
    load_ms: nav.loadEventEnd?Math.round(nav.loadEventEnd):null,
    live_ready_ms: window.__liveReadyMs||null,
    long_max: window.__long.length?Math.max.apply(null,window.__long):0,
    long_count: window.__long.length,
    live_ok: !!L.ok,
    splash: !!document.getElementById('live-splash'),
    main_len: (document.getElementById('main')||{}).innerText ? document.getElementById('main').innerText.length : 0,
    title: document.title
  });
})()`;

async function run(url, waitAfter) {
  const t = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json();
  const ws = new WebSocket(t.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  const cdp = new CDP(ws);
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && cdp.pending.has(msg.id)) {
      const p = cdp.pending.get(msg.id);
      cdp.pending.delete(msg.id);
      if (msg.error) p.reject(new Error(JSON.stringify(msg.error)));
      else p.resolve(msg.result);
    }
  };
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');
  await cdp.send('Page.addScriptToEvaluateOnNewDocument', {
    source: `window.__t0=performance.now();window.__long=[];
      try{new PerformanceObserver(function(l){l.getEntries().forEach(function(e){window.__long.push(Math.round(e.duration));});}).observe({entryTypes:['longtask']});}catch(e){}`
  });
  await cdp.send('Page.navigate', { url });
  await sleep(waitAfter || 5000);
  const r = await cdp.send('Runtime.evaluate', { expression: STATS_EXPR, returnByValue: true });
  console.log(url, '=>', r.result.value);
  const first = JSON.parse(r.result.value);
  if (first.long_count >= 0) {
    const before = first.long_count;
    await sleep(32000);
    const expr = `(function(){var a=(window.__long||[]).slice(${before});return JSON.stringify({refresh_long_max:a.length?Math.max.apply(null,a):0,refresh_long_count:a.length,live_ready_ms:window.__liveReadyMs||null});})()`;
    const r2 = await cdp.send('Runtime.evaluate', { expression: expr, returnByValue: true });
    console.log('after 32s =>', r2.result.value);
  }
  ws.close();
  await fetch(`http://127.0.0.1:${PORT}/json/close/${t.id}`);
}

try {
  await waitEndpoint();
  await run('http://127.0.0.1:8787/#/overview');
  await run('http://127.0.0.1:8787/#/bot/bot_080846a0515c/chat', 5000);
} finally {
  chrome.kill();
  try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) {}
}
