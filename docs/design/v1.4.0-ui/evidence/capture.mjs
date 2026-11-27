// v1.4.0 UI 原型截图与 15 条路由无头检查（Chrome DevTools Protocol，无第三方依赖）
// 用法：
//   node evidence/capture.mjs            # 生成 24 张截图 + 15 路由 × 2 档检查
//   node evidence/capture.mjs check      # 只跑路由检查
//   node evidence/capture.mjs shots      # 只生成截图
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawn } from 'node:child_process';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const ROOT = path.resolve('D:/Chatbot/staging/docs/design/v1.4.0-ui');
const INDEX = 'file:///D:/Chatbot/staging/docs/design/v1.4.0-ui/index.html';
const SHOTS = path.join(ROOT, 'shots');
const EVIDENCE = path.join(ROOT, 'evidence');
const PORT = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const SHOT_DEFS = [
  ['01-overview-1440.png', 1440, 900, '/overview'],
  ['02-bots-1440.png', 1440, 900, '/bots'],
  ['03-chat-1440.png', 1440, 900, '/bot/zhou/chat'],
  ['04-chat-drawer-1440.png', 1440, 900, '/bot/zhou/chat?drawer=member'],
  ['05-command-palette-1440.png', 1440, 900, '/overview?palette=1'],
  ['06-shifts-1440.png', 1440, 900, '/bot/zhou/shifts'],
  ['07-memory-1440.png', 1440, 900, '/bot/zhou/memory'],
  ['08-persona-1440.png', 1440, 900, '/bot/zhou/persona'],
  ['09-bindings-1440.png', 1440, 900, '/bot/zhou/bindings'],
  ['10-ops-1440.png', 1440, 900, '/bot/zhou/ops'],
  ['11-release-confirm-1440.png', 1440, 900, '/bot/zhou/ops?modal=release'],
  ['12-state-loading-1440.png', 1440, 900, '/overview?demo=loading'],
  ['13-state-empty-1440.png', 1440, 900, '/bot/zhou/memory?demo=empty'],
  ['14-state-error-1440.png', 1440, 900, '/overview?demo=error'],
  ['15-state-offline-1440.png', 1440, 900, '/overview?demo=offline'],
  ['16-state-denied-1440.png', 1440, 900, '/bot/zhou/ops?demo=denied'],
  ['17-state-unbound-1440.png', 1440, 900, '/bot/zhou/bindings?demo=unbound'],
  ['18-light-theme-1440.png', 1440, 900, '/overview?theme=light'],
  ['19-overview-1280.png', 1280, 720, '/overview'],
  ['20-chat-1280.png', 1280, 720, '/bot/zhou/chat'],
  ['21-chat-drawer-1280.png', 1280, 720, '/bot/zhou/chat?drawer=member'],
  ['22-shifts-1280.png', 1280, 720, '/bot/zhou/shifts'],
  ['23-ops-1280.png', 1280, 720, '/bot/zhou/ops'],
  ['24-release-confirm-1280.png', 1280, 720, '/bot/zhou/ops?modal=release'],
];

const ROUTES = [
  '/overview',
  '/bots',
  '/duty',
  '/memory',
  '/ops',
  '/system',
  '/settings',
  '/bot/zhou/chat',
  '/bot/zhou/chat/dsh',
  '/bot/zhou/shifts',
  '/bot/zhou/memory',
  '/bot/zhou/persona',
  '/bot/zhou/bindings',
  '/bot/zhou/ops',
  '/bot/zhou/chat?drawer=member',
];

// 班次只允许 6 小时四班；发版窗口 22:30–23:00 是已知的非班次时间段。
const ALLOWED_RANGES = ['06:00–12:00', '12:00–18:00', '18:00–24:00', '00:00–06:00'];
const NON_SHIFT_RANGES = ['22:30–23:00'];
const NO_SILENT = '\u9759\u9ed8';
const NO_OLD_LEAD = '\u5c0f\u7eff\u503c\u5b88\u4e2d';
const TEXT_EXPECT = {
  '/overview': {
    has: ['小梦值守中', '交接倒计时 03:48', '24:00 交接给', '小早 06–12', '小绿 12–18', '小梦 18–24', '小粉 00–06'],
    none: [NO_OLD_LEAD, NO_SILENT],
  },
  '/bots': { has: ['C 班', '18:00–24:00'], none: [NO_SILENT] },
  '/duty': { has: ['C 班', '小梦', '03:48', '24:00 → 小粉', '小粉 00:00–06:00 值守'], none: [NO_SILENT] },
  '/bot/zhou/chat': { has: ['值班', 'C 班 18:00–24:00'], none: [NO_SILENT] },
  '/bot/zhou/chat?drawer=member': { has: ['小梦', 'C 班'], none: [NO_SILENT] },
  '/bot/zhou/shifts': {
    has: ['小梦值守中', '剩 03:48', '18:00–24:00', '24:00 交接给', '小粉 · 00:00–06:00', '宠妻人设 / 群里点到为止', '24:00 前完成', '17:58 小绿 → 小梦', '24:00 切班（小梦 → 小粉）'],
    none: [NO_SILENT],
  },
  '/bot/zhou/persona': { has: ['C 班 · 小梦'], none: [NO_SILENT] },
  '/overview?demo=offline': { has: ['C 班 · 小梦值守'], none: [NO_SILENT] },
};

