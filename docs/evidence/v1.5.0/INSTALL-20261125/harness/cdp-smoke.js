/* v1.5.0 installer smoke via WebView2 CDP: legal gate -> console.
   Usage: node cdp-smoke.js <outDir> [cdpBase] [backendPort] */
const fs = require('fs');
const path = require('path');

const OUT = process.argv[2] || __dirname;
const CDP = process.argv[3] || 'http://127.0.0.1:9225';
const PORT = process.argv[4] || '8796';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const writeJson = (n, o) => fs.writeFileSync(path.join(OUT, n), JSON.stringify(o, null, 2), 'utf8');

(async () => {
  let list = null;
  for (let i = 0; i < 120; i++) {
    try {
      list = await (await fetch(CDP + '/json/list')).json();
      if (Array.isArray(list) && list.some(t => t.type === 'page')) break;
    } catch (e) { /* not up yet */ }
    await sleep(500);
  }
  if (!Array.isArray(list)) throw new Error('CDP not reachable: ' + CDP);
  const pages = list.filter(t => t.type === 'page');
  const page = pages.find(t => (t.url || '').includes(PORT)) || pages[0];
  if (!page) throw new Error('no page target');

  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener('open', res, { once: true });
    ws.addEventListener('error', rej, { once: true });
  });

  let seq = 0;
  const pending = new Map();
  const consoleErrors = [];
  const exceptions = [];
  const logs = [];
  ws.addEventListener('message', ev => {
    const msg = JSON.parse(typeof ev.data === 'string' ? ev.data : ev.data.toString());
    if (msg.id) {
      const p = pending.get(msg.id);
      if (p) { pending.delete(msg.id); msg.error ? p.rej(new Error(JSON.stringify(msg.error))) : p.res(msg.result); }
      return;
    }
    if (msg.method === 'Runtime.consoleAPICalled' && (msg.params.type === 'error' || msg.params.type === 'warning')) {
      consoleErrors.push({ type: msg.params.type, text: (msg.params.args || []).map(a => a.value ?? a.description ?? '').join(' ') });
    }
    if (msg.method === 'Runtime.exceptionThrown') exceptions.push(msg.params.exceptionDetails?.text || 'exception');
    if (msg.method === 'Log.entryAdded') logs.push({ level: msg.params.entry.level, text: msg.params.entry.text });
  });

  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = ++seq;
    pending.set(id, { res, rej });
    ws.send(JSON.stringify({ id, method, params }));
  });
  const evl = async expression => {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error('eval failed: ' + JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };
  const shot = async name => {
    const r = await send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(path.join(OUT, name), Buffer.from(r.data, 'base64'));
  };

  await send('Runtime.enable');
  await send('Page.enable');
  await send('Log.enable');

  // Wait until the app has navigated to the target control plane and the gate is shown.
  let state = null;
  for (let i = 0; i < 120; i++) {
    state = await evl(`(() => {
      const g = document.querySelector('#legalGate');
      return {
        href: location.href, title: document.title, ready: document.readyState,
        hasGate: !!g, gateHidden: g ? g.hidden : null,
        gateActive: !!window.__legalGateActive,
        text: (document.body && document.body.innerText || '').slice(0, 240)
      };
    })()`);
    if (state.hasGate && state.gateHidden === false) break;
    await sleep(500);
  }
  writeJson('gate-before.json', state);
  await shot('01-legal-gate.png');

  const pre = await evl(`(() => {
    const a = document.querySelector('#legalAck');
    const n = document.querySelector('#legalName');
    const b = document.querySelector('#legalAgree');
    return {
      gateVisible: !document.querySelector('#legalGate').hidden,
      title: (document.querySelector('#legalTitle') || {}).textContent,
      ackChecked: a ? a.checked : null,
      nameValue: n ? n.value : null,
      agreeDisabled: b ? b.disabled : null,
      rejectVisible: !!document.querySelector('#legalReject'),
      bodyText: (document.querySelector('#legalText') || {}).textContent || ''
    };
  })()`);

  // Check the box and sign the name through native setters + input events.
  await evl(`(() => {
    const a = document.querySelector('#legalAck');
    if (a && !a.checked) a.click();
    const n = document.querySelector('#legalName');
    if (n) {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(n, '\u963f\u6784\u5192\u70df');
      n.dispatchEvent(new Event('input', { bubbles: true }));
      n.dispatchEvent(new Event('change', { bubbles: true }));
    }
    return true;
  })()`);
  await sleep(600);
  const mid = await evl(`(() => ({
    ackChecked: document.querySelector('#legalAck').checked,
    nameValue: document.querySelector('#legalName').value,
    agreeDisabled: document.querySelector('#legalAgree').disabled,
    error: (document.querySelector('#legalError') || {}).textContent
  }))()`);
  await shot('02-signed-ready.png');

  await evl(`(() => { const b = document.querySelector('#legalAgree'); if (!b) return 'no-btn'; b.click(); return 'clicked'; })()`);

  let after = null;
  for (let i = 0; i < 40; i++) {
    after = await evl(`(() => {
      const g = document.querySelector('#legalGate');
      const rec = localStorage.getItem('ccp.legal.acceptance.v1');
      return {
        gateHidden: g ? g.hidden : null,
        gateActive: !!window.__legalGateActive,
        record: rec ? JSON.parse(rec) : null,
        bodyText: (document.body && document.body.innerText || '').slice(0, 300),
        hasConsole: !!document.querySelector('#app, .shell, .app, main'),
        href: location.href
      };
    })()`);
    if (after.gateHidden === true) break;
    await sleep(500);
  }
  await shot('03-console.png');
  writeJson('smoke.json', {
    at: new Date().toISOString(),
    cdpTarget: { url: page.url, title: page.title },
    pre, mid, after,
    consoleErrors, exceptions, logs,
    pass: !!(pre.gateVisible && mid.ackChecked && mid.nameValue && after.gateHidden === true && after.record && after.record.name === '\u963f\u6784\u5192\u70df' && after.bodyText.length > 20)
  });
  ws.close();
})().catch(err => {
  fs.writeFileSync(path.join(OUT, 'smoke-error.txt'), String(err && err.stack || err), 'utf8');
  process.exit(2);
});
