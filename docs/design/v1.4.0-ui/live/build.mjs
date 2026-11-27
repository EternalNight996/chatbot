import fs from 'node:fs';
import path from 'node:path';
import { overrides } from './overrides.js';

const root = 'D:/Chatbot/staging';
const proto = path.join(root, 'docs/design/v1.4.0-ui/index.html');
let src = fs.readFileSync(proto, 'utf8');

function findBody(src, start) {
  let i = src.indexOf('{', start);
  let depth = 0, s = null, esc = false;
  for (; i < src.length; i++) {
    const c = src[i], n = src[i + 1];
    if (s) {
      if (s === '/*') { if (c === '*' && n === '/') { s = null; i++; } continue; }
      if (s === '//') { if (c === '\n') s = null; continue; }
      if (esc) { esc = false; continue; }
      if (c === '\\') { esc = true; continue; }
      if (c === s) s = null;
      continue;
    }
    if (c === '/' && n === '*') { s = '/*'; i++; continue; }
    if (c === '/' && n === '/') { s = '//'; i++; continue; }
    if (c === "'" || c === '"' || c === '`') { s = c; continue; }
    if (c === '{') depth++;
    if (c === '}') { depth--; if (depth === 0) return i + 1; }
  }
  throw new Error('unbalanced braces from ' + start);
}

function replaceFn(src, name, code) {
  const needle = 'function ' + name + '(';
  const at = src.indexOf(needle);
  if (at < 0) throw new Error('function not found: ' + name);
  const end = findBody(src, at + needle.length);
  return src.slice(0, at) + code + src.slice(end);
}

// 1. live data script before the app script
src = src.replace('<div id="app"></div>', '<div id="app"></div>\n<script src="/static/live.js?v=perf2"></script>');
// 1b. explicit favicon: avoid the browser auto-requesting /favicon.ico
src = src.replace('</head>', '<link rel="icon" type="image/png" href="/static/favicon.png">\n</head>');

// 2. production hides the demo-state selector
src = src.replace('</style>', '.demo-wrap{display:none!important}\n</style>');

// 3. replace page renderers + actions
for (const [name, fn] of Object.entries(overrides)) {
  src = replaceFn(src, name, fn.toString());
}

// 4. boot layer before first render
const boot = fs.readFileSync(path.join(root, 'docs/design/v1.4.0-ui/live/boot.js'), 'utf8');
const bootAt = src.lastIndexOf("  if (!location.hash || location.hash === '#') {");
if (bootAt < 0) throw new Error('boot anchor not found');
src = src.slice(0, bootAt) + boot + '\n  applyLive();\n' + src.slice(bootAt);

// 5. click handler: real refresh + real work toggle
src = src.replace(/    if \(act === 'retry'\) \{[\s\S]*?\n    \}\n/, "    if (act === 'retry') { liveRefresh(); return; }\n");
src = src.replace("    if (act === 'toggle-work') { showToast('演示：暂停 / 恢复需要真实控制面，这里不改状态'); return; }", "    if (act === 'toggle-work') { toggleWork(); return; }");
src = src.replace("    if (act === 'toast') { showToast(el.dataset.msg || '演示操作：不会写入生产'); return; }", "    if (act === 'toast') { showToast(el.dataset.msg || '该操作请到对应页面完成'); return; }");

// 5b. remove dead placeholder actions (no fake feedback)
src = src.replace(`'<button class="btn sm" data-act="toast">' + icon('plus', 'sm') + '新建机器人</button><button class="btn sm" data-act="retry">'`, `'<button class="btn sm" data-act="modal" data-kind="newbot">' + icon('plus', 'sm') + '新建机器人</button><button class="btn sm" data-act="retry">'`);
src = src.replace(`'<button class="btn sm" data-act="toast">' + icon('check', 'sm') + '全部保存</button>'`, `''`);
src = src.replace(`data-act="toast">同步历史`, `data-act="retry">刷新`);
src = src.replace('每个机器人是一个 L2 对象：进入后才有会话、班次、记忆、人设、绑定与运维六个内容页。',
  '每个机器人是一个 L2 对象：进入后才有会话、班次、记忆、人设、绑定与运维六个内容页。个人 QQ 每个账号对应一个驱动端点，可添加多个；官方 QQ 每个 AppID 一条独立连接，可添加多个。');

// 5c. 控制面端口跟随实际访问地址（多客户端 / 非 8787 端口）
src = src.split('127.0.0.1:8787').join("' + location.host + '");
src = src.split('不影响 8787 的生产配置').join('不影响控制面配置');

// 6. periodic silent refresh
src = src.replace('  renderApp();\n\n})();', `  renderApp();
  setInterval(function () {
    var a = document.activeElement;
    if (document.hidden) return;
    if ($('.modal-wrap') || state.palette) return;
    if (a && (a.tagName === 'TEXTAREA' || a.tagName === 'INPUT')) return;
    liveRefresh(true);
  }, 15000);

})();`);

if (src.indexOf('applyLive()') < 0) throw new Error('boot layer missing');
if (src.indexOf("act === 'retry') { liveRefresh(); return; }") < 0) throw new Error('retry patch missing');
if (src.indexOf('127.0.0.1:8787') >= 0) throw new Error('hardcoded control-plane host remains');
if (src.indexOf('127.0.0.1:3000') >= 0) throw new Error('hardcoded driver host remains');
if (src.indexOf('多 AppID 待后端契约接入') >= 0) throw new Error('stale official copy remains');

const webDir = path.join(root, 'src/ccp/web');
fs.mkdirSync(webDir, { recursive: true });
const legacy = path.join(webDir, 'index-legacy.html');
if (fs.existsSync(path.join(webDir, 'index.html')) && !fs.existsSync(legacy)) {
  fs.copyFileSync(path.join(webDir, 'index.html'), legacy);
}
fs.writeFileSync(path.join(webDir, 'index.html'), src, 'utf8');
fs.copyFileSync(path.join(root, 'docs/design/v1.4.0-ui/live/live.js'), path.join(webDir, 'live.js'));
console.log('built', path.join(webDir, 'index.html'), src.length, 'bytes');