class CDP {
  constructor(url) {
    this.url = url;
    this.id = 0;
    this.pending = new Map();
    this.handlers = new Map();
  }
  async open() {
    this.ws = new WebSocket(this.url);
    await new Promise((res, rej) => {
      this.ws.addEventListener('open', res, { once: true });
      this.ws.addEventListener('error', () => rej(new Error('WebSocket 连接失败')), { once: true });
    });
    this.ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id) {
        const p = this.pending.get(m.id);
        if (!p) return;
        this.pending.delete(m.id);
        if (m.error) p.rej(new Error(m.error.message + ' ' + JSON.stringify(m.error.data || '')));
        else p.res(m.result || {});
      } else {
        for (const fn of this.handlers.get(m.method) || []) fn(m.params, m.sessionId);
      }
    });
  }
  on(method, fn) {
    if (!this.handlers.has(method)) this.handlers.set(method, []);
    this.handlers.get(method).push(fn);
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
    });
  }
  once(method, sessionId, timeout = 15000) {
    return new Promise((res, rej) => {
      const t = setTimeout(() => rej(new Error('等待事件超时: ' + method)), timeout);
      const fn = (params, sid) => {
        if (sessionId && sid !== sessionId) return;
        clearTimeout(t);
        const arr = this.handlers.get(method) || [];
        this.handlers.set(method, arr.filter((x) => x !== fn));
        res(params);
      };
      this.on(method, fn);
    });
  }
}

async function waitForHttp(url, tries = 120) {
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch(url);
      if (r.ok) return await r.json();
    } catch {}
    await sleep(150);
  }
  throw new Error('Chrome 调试端口未就绪: ' + url);
}

