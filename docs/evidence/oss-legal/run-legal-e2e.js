/* First-run legal gate E2E via Chrome DevTools Protocol (no external deps). */
const fs = require('fs');
const path = require('path');

const OUT = 'D:/Chatbot/staging/docs/evidence/oss-legal';
const ORIGIN = 'http://127.0.0.1:8788';
const CDP = 'http://127.0.0.1:9225';
const LEGAL_VERSION = '2026-11-24-v1';
const LEGAL_KEY = 'ccp.legal.acceptance.v1';
const EXPECTED_BODY = [
  '本软件仅供个人学习、研究和技术交流使用，严禁用于任何违法犯罪活动。',
  '',
  '使用本软件即表示你承诺：',
  '1. 不利用本软件侵犯他人隐私、骚扰、诈骗、传播违法信息，或从事其他违法犯罪活动；',
  '2. 不利用本软件未经授权操作他人账号、绕过平台风控、批量注册/养号、刷量、倒卖账号或侵犯知识产权；',
  '3. 遵守《中华人民共和国网络安全法》《数据安全法》《个人信息保护法》及所在地法律法规，以及 QQ、微信、抖音等平台的服务协议；',
  '4. 因使用本软件产生的一切法律责任由使用者自行承担；作者不提供任何合法性担保，不承担连带责任；',
  '5. 继续使用即表示你已阅读、理解并同意上述条款。'
].join('\n');

const sleep = ms => new Promise(r => setTimeout(r, ms));
const writeJson = (name, obj) => fs.writeFileSync(path.join(OUT, name), JSON.stringify(obj, null, 2), 'utf8');
const writeText = (name, text) => fs.writeFileSync(path.join(OUT, name), text, 'utf8');
const stamp = () => new Date().toISOString();

