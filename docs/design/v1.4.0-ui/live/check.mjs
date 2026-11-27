import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const chrome = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const base = 'http://127.0.0.1:8891/';
const out = path.join(process.env.TEMP, 'ccp-ui-check');
fs.mkdirSync(out, { recursive: true });

const fleet = await (await fetch('http://127.0.0.1:8787/api/fleet/bots')).json();
const botId = (fleet.items && fleet.items[0] && fleet.items[0].id) || 'bot_080846a0515c';
const B = '#/bot/' + botId;
const routes = ['#/overview', '#/bots', '#/duty', '#/memory', '#/ops', '#/system', '#/settings',
  B + '/chat', B + '/shifts', B + '/memory', B + '/persona', B + '/bindings', B + '/ops'];

const must = {
  '#/overview': ['值守中', '网关', '机器人矩阵'],
  [B + '/chat']: ['会话', '发送'],
  '#/duty': ['值班台', '覆盖矩阵'],
  '#/memory': ['记忆库'],
  '#/ops': ['运维台'],
  '#/system': ['系统与日志'],
  [B + '/persona']: ['人设正文'],
  [B + '/bindings']: ['白名单群'],
  [B + '/shifts']: ['四班职责']
};

let bad = 0;
for (const route of routes) {
  const file = path.join(out, route.replace(/[^a-z0-9]+/gi, '_') + '.html');
  const prof = path.join(out, 'prof-' + Math.random().toString(36).slice(2));
  const r = spawnSync(chrome, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run',
    '--user-data-dir=' + prof, '--virtual-time-budget=6000', '--dump-dom',
    base + route], { encoding: 'buffer', timeout: 30000 });
  const dom = r.stdout && r.stdout.length ? r.stdout.toString('utf8') : '';
  fs.writeFileSync(file, dom);
  const app = dom.indexOf('<div id="app"');
  const text = app >= 0 ? dom.slice(app).replace(/<script[\s\S]*?<\/script>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ') : '';
  const title = (dom.match(/<title>([^<]*)<\/title>/) || [])[1] || '';
  const issues = [];
  if (!dom.length) issues.push('empty-dom');
  if (app < 0) issues.push('no-app');
  if (/undefined|NaN/.test(text)) issues.push('undefined-or-nan');
  if (/数据加载失败/.test(text)) issues.push('error-panel');
  (must[route] || []).forEach((k) => { if (!text.includes(k)) issues.push('missing:' + k); });
  if (/已读取 3 \/ 8/.test(text)) issues.push('stuck-loading');
  console.log((issues.length ? 'FAIL ' : 'PASS ') + route + ' | ' + title + ' | ' + text.slice(0, 110));
  if (issues.length) { console.log('     ' + issues.join(', ')); bad++; }
}
console.log(bad ? ('FAILED ' + bad) : 'ALL PASS');
process.exit(bad ? 1 : 0);