async function run() {
  const mode = process.argv[2] || 'all';
  fs.mkdirSync(SHOTS, { recursive: true });
  fs.mkdirSync(EVIDENCE, { recursive: true });
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'chatbot-v140-'));
  const chrome = spawn(CHROME, [
    '--headless=new',
    '--disable-gpu',
    '--hide-scrollbars',
    '--force-device-scale-factor=1',
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-extensions',
    '--disable-background-networking',
    '--window-size=1440,900',
    '--remote-debugging-port=' + PORT,
    '--user-data-dir=' + profile,
    'about:blank',
  ], { stdio: 'ignore' });

  let cdp;
  try {
    const ver = await waitForHttp(`http://127.0.0.1:${PORT}/json/version`);
    cdp = new CDP(ver.webSocketDebuggerUrl);
    await cdp.open();
    const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
    await cdp.send('Page.enable', {}, sessionId);
    await cdp.send('Runtime.enable', {}, sessionId);
    await cdp.send('Log.enable', {}, sessionId);
    await cdp.send('Network.enable', {}, sessionId);

    let bucket = { consoleErrors: [], exceptions: [], logErrors: [], failedRequests: [] };
    cdp.on('Runtime.consoleAPICalled', (p, sid) => {
      if (sid !== sessionId || p.type !== 'error') return;
      bucket.consoleErrors.push((p.args || []).map((a) => a.value ?? a.description ?? a.type).join(' '));
    });
    cdp.on('Runtime.exceptionThrown', (p, sid) => {
      if (sid !== sessionId) return;
      const d = p.exceptionDetails || {};
      bucket.exceptions.push((d.exception && (d.exception.description || d.exception.value)) || d.text || 'exception');
    });
    cdp.on('Log.entryAdded', (p, sid) => {
      if (sid !== sessionId) return;
      const e = p.entry || {};
      if (e.level === 'error') bucket.logErrors.push(e.text);
      if (e.source === 'network' && e.level === 'error') bucket.failedRequests.push(e.text);
    });

    async function navigate(route, width, height, seq) {
      bucket = { consoleErrors: [], exceptions: [], logErrors: [], failedRequests: [] };
      await cdp.send('Emulation.setDeviceMetricsOverride', {
        width, height, deviceScaleFactor: 1, mobile: false,
        screenWidth: width, screenHeight: height,
      }, sessionId);
      const loaded = cdp.once('Page.loadEventFired', sessionId);
      const url = `${INDEX}?r=${seq}#${route}`;
      await cdp.send('Page.navigate', { url }, sessionId);
      await loaded;
      await sleep(550);
      const { result } = await cdp.send('Runtime.evaluate', {
        expression: `(() => ({
          title: document.title,
          hash: location.hash,
          errors: (window.__uiErrors || []).slice(),
          ready: document.readyState,
          scrollWidth: Math.max(document.documentElement.scrollWidth, document.body ? document.body.scrollWidth : 0),
          clientWidth: document.documentElement.clientWidth,
          innerWidth: window.innerWidth,
          external: performance.getEntriesByType('resource').map(r => r.name).filter(n => !n.startsWith('file:')),
          appChildren: document.querySelectorAll('#app *').length,
          text: document.body ? document.body.innerText : ''
        }))()`,
        returnByValue: true,
      }, sessionId);
      const raw = result.value;
      const text = raw.text || '';
      delete raw.text;
      const ranges = [...new Set((text.match(/\d{2}:\d{2}\s*[–-]\s*\d{2}:\d{2}/g) || []).map((s) => s.replace(/\s+/g, '')))];
      const badRanges = ranges.filter((r) => !ALLOWED_RANGES.includes(r) && !NON_SHIFT_RANGES.includes(r));
      const exp = TEXT_EXPECT[route] || { has: [], none: [NO_SILENT] };
      const textHas = exp.has.map((s) => [s, text.includes(s)]);
      const textNone = exp.none.map((s) => [s, !text.includes(s)]);
      return { ...raw, ...bucket, timeRanges: ranges, badTimeRanges: badRanges, textHas, textNone };
    }

    let seq = 0;
    const shotResults = [];
    if (mode === 'all' || mode === 'shots') {
      for (const [file, width, height, route] of SHOT_DEFS) {
        seq++;
        const r = await navigate(route, width, height, seq);
        const png = await cdp.send('Page.captureScreenshot', {
          format: 'png', fromSurface: true, captureBeyondViewport: false,
        }, sessionId);
        const out = path.join(SHOTS, file);
        fs.writeFileSync(out, Buffer.from(png.data, 'base64'));
        const bytes = fs.statSync(out).size;
        shotResults.push({
          file, route, viewport: `${width}x${height}`, bytes,
          title: r.title, uiErrors: r.errors, consoleErrors: r.consoleErrors,
          exceptions: r.exceptions, logErrors: r.logErrors,
          scrollWidth: r.scrollWidth, clientWidth: r.clientWidth,
          overflow: r.scrollWidth > r.clientWidth + 1,
          externalResources: r.external,
        });
        console.log(`[shot] ${file} ${width}x${height} bytes=${bytes} overflow=${r.scrollWidth > r.clientWidth + 1} uiErrors=${r.errors.length} console=${r.consoleErrors.length}`);
      }
      fs.writeFileSync(path.join(EVIDENCE, 'screenshots-v1.4.0.json'), JSON.stringify({
        generatedAt: new Date().toISOString(),
        chrome: ver['Browser'],
        note: '1440×900 与 1280×720 两档，文件名与 README §8 一致；captureBeyondViewport=false。',
        shots: shotResults,
      }, null, 2));
    }

    const routeResults = [];
    if (mode === 'all' || mode === 'check') {
      for (const [width, height] of [[1440, 900], [1280, 720]]) {
        for (const route of ROUTES) {
          seq++;
          const r = await navigate(route, width, height, seq);
          const overflow = r.scrollWidth > r.clientWidth + 1;
          routeResults.push({
            route, viewport: `${width}x${height}`,
            title: r.title, hash: r.hash,
            uiErrors: r.errors, consoleErrors: r.consoleErrors,
            exceptions: r.exceptions, logErrors: r.logErrors,
            externalResources: r.external,
            scrollWidth: r.scrollWidth, clientWidth: r.clientWidth, overflow,
            timeRanges: r.timeRanges, badTimeRanges: r.badTimeRanges,
            textHas: r.textHas, textNone: r.textNone,
            pass: r.errors.length === 0 && r.consoleErrors.length === 0 && r.exceptions.length === 0 &&
              !overflow && r.badTimeRanges.length === 0 &&
              r.textHas.every(([, ok]) => ok) && r.textNone.every(([, ok]) => ok),
          });
          console.log(`[check] ${width}x${height} ${route} uiErrors=${r.errors.length} console=${r.consoleErrors.length} overflow=${overflow} sw=${r.scrollWidth} cw=${r.clientWidth}`);
        }
      }
      const failed = routeResults.filter((x) => !x.pass);
      fs.writeFileSync(path.join(EVIDENCE, 'routes-v1.4.0.json'), JSON.stringify({
        generatedAt: new Date().toISOString(),
        chrome: ver['Browser'],
        method: 'Chrome headless CDP；每次导航新文档；读取 window.__uiErrors、console error、未捕获异常、scrollWidth/clientWidth。',
        routeCount: ROUTES.length,
        viewports: ['1440x900', '1280x720'],
        checks: routeResults.length,
        failed: failed.length,
        routes: routeResults,
      }, null, 2));
      console.log(`\n[check] ${ROUTES.length} routes x 2 viewports = ${routeResults.length} checks, failed=${failed.length}`);
    }
  } finally {
    try { if (cdp) await cdp.send('Browser.close'); } catch {}
    try { chrome.kill(); } catch {}
  }
}

run().catch((e) => { console.error(e); process.exit(1); });