(async () => {
  const list = await (await fetch(CDP + '/json/list')).json();
  const page = list.find(t => t.type === 'page');
  if (!page) throw new Error('no page target');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener('open', res, { once: true });
    ws.addEventListener('error', rej, { once: true });
  });

  let seq = 0;
  const pending = new Map();
  const waiters = new Map();
  const requests = [];
  const exceptions = [];
  const consoleErrors = [];
  const logs = [];
  let consentAt = null;
  let firstLoadAt = null;

  ws.addEventListener('message', ev => {
    const msg = JSON.parse(typeof ev.data === 'string' ? ev.data : ev.data.toString());
    if (msg.id) {
      const p = pending.get(msg.id);
      if (!p) return;
      pending.delete(msg.id);
      if (msg.error) p.rej(new Error(msg.error.message)); else p.res(msg.result || {});
      return;
    }
    if (msg.method === 'Network.requestWillBeSent') {
      requests.push({
        at: stamp(),
        url: msg.params.request.url,
        method: msg.params.request.method,
        type: msg.params.type,
        isApi: /\/api\//.test(msg.params.request.url)
      });
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      exceptions.push({ at: stamp(), detail: msg.params.exceptionDetails });
    }
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      consoleErrors.push({ at: stamp(), args: (msg.params.args || []).map(a => a.value || a.description) });
    }
    if (msg.method === 'Log.entryAdded') {
      logs.push({ at: stamp(), level: msg.params.entry.level, text: msg.params.entry.text, url: msg.params.entry.url });
    }
    const arr = waiters.get(msg.method);
    if (arr && arr.length) {
      const w = arr.shift();
      clearTimeout(w.timer);
      w.res(msg.params);
    }
  });

  function send(method, params = {}, timeoutMs = 30000) {
    const id = ++seq;
    return new Promise((res, rej) => {
      pending.set(id, { res, rej });
      ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (pending.has(id)) {
          pending.delete(id);
          rej(new Error('CDP timeout: ' + method));
        }
      }, timeoutMs);
    });
  }
  function waitEvent(method, timeoutMs = 30000) {
    return new Promise((res, rej) => {
      const arr = waiters.get(method) || [];
      const w = { res, rej, timer: setTimeout(() => {
        const cur = waiters.get(method) || [];
        const i = cur.indexOf(w);
        if (i >= 0) cur.splice(i, 1);
        rej(new Error('event timeout: ' + method));
      }, timeoutMs) };
      arr.push(w);
      waiters.set(method, arr);
    });
  }
  async function evalJS(expression, awaitPromise = false) {
    const r = await send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise,
      userGesture: true,
      includeCommandLineAPI: true
    });
    if (r.exceptionDetails) throw new Error('EVAL failed: ' + JSON.stringify(r.exceptionDetails));
    return r.result ? r.result.value : undefined;
  }
  async function nav(url) {
    const loaded = waitEvent('Page.loadEventFired', 30000);
    await send('Page.navigate', { url });
    await loaded;
    await sleep(700);
  }
  async function reload() {
    const loaded = waitEvent('Page.loadEventFired', 30000);
    await send('Page.reload', { ignoreCache: true });
    await loaded;
    await sleep(700);
  }
  async function setViewport(width, height, mobile) {
    await send('Emulation.setDeviceMetricsOverride', {
      width, height, deviceScaleFactor: 1, mobile: !!mobile,
      screenWidth: width, screenHeight: height
    });
  }
  async function screenshot(name) {
    const r = await send('Page.captureScreenshot', { format: 'png', fromSurface: true, captureBeyondViewport: false }, 30000);
    const buf = Buffer.from(r.data, 'base64');
    fs.writeFileSync(path.join(OUT, name), buf);
    const w = buf.readUInt32BE(16), h = buf.readUInt32BE(20);
    return { file: name, bytes: buf.length, width: w, height: h };
  }
  async function press(key, code, vk, shift) {
    const modifiers = shift ? 8 : 0;
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk, modifiers });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk, modifiers });
    await sleep(100);
  }
  async function active() {
    return await evalJS(`({id:document.activeElement&&document.activeElement.id,tag:document.activeElement&&document.activeElement.tagName})`);
  }
  async function waitSplashGone(maxMs) {
    const deadline = Date.now() + (maxMs || 12000);
    while (Date.now() < deadline) {
      const gone = await evalJS(`!document.getElementById('live-splash')`);
      if (gone) return true;
      await sleep(200);
    }
    return false;
  }
  async function waitLiveReady(maxMs) {
    const deadline = Date.now() + (maxMs || 15000);
    while (Date.now() < deadline) {
      if (await evalJS(`!!window.__liveReadyMs`)) return true;
      await sleep(150);
    }
    return false;
  }
  const STATE_EXPR = `(() => {
    const gate = document.querySelector('#legalGate');
    const app = document.querySelector('#app');
    const ack = document.querySelector('#legalAck');
    const nameEl = document.querySelector('#legalName');
    const agree = document.querySelector('#legalAgree');
    const err = document.querySelector('#legalError');
    const blocked = document.querySelector('#legalBlocked');
    const cs = gate ? getComputedStyle(gate) : null;
    const rec = (() => { try { return localStorage.getItem(${JSON.stringify(LEGAL_KEY)}); } catch (e) { return null; } })();
    const center = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
    return {
      url: location.href,
      title: document.title,
      viewport: [innerWidth, innerHeight],
      gateExists: !!gate,
      gateHidden: !!gate && gate.hidden,
      gateDisplay: cs ? cs.display : null,
      gateActive: !!window.__legalGateActive,
      appChildren: app ? app.children.length : null,
      appText: app ? app.innerText.slice(0, 300) : '',
      bodyText: (document.body.innerText || '').slice(0, 600),
      agreeDisabled: agree ? agree.disabled : null,
      nameDisabled: nameEl ? nameEl.disabled : null,
      ackChecked: ack ? ack.checked : null,
      nameValue: nameEl ? nameEl.value : null,
      error: err ? err.textContent : null,
      recordRaw: rec,
      record: (() => { try { return rec ? JSON.parse(rec) : null; } catch (e) { return 'PARSE_ERROR'; } })(),
      legalTextLen: (document.querySelector('#legalText') || {}).textContent ? document.querySelector('#legalText').textContent.length : 0,
      legalText: (document.querySelector('#legalText') || {}).textContent || '',
      legalTextMatches: ((document.querySelector('#legalText') || {}).textContent || '') === ${JSON.stringify(EXPECTED_BODY)},
      attrs: gate ? {
        role: gate.getAttribute('role'),
        ariaModal: gate.getAttribute('aria-modal'),
        ariaLabelledby: gate.getAttribute('aria-labelledby'),
        labelledByText: (document.getElementById(gate.getAttribute('aria-labelledby') || '') || {}).textContent || ''
      } : null,
      focusables: [...document.querySelectorAll('#legalGate button, #legalGate input, #legalGate [tabindex="0"]')].map(e => ({ id: e.id, tag: e.tagName, disabled: !!e.disabled, tabindex: e.getAttribute('tabindex') })),
      active: { id: document.activeElement && document.activeElement.id, tag: document.activeElement && document.activeElement.tagName },
      liveScript: !!document.querySelector('script[src*="live.js"]'),
      splashVisible: !!document.getElementById('live-splash'),
      appShellVisible: !!document.querySelector('#app .shell'),
      blockedVisible: !!blocked && !blocked.hidden,
      centerElement: center ? { tag: center.tagName, id: center.id, cls: String(center.className || ''), inGate: !!center.closest('#legalGate') } : null,
      resources: performance.getEntriesByType('resource').map(e => e.name).filter(n => n.indexOf(location.origin) === 0)
    };
  })()`;

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Network.enable');
  await send('Log.enable');
  try { await send('Storage.enable'); } catch (e) { }
  try {
    await send('Storage.clearDataForOrigin', { origin: ORIGIN, storageTypes: 'local_storage' });
  } catch (e) { }

  await setViewport(1280, 720, false);
  firstLoadAt = stamp();
  const loadMark = requests.length;
  await nav(ORIGIN + '/');
  const desktopShot = await screenshot('L10-gate-1280x720.png');

  const apiBeforeConsent = requests.filter(r => r.isApi);
  const L01 = await evalJS(STATE_EXPR);
  writeJson('L01-first-load-state.json', L01);
  writeJson('network-before-consent.json', {
    firstLoadAt,
    requests: requests.slice(loadMark),
    apiCount: apiBeforeConsent.length,
    apiRequests: apiBeforeConsent
  });

  // L-02: click agree before checking the box.
  await evalJS(`document.querySelector('#legalAgree').click(); 'clicked'`);
  await sleep(200);
  const L02 = await evalJS(STATE_EXPR);
  writeJson('L02-unchecked-disabled.json', L02);

  // L-03: checkbox -> 1 char / whitespace / 2 chars.
  const setAck = `(() => { const el = document.querySelector('#legalAck'); el.checked = true; el.dispatchEvent(new Event('change', { bubbles: true })); return {checked:el.checked}; })()`;
  const L03a = await evalJS(setAck);
  await evalJS(`(() => { const el = document.querySelector('#legalName'); const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; set.call(el, '张'); el.dispatchEvent(new Event('input', { bubbles: true })); return el.value; })()`);
  await sleep(100);
  const L03one = await evalJS(STATE_EXPR);
  await evalJS(`(() => { const el = document.querySelector('#legalName'); const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; set.call(el, '   '); el.dispatchEvent(new Event('input', { bubbles: true })); return el.value; })()`);
  await sleep(100);
  const L03blank = await evalJS(STATE_EXPR);
  await evalJS(`(() => { const el = document.querySelector('#legalName'); const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; set.call(el, '张三'); el.dispatchEvent(new Event('input', { bubbles: true })); return el.value; })()`);
  await sleep(100);
  const L03two = await evalJS(STATE_EXPR);
  writeJson('L03-name-validation.json', { afterCheck: L03a, oneChar: L03one, blank: L03blank, twoChars: L03two });

  // L-09: keyboard order / Escape / focus trap / aria.
  await evalJS(`document.querySelector('#legalText').focus(); 'focused'`);
  await sleep(100);
  const tabOrder = [];
  tabOrder.push(await active());
  await press('Tab', 'Tab', 9, false); tabOrder.push(await active());
  await press('Tab', 'Tab', 9, false); tabOrder.push(await active());
  await press('Tab', 'Tab', 9, false); tabOrder.push(await active());
  await press('Tab', 'Tab', 9, false); tabOrder.push(await active());
  await press('Tab', 'Tab', 9, false); tabOrder.push(await active());
  await press('Tab', 'Tab', 9, true); tabOrder.push(await active());
  await press('Escape', 'Escape', 27, false);
  const afterEsc = await evalJS(STATE_EXPR);
  await evalJS(`(() => { const b = document.createElement('button'); b.id = 'outsideFocusProbe'; b.textContent = 'outside'; document.body.appendChild(b); b.focus(); return document.activeElement.id; })()`);
  await sleep(150);
  const afterOutsideFocus = await active();
  await evalJS(`(() => { const b = document.querySelector('#outsideFocusProbe'); if (b) b.remove(); return 'removed'; })()`);
  const L09 = await evalJS(STATE_EXPR);
  writeJson('L09-keyboard-a11y.json', {
    tabOrder,
    afterEsc: { gateVisible: !afterEsc.gateHidden, gateActive: afterEsc.gateActive, recordRaw: afterEsc.recordRaw },
    afterOutsideFocus,
    finalActive: await active(),
    state: L09
  });

  // L-04: accept with valid 2-char name.
  consentAt = stamp();
  await evalJS(`document.querySelector('#legalAgree').click(); 'clicked'`);
  const liveReadyAfterAccept = await waitLiveReady(15000);
  const splashGoneAfterAccept = await waitSplashGone(5000);
  await sleep(250);
  const L04accepted = await evalJS(STATE_EXPR);
  const afterConsentShot = await screenshot('L04-after-consent-1280x720.png');
  await reload();
  const liveReadyAfterReload = await waitLiveReady(15000);
  const splashGoneAfterReload = await waitSplashGone(5000);
  await sleep(250);
  const L04reloaded = await evalJS(STATE_EXPR);
  writeJson('L04-accept-and-refresh.json', { consentAt, liveReadyAfterAccept, splashGoneAfterAccept, liveReadyAfterReload, splashGoneAfterReload, accepted: L04accepted, reloaded: L04reloaded, screenshot: afterConsentShot });

  const apiAfterConsent = requests.filter(r => r.isApi);
  writeJson('network-after-consent.json', {
    consentAt,
    apiCount: apiAfterConsent.length,
    firstApiAt: apiAfterConsent.length ? apiAfterConsent[0].at : null,
    apiRequests: apiAfterConsent
  });

  // P1: settings -> about -> legal read-only dialog.
  await evalJS(`location.hash = '#/settings'; 'nav'`);
  await sleep(500);
  const p1Clicked = await evalJS(`(() => { const b = document.querySelector('[data-act="legal-doc"]'); if (!b) return 'missing'; b.click(); return 'clicked'; })()`);
  await sleep(500);
  const p1State = await evalJS(`(() => {
    const m = document.querySelector('.modal-wrap');
    const t = m ? m.innerText : '';
    return {
      clicked: ${JSON.stringify('clicked')},
      clickedResult: ${JSON.stringify(p1Clicked)},
      modalVisible: !!m,
      role: m ? m.getAttribute('role') : null,
      ariaModal: m ? m.getAttribute('aria-modal') : null,
      hasLegalTitle: t.indexOf('法律声明与使用承诺') >= 0,
      hasAllClauses: ['1. 不利用本软件侵犯他人隐私','2. 不利用本软件未经授权操作他人账号','3. 遵守《中华人民共和国网络安全法》','4. 因使用本软件产生的一切法律责任','5. 继续使用即表示你已阅读'].every(s => t.indexOf(s) >= 0),
      textLen: t.length
    };
  })()`);
  await evalJS(`(() => { const b = document.querySelector('.modal-wrap [data-act="close-modal"]'); if (b) b.click(); return 'closed'; })()`);
  await sleep(300);
  writeJson('P1-settings-legal-entry.json', Object.assign({}, p1State, { clickedResult: p1Clicked }));

  // L-06: stale version record -> gate returns.
  await evalJS(`(() => { const rec = JSON.parse(localStorage.getItem(${JSON.stringify(LEGAL_KEY)})); rec.version = '2026-11-23-v0'; localStorage.setItem(${JSON.stringify(LEGAL_KEY)}, JSON.stringify(rec)); return rec; })()`);
  await reload();
  const L06 = await evalJS(STATE_EXPR);
  writeJson('L06-version-mismatch.json', L06);

  // L-07: malformed record -> gate returns, no crash.
  const exceptionsBeforeL07 = exceptions.length;
  await evalJS(`localStorage.setItem(${JSON.stringify(LEGAL_KEY)}, '{bad'); 'set'`);
  await reload();
  const L07 = await evalJS(STATE_EXPR);
  const exceptionsAfterL07 = exceptions.length;
  writeJson('L07-corrupt-record.json', Object.assign({}, L07, {
    exceptionsBefore: exceptionsBeforeL07,
    exceptionsAfter: exceptionsAfterL07,
    consoleErrors: consoleErrors.slice()
  }));

  // L-05: reject -> blocked page, no business UI.
  await evalJS(`document.querySelector('#legalReject').click(); 'clicked'`);
  await sleep(400);
  const L05 = await evalJS(STATE_EXPR);
  writeJson('L05-reject-blocked.json', L05);

  // L-10 mobile screenshot: fresh state, 375x812.
  try { await send('Storage.clearDataForOrigin', { origin: ORIGIN, storageTypes: 'local_storage' }); } catch (e) { }
  await setViewport(375, 812, true);
  await nav(ORIGIN + '/');
  await sleep(400);
  const L10mobileState = await evalJS(STATE_EXPR);
  const mobileShot = await screenshot('L10-gate-375x812.png');
  writeJson('L10-screenshots.json', { desktop: desktopShot, mobile: mobileShot, mobileState: L10mobileState });

  // Summary assertions.
  const apiBefore = apiBeforeConsent.length;
  const L01pass = !L01.gateHidden && L01.gateDisplay !== 'none' && L01.appChildren === 0 && L01.agreeDisabled === true && L01.centerElement && L01.centerElement.inGate === true && apiBefore === 0 && L01.attrs.role === 'dialog' && L01.attrs.ariaModal === 'true' && !!L01.attrs.ariaLabelledby && L01.legalTextMatches === true;
  const L02pass = L02.gateHidden === false && L02.agreeDisabled === true && L02.recordRaw === null && L02.appChildren === 0;
  const L03pass = L03one.agreeDisabled === true && L03blank.agreeDisabled === true && L03two.agreeDisabled === false && L03one.nameDisabled === false;
  const L04pass = !!L04accepted.record && L04accepted.record.version === LEGAL_VERSION && L04accepted.record.name === '张三' && !!L04accepted.record.acceptedAt && !!L04accepted.record.appVersion && L04accepted.gateHidden === true && L04accepted.appChildren > 0 && L04accepted.splashVisible === false && L04accepted.appShellVisible === true && L04reloaded.gateHidden === true && L04reloaded.appChildren > 0 && L04reloaded.splashVisible === false && L04reloaded.recordRaw !== null;
  const L05pass = L05.blockedVisible === true && L05.gateHidden === true && L05.appChildren === 0 && (L05.bodyText || '').indexOf('已拒绝') >= 0;
  const L06pass = L06.gateHidden === false && L06.appChildren === 0 && L06.record && L06.record.version === '2026-11-23-v0';
  const L07pass = L07.gateHidden === false && L07.appChildren === 0 && exceptionsAfterL07 === exceptionsBeforeL07;
  const tabIds = tabOrder.map(x => x.id);
  const L09pass = JSON.stringify(tabIds) === JSON.stringify(['legalText', 'legalAck', 'legalName', 'legalAgree', 'legalReject', 'legalText', 'legalReject']) && afterEsc.gateHidden === false && afterOutsideFocus.id === 'legalText' && L09.attrs.role === 'dialog' && L09.attrs.ariaModal === 'true' && !!L09.attrs.ariaLabelledby;
  const L10pass = desktopShot.width === 1280 && desktopShot.height === 720 && mobileShot.width === 375 && mobileShot.height === 812 && !L10mobileState.gateHidden;
  const L08pass = apiBefore === 0;

  const results = {
    at: stamp(),
    version: LEGAL_VERSION,
    storageKey: LEGAL_KEY,
    L01: { pass: L01pass, gateVisible: !L01.gateHidden, appChildren: L01.appChildren, agreeDisabled: L01.agreeDisabled, apiBeforeConsent: apiBefore, role: L01.attrs.role, ariaModal: L01.attrs.ariaModal, ariaLabelledby: L01.attrs.ariaLabelledby, legalTextMatches: L01.legalTextMatches, centerInGate: L01.centerElement && L01.centerElement.inGate },
    L02: { pass: L02pass, agreeDisabled: L02.agreeDisabled, recordRaw: L02.recordRaw, appChildren: L02.appChildren },
    L03: { pass: L03pass, oneCharDisabled: L03one.agreeDisabled, blankDisabled: L03blank.agreeDisabled, twoCharsDisabled: L03two.agreeDisabled, errorOne: L03one.error, errorBlank: L03blank.error },
    L04: { pass: L04pass, record: L04accepted.record, gateHiddenAfter: L04accepted.gateHidden, appChildrenAfter: L04accepted.appChildren, splashGoneAfterAccept, splashGoneAfterReload, appShellVisible: L04accepted.appShellVisible, refreshGateHidden: L04reloaded.gateHidden, refreshAppChildren: L04reloaded.appChildren },
    L05: { pass: L05pass, blockedVisible: L05.blockedVisible, gateHidden: L05.gateHidden, appChildren: L05.appChildren, bodyText: L05.bodyText },
    L06: { pass: L06pass, gateVisible: !L06.gateHidden, appChildren: L06.appChildren, record: L06.record },
    L07: { pass: L07pass, gateVisible: !L07.gateHidden, appChildren: L07.appChildren, exceptionsBefore: exceptionsBeforeL07, exceptionsAfter: exceptionsAfterL07, recordRaw: L07.recordRaw },
    L08: { pass: L08pass, apiBeforeConsent: apiBefore, clientApiRequests: apiBeforeConsent, serverLog: '_server/server.out.log' },
    L09: { pass: L09pass, tabOrder: tabIds, afterEscGateVisible: !afterEsc.gateHidden, afterOutsideFocus, aria: L09.attrs },
    L10: { pass: L10pass, desktop: desktopShot, mobile: mobileShot }
  };
  results.allPass = ['L01','L02','L03','L04','L05','L06','L07','L08','L09','L10'].every(k => results[k].pass);
  writeJson('L01-L10-results.json', results);
  writeJson('runtime-errors.json', { exceptions, consoleErrors, logs });
  writeJson('timeline.json', { firstLoadAt, consentAt, finishedAt: stamp() });
  writeText('L01-L10-results.txt', Object.keys(results).filter(k => /^L\d\d$/.test(k)).map(k => k + ' ' + (results[k].pass ? 'PASS' : 'FAIL')).join('\n') + '\nallPass=' + results.allPass + '\n');
  console.log(JSON.stringify(results, null, 2));
  ws.close();
})().catch(err => {
  console.error('E2E FAILED:', err && err.stack || err);
  process.exit(1);
});
