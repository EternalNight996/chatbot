// 小橘 · Chatbot 总控台（chat-first UI）
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hm = (ts) => { if (!ts) return ''; const d = new Date(ts); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
const rel = (ts) => { if (!ts) return ''; const s = Math.floor((Date.now() - ts) / 1000); if (s < 60) return s + 's'; if (s < 3600) return Math.floor(s / 60) + 'm'; return Math.floor(s / 3600) + 'h'; };

// 验收用：页面自身错误收集，不依赖浏览器控制台。
window.__uiErrors = window.__uiErrors || [];
window.addEventListener('error', function (e) { window.__uiErrors.push(String((e && e.message) || e)); });
window.addEventListener('unhandledrejection', function (e) {
  const reason = e && e.reason;
  window.__uiErrors.push('unhandledrejection: ' + String((reason && reason.message) || reason || ''));
});

const SHIFT_NAMES = { xiaozao: '小早', xiaolv: '小绿', xiaomeng: '小梦', xiaofen: '小粉' };
const SHIFT_ORDER = ['xiaozao', 'xiaolv', 'xiaomeng', 'xiaofen'];
const CYBER_GF_SHA16 = 'e22fbfc3f63653cd';

const PLATFORM_ICON = { qq: 'qq', wechat: 'wechat', wecom: 'wecom', feishu: 'feishu', telegram: 'telegram', discord: 'discord' };
const PLATFORM_COLOR = { qq: '#12B7F5', wechat: '#07C160', wecom: '#2F7DFF', feishu: '#3370FF', telegram: '#229ED9', discord: '#5865F2', generic: '#8899aa' };
const PLATFORM_NAME = { qq: 'QQ', wechat: '微信', wecom: '企微', feishu: '飞书', telegram: 'TG', discord: 'DC', generic: '通用' };

const state = {
  bots: [], events: [], sessions: [], messages: [], revoke: { items: [], stats: {} },
  activeBotId: null, activeSession: null, view: 'workbench',
  ws: null, cfg: null, sheetBotId: null, wiz: { platform: null, mode: null },
  shift: null, mem: { persons: [], facts: [], runs: [] }, personas: [], ops: null,
  releases: null, releaseLog: null, tests: null,
  releaseTimer: null, testTimer: null,
};

async function api(path, opts) {
  const o = opts || {};
  const init = { method: o.method || 'GET', headers: { accept: 'application/json' } };
  if (o.body !== undefined) { init.headers['content-type'] = 'application/json'; init.body = JSON.stringify(o.body); }
  const res = await fetch(path, init);
  if (!res.ok) throw new Error((await res.text()).slice(0, 160) || ('HTTP ' + res.status));
  return res.json();
}

function confirmDialog(message) {
  return new Promise(function (resolve) {
    const mask = $('#confirmMask');
    if (!mask) return resolve(window.confirm(message));
    $('#confirmText').textContent = message;
    mask.hidden = false;
    const done = function (val) {
      mask.hidden = true;
      $('#confirmYes').removeEventListener('click', yes);
      $('#confirmNo').removeEventListener('click', no);
      resolve(val);
    };
    const yes = function () { done(true); };
    const no = function () { done(false); };
    $('#confirmYes').addEventListener('click', yes);
    $('#confirmNo').addEventListener('click', no);
  });
}

function toast(msg, bad) {
  let el = $('#toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; document.body.appendChild(el); }
  el.textContent = msg;
  el.className = 'toast show' + (bad ? ' bad' : '');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.className = 'toast'; }, 2600);
}

const ICONS = {
  qq: '<rect x="2.6" y="4.4" width="18.8" height="15.2" rx="4" fill="currentColor"/><text x="12" y="15.4" text-anchor="middle" font-size="8.4" font-weight="700" fill="#fff" font-family="Segoe UI,Microsoft YaHei,sans-serif">QQ</text>',
  wechat: '<rect x="2.6" y="4.4" width="18.8" height="15.2" rx="4" fill="currentColor"/><text x="12" y="15.4" text-anchor="middle" font-size="8.6" font-weight="700" fill="#fff" font-family="Segoe UI,Microsoft YaHei,sans-serif">微信</text>',
  wecom: '<rect x="2.6" y="4.4" width="18.8" height="15.2" rx="4" fill="currentColor"/><text x="12" y="15.4" text-anchor="middle" font-size="8.6" font-weight="700" fill="#fff" font-family="Segoe UI,Microsoft YaHei,sans-serif">企微</text>',
  feishu: '<rect x="2.6" y="4.4" width="18.8" height="15.2" rx="4" fill="currentColor"/><text x="12" y="15.4" text-anchor="middle" font-size="8.6" font-weight="700" fill="#fff" font-family="Segoe UI,Microsoft YaHei,sans-serif">飞书</text>',
  telegram: '<path d="M21.3 4.1 3.6 10.9c-1 .4-1 1.3-.2 1.6l4.3 1.3 1.6 5.1c.2.6.6.7 1.1.3l2.5-1.9 4.6 3.4c.7.5 1.3.2 1.5-.7l2.9-13.6c.2-1-.4-1.5-1.6-1.3ZM9.2 14.1l8.2-5.2c.4-.3.8-.1.5.2l-6.9 6.3-.3 3-1.5-4.3Z" fill="currentColor"/>',
  discord: '<path d="M18.9 5.6A15 15 0 0 0 15.2 4.4l-.5 1a13 13 0 0 0-5.4 0l-.5-1A15 15 0 0 0 5.1 5.6C2.7 9.1 2 12.5 2.3 15.9a15 15 0 0 0 4.5 2.3l.9-1.5c-.6-.2-1.2-.5-1.8-.9l.4-.3a10.7 10.7 0 0 0 9.4 0l.4.3c-.6.4-1.2.7-1.8.9l.9 1.5a15 15 0 0 0 4.5-2.3c.4-4-.7-7.4-2.8-10.3ZM8.6 13.7c-.9 0-1.6-.8-1.6-1.8s.7-1.8 1.6-1.8 1.6.8 1.6 1.8-.7 1.8-1.6 1.8Zm6.8 0c-.9 0-1.6-.8-1.6-1.8s.7-1.8 1.6-1.8 1.6.8 1.6 1.8-.7 1.8-1.6 1.8Z" fill="currentColor"/>',
  group: '<circle cx="9" cy="9" r="3.2" fill="currentColor"/><circle cx="16.5" cy="10.5" r="2.4" fill="currentColor"/><path d="M2.8 19c.6-3.2 3-5 6.2-5s5.6 1.8 6.2 5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  user: '<circle cx="12" cy="8" r="3.6" fill="currentColor"/><path d="M4.8 20c.7-4 3.6-6 7.2-6s6.5 2 7.2 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  send: '<path d="M3.4 11.2 20.6 4.3c.7-.3 1.3.4 1 1.1l-6.9 17.2c-.3.7-1.3.6-1.5-.1l-2-6.1-6.1-2c-.7-.2-.8-1.2-.1-1.5Z" fill="currentColor"/>',
  shield: '<path d="M12 2.6 20 6v6.2c0 5-3.4 8.3-8 9.2-4.6-.9-8-4.2-8-9.2V6l8-3.4Z" fill="currentColor"/>',
  trash: '<path d="M9 3h6l1 2h4v2H4V5h4l1-2Zm-3 6h12l-1 12H7L6 9Z" fill="currentColor"/>',
};
function icon(id, cls) {
  const body = ICONS[id] || ICONS.user;
  return '<svg class="ico ' + (cls || '') + '" viewBox="0 0 24 24">' + body + '</svg>';
}

// ------------------------------------------------------------------ bots
function dutyLabel(duty) {
  if (!duty) return '';
  if (typeof duty === 'string') return duty;
  const start = duty.start;
  const end = duty.end;
  if (start === undefined && end === undefined) return '';
  return String(start == null ? '' : start).padStart(2, '0') + ':00–' + String(end == null ? '' : end).padStart(2, '0') + ':00';
}

function renderBots() {
  const list = $('#botList');
  const real = state.bots.filter((b) => b.transport !== 'mock');
  const shown = real.length ? real : state.bots;
  $('#botCount').textContent = String(shown.length);
  if (!shown.length) {
    list.innerHTML = '<div class="empty">还没有机器人<br>点右上角「新建机器人」</div>';
    return;
  }
  const shiftCard = state.shift && (state.shift.group_card || state.shift.name);
  list.innerHTML = shown.map((b) => {
    const active = b.id === state.activeBotId ? ' active' : '';
    const working = b.work_state !== 'paused';
    const dutyText = dutyLabel(b.duty);
    const duty = dutyText ? '<em class="duty">值班 · ' + esc(dutyText) + '</em>' : '';
    const card = shiftCard && b.transport === 'onebot'
      ? '<div class="bot-card">群名片 · ' + esc(shiftCard) + '</div>'
      : '';
    const mode = b.mode === 'dream' ? '<em class="mode-dream">梦神</em>' : '';
    return '<div class="bot-row' + active + '" data-id="' + esc(b.id) + '">' +
      '<span class="avatar" style="background:' + (PLATFORM_COLOR[b.platform] || '#8899aa') + '22;color:' + (PLATFORM_COLOR[b.platform] || '#8899aa') + '">' + icon(PLATFORM_ICON[b.platform] || 'user') + '</span>' +
      '<div class="bot-meta"><div class="bot-name">' + esc(b.name) + mode + '</div>' +
      '<div class="bot-title">' + esc(b.title || PLATFORM_NAME[b.platform] || '') + duty + '</div>' + card + '</div>' +
      '<button class="switch ' + (working ? 'on' : '') + '" data-toggle="' + esc(b.id) + '" title="工作开关"></button>' +
      '<button class="del-btn" data-del="' + esc(b.id) + '" title="移除机器人">' + icon('trash') + '</button></div>';
  }).join('');
  $$('#botList .bot-row').forEach((row) => {
    row.addEventListener('click', (e) => {
      if (e.target.closest('[data-toggle]') || e.target.closest('[data-del]')) return;
      selectBot(row.getAttribute('data-id'));
    });
    row.addEventListener('dblclick', () => openSheet(row.getAttribute('data-id')));
  });
  $$('#botList [data-del]').forEach((btn) => {
    btn.addEventListener('click', async (e) => {
      e.stopPropagation();
      const id = btn.getAttribute('data-del');
      const bot = botById(id);
      if (!bot) return;
      if (!(await confirmDialog('移除「' + bot.name + '」？该机器人的会话与消息会一并删除。'))) return;
      try {
        await api('/api/bots/' + encodeURIComponent(id), { method: 'DELETE' });
        if (state.activeBotId === id) { state.activeBotId = null; state.activeSession = null; }
        toast('已移除 ' + bot.name);
        await loadBots();
        renderMessages(); renderChatHeader();
      } catch (err) { toast('移除失败：' + err.message, true); }
    });
  });
  $$('#botList [data-toggle]').forEach((btn) => {
    btn.addEventListener('click', async (e) => {
      e.stopPropagation();
      const id = btn.getAttribute('data-toggle');
      await api('/api/bots/' + encodeURIComponent(id) + '/work', { method: 'POST', body: { enabled: !btn.classList.contains('on') } });
      await loadBots();
    });
  });
}

async function loadBots() {
  const data = await api('/api/fleet/bots');
  state.bots = data.items || [];
  renderBots();
  if (!state.activeBotId) {
    const real = state.bots.filter((b) => b.transport !== 'mock');
    if (real.length) selectBot(real[0].id);
  }
}

function botById(id) { return state.bots.find((b) => b.id === id); }

async function selectBot(id) {
  state.activeBotId = state.activeBotId === id ? null : id;
  state.sessions = []; state.activeSession = null; state.messages = [];
  renderBots();
  renderMessages(); renderChatHeader(); renderDuty();
  if (state.activeBotId) {
    await loadSessions();
    if (state.sessions.length) setSession(state.sessions[0].session_id);
    else renderMessages();
    loadActivity();
  }
}

// --------------------------------------------------------------- sessions
async function loadSessions() {
  if (!state.activeBotId) { state.sessions = []; return; }
  try {
    const data = await api('/api/fleet/bots/' + encodeURIComponent(state.activeBotId) + '/chats');
    state.sessions = data.items || [];
  } catch (e) { state.sessions = []; }
  renderChatMenu();
  renderChatHeader();
}

function renderChatHeader() {
  const s = state.sessions.find((x) => x.session_id === state.activeSession);
  $('#chatName').textContent = s ? (s.kind === 'group' ? '群 · ' : '私聊 · ') + s.name : (state.activeBotId ? '选择会话' : '还没有会话');
  $('#chatSub').textContent = s ? (s.session_id + ' · ' + (s.count || 0) + ' 条事件') : '在左侧选一个机器人';
}

function setSession(sid) {
  state.activeSession = sid;
  renderChatHeader();
  renderChatMenu();
  loadMessages();
}

function cycleSession(delta) {
  if (!state.sessions.length) return;
  const i = Math.max(0, state.sessions.findIndex((s) => s.session_id === state.activeSession));
  const next = (i + delta + state.sessions.length) % state.sessions.length;
  setSession(state.sessions[next].session_id);
}

function renderChatMenu() {
  const menu = $('#chatMenu');
  menu.innerHTML = state.sessions.map((s) =>
    '<button class="menu-item' + (s.session_id === state.activeSession ? ' on' : '') + '" data-sid="' + esc(s.session_id) + '">' +
    icon(s.kind === 'group' ? 'group' : 'user') + '<span>' + esc(s.name) + '</span><em>' + (s.count || 0) + '</em></button>').join('') ||
    '<div class="empty">这个机器人还没有会话</div>';
  $$('#chatMenu .menu-item').forEach((btn) => {
    btn.addEventListener('click', () => { menu.hidden = true; setSession(btn.getAttribute('data-sid')); });
  });
}

// --------------------------------------------------------------- messages
async function loadMessages() {
  if (!state.activeSession) { state.messages = []; renderMessages(); return; }
  try {
    const data = await api('/api/chat/messages?session_id=' + encodeURIComponent(state.activeSession) + '&limit=120');
    state.messages = data.items || [];
  } catch (e) { state.messages = []; }
  renderMessages();
}

function renderMessages() {
  const box = $('#messages');
  if (!state.activeSession) {
    box.innerHTML = '<div class="empty big">选择一个会话开始对话</div>';
    return;
  }
  if (!state.messages.length) {
    box.innerHTML = '<div class="empty">这个会话还没有消息，在下面发一条试试</div>';
    return;
  }
  box.innerHTML = state.messages.map((m) => {
    const me = m.role === 'assistant';
    return '<div class="msg ' + (me ? 'me' : 'them') + '">' +
      (!me ? '<div class="msg-who">' + esc(m.sender || '成员') + '</div>' : '') +
      '<div class="bubble">' + esc(m.content || '') + '</div>' +
      '<div class="msg-time">' + hm(m.ts) + '</div></div>';
  }).join('');
  box.scrollTop = box.scrollHeight;
}

async function sendChat() {
  const input = $('#chatInput');
  const text = input.value.trim();
  if (!text || !state.activeSession) return;
  input.value = '';
  try {
    await api('/api/chat/send', { method: 'POST', body: { session_id: state.activeSession, text: text, bot_id: state.activeBotId } });
    await loadMessages();
  } catch (e) { toast('发送失败：' + e.message, true); input.value = text; }
}

// --------------------------------------------------------------- activity
async function loadActivity() {
  const params = new URLSearchParams({ limit: '40' });
  if (state.activeBotId) params.set('bot_id', state.activeBotId);
  try {
    const data = await api('/api/observe/events?' + params.toString());
    state.events = (data.items || []).slice().reverse();
  } catch (e) { state.events = []; }
  renderActivity();
}

function eventLine(ev) {
  const p = ev.payload || {};
  if (ev.kind === 'message.received') return (p.user && p.user.name ? p.user.name + ': ' : '') + (p.text || '');
  if (ev.kind === 'message.sent') return (p.text || '');
  if (ev.kind === 'llm.call.completed') return 'AI 回复 · ' + (p.latency_ms || 0) + 'ms · ' + (p.reply || '');
  if (ev.kind === 'message.recalled') return '撤回 · ' + ((p.user && p.user.name) || '');
  return (p.reason || p.text || '');
}

function renderActivity() {
  const box = $('#activity');
  if (!state.events.length) { box.innerHTML = '<div class="empty">等待动态…</div>'; return; }
  box.innerHTML = state.events.slice(0, 60).map((ev) =>
    '<div class="act-row"><span class="act-kind">' + esc(ev.kind) + '</span>' +
    '<span class="act-text">' + esc(eventLine(ev)) + '</span>' +
    '<span class="act-time">' + hm(ev.ts) + '</span></div>').join('');
}

function pushEvent(ev) {
  if (state.activeBotId && ev.bot_id && ev.bot_id !== state.activeBotId) return;
  state.events.unshift(ev);
  if (state.events.length > 150) state.events.length = 150;
  renderActivity();
  if (ev.kind === 'message.received' || ev.kind === 'llm.call.completed') {
    loadMessages();
    loadSessions();
  }
}

// ---------------------------------------------------------------- revoke
async function loadRevoke() {
  try { state.revoke = await api('/api/antirevoke?limit=100'); } catch (e) { state.revoke = { items: [], stats: {} }; }
  const items = state.revoke.items || [];
  const stats = state.revoke.stats || {};
  $('#revokeMeta').textContent = '共 ' + (stats.total || 0) + ' 条 · 已留档 ' + (stats.archived || 0);
  const list = $('#revokeList');
  if (!items.length) { list.innerHTML = '<div class="empty">还没有撤回记录</div>'; return; }
  list.innerHTML = items.map((r) =>
    '<article class="revoke-row"><div class="avatar">' + icon(PLATFORM_ICON[r.platform] || 'shield') + '</div>' +
    '<div><div class="who">' + esc(r.name || r.bot_id) + ' · ' + esc(r.sender || '') + ' · ' + esc(r.session_id || '') + '</div>' +
    '<div class="content">' + esc(r.content || '') + '</div></div>' +
    '<div class="meta">' + rel(r.recalled_at) + '</div></article>').join('');
}

// -------------------------------------------------------------- settings
async function loadSettings() {
  try { state.cfg = await api('/api/config'); } catch (e) { state.cfg = null; }
  let ai = {};
  try { ai = await api('/api/ai/config'); } catch (e) { ai = {}; }
  state.ai = ai;
  try { state.providers = (await api('/api/ai/providers')).items || []; } catch (e) { state.providers = []; }
  state.provider = ai.provider || 'deepseek';
  renderProviders();
  if ($('#aiBase')) $('#aiBase').value = ai.base || '';
  if ($('#aiModel')) $('#aiModel').value = ai.model || '';
  setKeyField(ai.key_hint || '');
  if ($('#aiStatus')) $('#aiStatus').textContent = ai.has_key ? ('已配置密钥 · ' + (ai.provider || '')) : '尚未配置密钥';
  try {
    const lc = await api('/api/ai/last_call');
    const last = lc.last || {};
    if ($('#aiLastCall')) {
      $('#aiLastCall').textContent = last.response_model
        ? ('最近一次调用：' + last.response_model + ' · ' + (last.response_id || '').slice(0, 8) + ' · ' + new Date(last.ts || Date.now()).toLocaleTimeString())
        : '最近一次调用：暂无';
    }
  } catch (e) { /* ignore */ }
  if ($('#cfgAiEnabled')) $('#cfgAiEnabled').checked = !!ai.enabled;
  if ($('#cfgMention')) $('#cfgMention').checked = !!ai.require_mention;
  if ($('#cfgCooldown')) $('#cfgCooldown').value = ai.cooldown ?? 8;
  if ($('#cfgMaxTokens')) $('#cfgMaxTokens').value = ai.max_tokens ?? 300;
  const pr = ai.proactive || {};
  if ($('#aiProactive')) $('#aiProactive').checked = !!pr.enabled;
  if ($('#aiProactiveInterval')) $('#aiProactiveInterval').value = pr.interval ?? 60;
  if ($('#aiProactiveSessions')) $('#aiProactiveSessions').value = pr.sessions || '';
  if ($('#aiProactivePrompt')) $('#aiProactivePrompt').value = pr.prompt || '';
  if ($('#cfgGateway')) $('#cfgGateway').textContent = JSON.stringify((state.cfg || {}).gateway || {}, null, 1).slice(0, 900);
  renderWbModel();
  loadStrategies();
  loadInsights();
  loadLogs();
  renderRoleTemplates();
  try {
    const rl = await api('/api/roles');
    state.roles = rl.items || [];
  } catch (e) { state.roles = []; }
  loadDriver();
  renderDuty();
}

function renderProviders() {
  const box = $('#providerGrid');
  if (!box) return;
  const groups = ['国内', '聚合', '海外', '本地', '其他'];
  box.innerHTML = groups.map(function (g) {
    const list = (state.providers || []).filter(function (p) { return (p.group || '其他') === g; });
    if (!list.length) return '';
    return '<div class="prov-group"><div class="prov-title">' + g + '</div><div class="prov-row">' + list.map(function (p) {
      const keyTag = p.builtin
        ? '<i class="prov-key local">内置 · 无需密钥</i>'
        : (p.has_key
          ? '<i class="prov-key">外部 · 已配置 ' + esc(p.key_hint || '****') + '</i>'
          : '<i class="prov-key none">外部 · 未配置</i>');
      return '<button class="prov-card' + (p.id === state.provider ? ' on' : '') + '" data-provider="' + p.id + '">' +
        '<b>' + esc(p.name) + '</b><span>' + esc(p.model || '') + '</span>' + keyTag + '</button>';
    }).join('') + '</div></div>';
  }).join('');
  const dl = $('#aiModelList');
  if (dl) {
    const cur = (state.providers || []).find(function (p) { return p.id === state.provider; });
    dl.innerHTML = ((cur && cur.models) || []).map(function (m) { return '<option value="' + esc(m) + '"></option>'; }).join('');
    const hint = $('#aiKeyHint');
    if (hint && cur) {
      hint.textContent = cur.key_url
        ? ('密钥申请：' + cur.key_url)
        : (cur.id === 'ollama' || cur.id === 'custom' ? '本地/自定义端点通常无需密钥' : '');
    }
  }
  $$('#providerGrid .prov-card').forEach(function (btn) {
    btn.addEventListener('click', function () {
      const p = (state.providers || []).find(function (x) { return x.id === btn.getAttribute('data-provider'); });
      if (!p) return;
      state.provider = p.id;
      renderProviders();
      if (p.base && $('#aiBase')) $('#aiBase').value = p.base;
      if (p.model && $('#aiModel')) $('#aiModel').value = p.model;
      setKeyField(p.key_hint || '');
    });
  });
}

function setKeyField(hint) {
  const el = $('#aiKey');
  if (!el) return;
  el.value = hint || '';
  el.readOnly = !!hint;
  el.type = hint ? 'text' : 'password';
  el.dataset.hint = hint || '';
  el.placeholder = hint ? '已保存，点一下可更换' : '贴 API Key';
}

function fieldValue(id) {
  const el = document.getElementById(id);
  return el && 'value' in el ? String(el.value || '') : '';
}

function fieldChecked(id, fallback) {
  const el = document.getElementById(id);
  return el ? !!el.checked : !!fallback;
}

async function saveSettings(silent) {
  const base = fieldValue('aiBase').trim();
  const model = fieldValue('aiModel').trim();
  if (!base || !model) return toast('先选一个模型厂商（Base URL / 模型不能为空）', true);
  const body = {
    llm_provider: state.provider || 'deepseek',
    llm_base: base,
    llm_model: model,
    ai_enabled: fieldChecked('cfgAiEnabled', true),
    ai_cooldown: Number(fieldValue('cfgCooldown') || 0),
    ai_require_mention: fieldChecked('cfgMention', true),
    ai_max_tokens: Number(fieldValue('cfgMaxTokens') || 300),
    ai_proactive_enabled: fieldChecked('aiProactive', false),
    ai_proactive_interval: Number(fieldValue('aiProactiveInterval') || 60),
    ai_proactive_sessions: fieldValue('aiProactiveSessions').trim(),
    ai_proactive_prompt: fieldValue('aiProactivePrompt'),
  };
  const key = fieldValue('aiKey').trim();
  if (key && key.indexOf('****') === -1) body.llm_key = key;
  try {
    await api('/api/ai/config', { method: 'PUT', body: body });
    toast(silent ? '已保存并生效' : '设置已保存');
    if (key && $('#aiKey')) $('#aiKey').value = '';
    await loadSettings();
  } catch (e) { toast('保存失败：' + e.message, true); }
}

async function testAi() {
  const status = $('#aiStatus');
  if (status) status.textContent = '测试中…';
  try {
    const typed = fieldValue('aiKey').trim();
    const r = await api('/api/ai/test', { method: 'POST', body: {
      provider: state.provider || '',
      base: fieldValue('aiBase').trim(),
      model: fieldValue('aiModel').trim(),
      key: typed.indexOf('****') === -1 ? typed : '',
    }});
    if (status) status.textContent = '连通 · ' + (r.latency_ms || 0) + 'ms · ' + (r.model || '') + ' · ' + (r.reply || '').slice(0, 40);
    toast('模型可用');
  } catch (e) {
    if (status) status.textContent = '测试失败：' + e.message;
    toast('模型不可用', true);
  }
}

async function testProactive() {
  try {
    const r = await api('/api/ai/proactive/test', { method: 'POST', body: {} });
    toast('已发送主动消息：' + (r.text || '').slice(0, 30));
  } catch (e) { toast('试发失败：' + e.message, true); }
}

async function loadDriver() {
  try {
    const d = await api('/api/driver/status');
    state.driver = d;
    if ($('#driverInfo')) {
      $('#driverInfo').textContent = [
        '已安装: ' + (d.installed ? '是' : '否'),
        '运行中: ' + (d.gateway && d.gateway.running ? '是' : '否'),
        '版本: ' + (d.version || '-'),
        '大小: ' + (d.size_mb ? d.size_mb + ' MB' : '-'),
        '路径: ' + (d.path || '-'),
        '内置载荷: ' + (d.bundled ? '有' : '无'),
        '接口: :' + d.http_port + ' / ws ' + d.ws_port,
      ].join('\n');
    }
    if ($('#drvAuto')) $('#drvAuto').checked = !!d.auto_start;

  } catch (e) {
    if ($('#driverInfo')) $('#driverInfo').textContent = '驱动状态不可用：' + e.message;
  }
}

const DRIVER_LABEL = {
  start: ['启动', '启动中…'],
  stop: ['停止', '停止中…'],
  refresh: ['刷新', '刷新中…'],
  install: ['一键安装并启动', '安装中…'],
  uninstall: ['卸载', '卸载中…'],
};

async function driverAction(kind) {
  const btn = { start: '#drvStart', stop: '#drvStop', refresh: '#drvRefresh', install: '#drvInstallStart', uninstall: '#drvUninstall' }[kind];
  const el = btn ? document.querySelector(btn) : null;
  const labels = DRIVER_LABEL[kind] || ['', ''];
  if (el) { el.disabled = true; el.textContent = labels[1]; }
  try {
    if (kind === 'start') await api('/api/gateway/start', { method: 'POST' });
    if (kind === 'stop') await api('/api/gateway/stop', { method: 'POST' });
    if (kind === 'install') {
      await api('/api/driver/install', { method: 'POST', body: {} });
      await api('/api/gateway/start', { method: 'POST' });
    }
    if (kind === 'uninstall') {
      if (!(await confirmDialog('卸载会删除整个 SnowLuma 驱动目录，确定？'))) return;
      await api('/api/driver/uninstall', { method: 'POST', body: { confirm: true } });
    }
    await loadDriver();
    toast({ start: '驱动已启动', stop: '驱动已停止', refresh: '已刷新', install: '驱动已安装并启动', uninstall: '驱动已卸载' }[kind] || '完成');
  } catch (e) {
    toast('操作失败：' + e.message, true);
  } finally {
    if (el) { el.disabled = false; el.textContent = labels[0]; }
  }
}

async function saveDriverAuto() {
  try {
    await api('/api/driver/config', { method: 'PUT', body: { auto_start: $('#drvAuto').checked } });
    toast('已保存');
    await loadDriver();
  } catch (e) { toast('保存失败：' + e.message, true); }
}

function switchSettingsPane(pane) {
  $$('#settingsNav button').forEach(function (b) { b.classList.toggle('on', b.getAttribute('data-pane') === pane); });
  $$('.settings-body .pane').forEach(function (p) { p.classList.toggle('on', p.getAttribute('data-pane') === pane); });
}

async function loadOfficialStatus() {
  try {
    const st = await api('/api/official/status');
    const el = $('#offStatus');
    if (!el) return;
    if (st.configured) {
      el.textContent = '已配置 ' + (st.app_id || '') + ' · ' + (st.connected ? '已连接' : '未连接') + (st.sandbox ? ' · 沙箱' : '');
    } else {
      el.textContent = '未配置（官方通道未启用）';
    }
  } catch (e) { /* ignore */ }
}

async function saveOfficial() {
  const appId = $('#offAppId').value.trim();
  const secret = $('#offSecret').value.trim();
  if (!appId || !secret) return toast('AppID 与 Secret 都要填', true);
  try {
    const r = await api('/api/official/config', { method: 'PUT', body: { app_id: appId, secret, sandbox: $('#offSandbox').checked } });
    toast('官方通道已保存，正在连接…');
    $('#offStatus').textContent = JSON.stringify(r.status || {});
    await loadOfficialStatus();
    await loadBots();
  } catch (e) { toast('保存失败：' + e.message, true); }
}

async function testOfficial() {
  const appId = $('#offAppId').value.trim();
  const secret = $('#offSecret').value.trim();
  if (!appId || !secret) return toast('先填 AppID/Secret', true);
  try {
    const r = await api('/api/official/test', { method: 'POST', body: { app_id: appId, secret } });
    if (r.ok) { toast('凭据有效：' + ((r.bot && (r.bot.username || r.bot.nick)) || '已获取 token')); $('#offStatus').textContent = JSON.stringify(r.bot || {}).slice(0, 300); }
    else { toast('测试失败：' + (r.error || r.status), true); $('#offStatus').textContent = (r.error || '') + ' ' + JSON.stringify(r.bot || {}).slice(0, 200); }
  } catch (e) { toast('测试失败：' + e.message, true); }
}

function renderBotSettings() {
  const bot = botById(state.activeBotId);
  const info = $('#botInfo');
  if (!info) return;
  if (!bot) {
    info.textContent = '先在「对话」里选一个机器人';
    $('#botGroups').innerHTML = '';
    return;
  }
  info.textContent = bot.name + ' · ' + (bot.mode === 'dream' ? '梦神模式' : '官方') + ' · ' + (PLATFORM_NAME[bot.platform] || bot.platform) + ' · ' + (bot.transport || 'mock');
  const cfg = bot.config || {};
  const names = cfg.group_names || {};
  const groups = cfg.groups || [];
  $('#botGroups').innerHTML = groups.length
    ? groups.map(function (g) { return '<span class="chat-chip">' + esc(names[String(g)] || String(g)) + '</span>'; }).join('')
    : '<span class="hint">还没有同步到群</span>';
  $('#botAnti').textContent = '防撤回：' + (bot.antirevoke_enabled ? '开' : '关');
  $('#botWork').textContent = '工作：' + (bot.work_state === 'paused' ? '关' : '开');
}

function renderDuty() {
  renderBotSettings();
  const bot = botById(state.activeBotId);
  const el = $('#cfgDuty');
  if (el) el.textContent = bot ? (bot.name + ' · 值班 ' + (bot.duty || '未安排') + (bot.duty_since ? '（自 ' + hm(bot.duty_since) + '）' : '')) : '先在左侧选一个机器人';
  const input = $('#dutyInput');
  if (input && bot) input.value = bot.duty || '';
  const sheetDuty = $('#sheetDuty');
  if (sheetDuty && bot && state.sheetBotId === bot.id) sheetDuty.value = bot.duty || '';
}

async function saveDuty() {
  if (!state.activeBotId) return toast('先选机器人', true);
  const duty = $('#dutyInput').value.trim();
  try {
    await api('/api/fleet/bots/' + encodeURIComponent(state.activeBotId) + '/duty', { method: 'POST', body: { duty } });
    toast(duty ? '已交接给 ' + duty : '已清空值班');
    await loadBots();
  } catch (e) { toast('交接失败：' + e.message, true); }
}

// ----------------------------------------------------------------- sheet
async function openSheet(botId) {
  const bot = botById(botId);
  if (!bot) return;
  state.sheetBotId = botId;
  $('#sheetName').textContent = bot.name;
  $('#sheetSub').textContent = (bot.mode === 'dream' ? '梦神模式' : '官方机器人') + ' · ' + (PLATFORM_NAME[bot.platform] || bot.platform) + ' · ' + bot.status;
  $('#sheetTitle').value = bot.name;
  $('#sheetPersona').value = bot.persona || '';
  $('#sheetDuty').value = bot.duty || '';
  $('#sheet').hidden = false;
  $('#backdrop').hidden = false;
}

function closeSheet() {
  $('#sheet').hidden = true;
  $('#backdrop').hidden = true;
  state.sheetBotId = null;
}

async function saveSheet() {
  const id = state.sheetBotId;
  if (!id) return;
  const name = $('#sheetTitle').value.trim();
  const persona = $('#sheetPersona').value;
  const duty = $('#sheetDuty').value.trim();
  try {
    if (name) await api('/api/bots/' + encodeURIComponent(id), { method: 'PATCH', body: { name } });
    if (persona) await api('/api/bots/' + encodeURIComponent(id) + '/persona', { method: 'POST', body: { text: persona } });
    await api('/api/fleet/bots/' + encodeURIComponent(id) + '/duty', { method: 'POST', body: { duty } });
    toast('已保存');
    closeSheet();
    await loadBots();
  } catch (e) { toast('保存失败：' + e.message, true); }
}

// ---------------------------------------------------------------- wizard
// ------------------------------------------------------- chat settings
function renderRoleTemplates() {
  const box = document.getElementById('roleTemplates');
  if (!box) return;
  const roles = state.roles || [];
  box.innerHTML = roles.map(function (r) {
    return '<div class="strategy-card">' +
      '<div class="strategy-head"><b>' + esc(r.name) + '</b><span class="dim">' + esc(r.title || '') + '</span></div>' +
      '<p class="hint">' + esc(r.desc || '') + '</p>' +
      '<p class="hint">被动：' + esc(r.passive) + ' · 主动：' + esc(r.proactive) +
      ' · 值班：' + ((r.duty && r.duty.start) ?? 9) + '–' + ((r.duty && r.duty.end) ?? 23) + ' 点</p>' +
    '</div>';
  }).join('');
}

async function loadInsights() {
  let data = null;
  try { data = await api('/api/insights?days=7'); } catch (e) { data = null; }
  const cards = document.getElementById('insightCards');
  if (!cards) return;
  if (!data) { cards.textContent = '看板加载失败'; return; }
  const t = data.totals || {};
  const items = [
    ['收到消息', t.received || 0],
    ['发出消息', t.sent || 0],
    ['AI 调用', t.llm_calls || 0],
    ['策略命中', t.strategy_hits || 0],
    ['公告', t.announcements || 0],
    ['平均延迟', (t.avg_latency_ms || 0) + 'ms'],
  ];
  cards.innerHTML = items.map(function (it) {
    return '<div class="insight-card"><span>' + it[0] + '</span><b>' + it[1] + '</b></div>';
  }).join('');
  const daily = data.daily || [];
  const max = Math.max(1, ...daily.map(function (d) { return Math.max(d.in, d.out); }));
  const box = document.getElementById('insightDaily');
  if (box) {
    box.innerHTML = daily.length
      ? daily.map(function (d) {
          return '<div class="bar-row"><span class="bar-day">' + esc(d.day) + '</span>' +
            '<div class="bar in" style="width:' + Math.round(d.in / max * 100) + '%" title="收到 ' + d.in + '"></div>' +
            '<div class="bar out" style="width:' + Math.round(d.out / max * 100) + '%" title="发出 ' + d.out + '"></div>' +
            '<span class="bar-num">' + d.in + '/' + d.out + '</span></div>';
        }).join('')
      : '<p class="hint">近 7 天没有数据</p>';
  }
  const list = document.getElementById('insightStrategies');
  if (list) {
    list.innerHTML = (data.strategies || []).length
      ? '<h3 class="dim">策略命中</h3>' + data.strategies.map(function (s) {
          return '<div class="insight-line"><span>' + esc(s.id) + '</span><b>' + s.count + '</b></div>';
        }).join('')
      : '';
  }
  const models = document.getElementById('insightModels');
  if (models) {
    models.innerHTML = (data.models || []).length
      ? '<h3 class="dim">模型分布</h3>' + data.models.map(function (m) {
          return '<div class="insight-line"><span>' + esc(m.model) + '</span><b>' + m.count + '</b></div>';
        }).join('')
      : '';
  }
}

let logTimer = null;
let logClearedAt = 0;

async function loadLogs() {
  const box = document.getElementById('logList');
  if (!box) return;
  if (document.getElementById('logPause') && document.getElementById('logPause').checked) return;
  const level = (document.getElementById('logLevel') || {}).value || '';
  let data = null;
  try {
    data = await api('/api/logs?limit=300&level=' + encodeURIComponent(level) + '&since=' + logClearedAt);
  } catch (e) {
    box.innerHTML = '<div class="empty">日志接口不可用：' + esc(e.message) + '</div>';
    return;
  }
  const items = data.items || [];
  if (!items.length) { box.innerHTML = '<div class="empty">暂无日志</div>'; return; }
  box.innerHTML = items.map(function (it) {
    const t = new Date(it.ts).toLocaleTimeString();
    return '<div class="log-row lvl-' + esc(it.level) + '">' +
      '<span class="log-time">' + t + '</span>' +
      '<span class="log-level">' + esc(it.level) + '</span>' +
      '<span class="log-src">' + esc((it.logger || '').replace('ccp.', '')) + '</span>' +
      '<span class="log-msg">' + esc(it.msg) + '</span></div>';
  }).join('');
  box.scrollTop = box.scrollHeight;
  const meta = document.getElementById('logMeta');
  if (meta) meta.textContent = items.length + ' 条 · 自动刷新 3s';
}

function startLogTimer() {
  if (logTimer) return;
  logTimer = setInterval(function () {
    const view = document.getElementById('viewLogs');
    if (view && !view.hidden) loadLogs();
  }, 3000);
}

async function loadStrategies() {
  try {
    const data = await api('/api/strategies');
    state.strategies = data.items || [];
  } catch (e) { state.strategies = []; }
  const box = document.getElementById('strategyList');
  if (!box) return;
  box.innerHTML = (state.strategies || []).map(function (s) {
    const kind = s.kind === 'proactive' ? '主动' : '被动';
    return '<div class="strategy-card" data-sid="' + esc(s.id) + '">' +
      '<div class="strategy-head"><b>' + esc(s.name) + '</b><span class="dim">' + kind + '</span></div>' +
      '<p class="hint">' + esc(s.desc || '') + '</p>' +
      '<div class="form-2">' +
        '<label class="field"><span>冷却(秒)</span><input data-k="cooldown_s" type="number" value="' + (s.cooldown_s || 0) + '" /></label>' +
        '<label class="field"><span>概率</span><input data-k="prob" type="number" step="0.01" min="0" max="1" value="' + (s.prob ?? 1) + '" /></label>' +
        '<label class="field"><span>每小时上限</span><input data-k="hourly_cap" type="number" value="' + (s.hourly_cap || 0) + '" /></label>' +
        '<label class="field"><span>每日上限</span><input data-k="daily_cap" type="number" value="' + (s.daily_cap || 0) + '" /></label>' +
      '</div>' +
      '<label class="field"><span>生效时段（如 8-23，留空全天）</span><input data-k="active_hours" value="' + esc(s.active_hours || '') + '" /></label>' +
      '<button class="btn" data-save="' + esc(s.id) + '">保存</button>' +
      '</div>';
  }).join('');
  $$('#strategyList [data-save]').forEach(function (btn) {
    btn.addEventListener('click', async function () {
      const card = btn.closest('.strategy-card');
      const sid = btn.getAttribute('data-save');
      const body = {};
      card.querySelectorAll('[data-k]').forEach(function (inp) {
        const k = inp.getAttribute('data-k');
        body[k] = (k === 'prob') ? Number(inp.value) : (k === 'active_hours' ? inp.value : Number(inp.value || 0));
      });
      try {
        await api('/api/strategies/' + encodeURIComponent(sid), { method: 'PUT', body: body });
        toast('策略已保存');
        await loadStrategies();
      } catch (e) { toast('保存失败：' + e.message, true); }
    });
  });
}

function renderWbModel() {
  const sel = $('#wbModel');
  if (!sel) return;
  const bot = botById(state.activeBotId);
  const cfg = (bot && bot.config) || {};
  const curProv = cfg.llm_provider || (state.ai && state.ai.provider) || (state.shift && state.shift.provider) || '';
  const curModel = cfg.llm_model || (state.ai && state.ai.model) || '';
  const locals = (state.providers || []).filter(function (p) { return p.builtin; });
  const externals = (state.providers || []).filter(function (p) { return !p.builtin; });
  const opts = [];
  const seen = {};
  function pushOption(provider, model, label) {
    const value = provider + '|' + model;
    if (!provider || !model || seen[value]) return;
    seen[value] = true;
    const selected = provider === curProv && model === curModel;
    opts.push('<option value="' + esc(value) + '"' + (selected ? ' selected' : '') + '>' + label + '</option>');
  }
  locals.forEach(function (p) {
    (p.models && p.models.length ? p.models : [p.model]).forEach(function (m) {
      pushOption(p.id, m, '内置 · ' + esc(p.name) + (m ? ' · ' + esc(m) : ''));
    });
  });
  externals.forEach(function (p) {
    if (!p.has_key && !p.active) return;
    const models = p.models && p.models.length ? p.models : [p.model];
    models.forEach(function (m) {
      pushOption(p.id, m, (p.active ? '当前 · ' + esc(p.id) : '外部 · ' + esc(p.name)) + ' · ' + esc(m || ''));
    });
  });
  if (curProv && curModel) {
    pushOption(curProv, curModel, '当前在用 · ' + esc(curProv) + ' · ' + esc(curModel));
  }
  sel.innerHTML = opts.join('') || '<option value="">未配置可用模型</option>';
  if (curProv && curModel) {
    for (let i = 0; i < sel.options.length; i += 1) {
      if (sel.options[i].value === curProv + '|' + curModel) { sel.selectedIndex = i; break; }
    }
  }
  const hint = $('#wbModelHint');
  if (hint) hint.textContent = curModel ? ('当前 ' + curProv + ' · ' + curModel) : '未配置';
  sel.title = curModel ? ('当前模型：' + curProv + ' · ' + curModel) : '未配置模型';
}

async function openChatSettings() {
  const bot = botById(state.activeBotId);
  const sid = state.activeSession;
  $('#chatSheetSub').textContent = sid || '未选择会话';
  $('#chatSheet').hidden = false;
  $('#backdrop').hidden = false;
  if (sid) {
    try {
      const st = await api('/api/chat/settings?session_id=' + encodeURIComponent(sid));
      $('#csAi').checked = !!st.ai_enabled;
      $('#csPrompt').value = st.prompt || '';
    } catch (e) { /* ignore */ }
  }
  if (bot) {
    loadChatAccounts(bot);
    loadChatModels(bot);
    loadChatStrategies(bot);
    loadChatRoles(bot);
    loadChatAnnounce(bot);
    $('#csBotInfo').textContent = bot.name + ' · ' + (bot.mode === 'dream' ? '梦神模式' : '官方') + ' · ' + (PLATFORM_NAME[bot.platform] || bot.platform);
    $('#csPersona').value = bot.persona || '';
    $('#csDuty').value = bot.duty || '';
    $('#csAnti').textContent = '防撤回：' + (bot.antirevoke_enabled ? '开' : '关');
    $('#csWork').textContent = '工作：' + (bot.work_state === 'paused' ? '关' : '开');
  }
}

async function saveChatSettings() {
  if (!state.activeSession) return toast('先选会话', true);
  try {
    await api('/api/chat/settings', { method: 'PUT', body: {
      session_id: state.activeSession,
      ai_enabled: $('#csAi').checked,
      prompt: $('#csPrompt').value,
    }});
    toast('会话设置已保存');
  } catch (e) { toast('保存失败：' + e.message, true); }
}

function loadChatStrategies(bot) {
  const p = $('#csPassiveStrategy');
  const a = $('#csProactiveStrategy');
  if (!p || !a) return;
  const list = state.strategies || [];
  const cfg = (bot && bot.config) || {};
  const curP = cfg.strategy_passive || ((state.ai && state.ai.require_mention === false) ? 'open' : 'mention');
  const curA = cfg.strategy_proactive || 'off';
  const passives = list.filter(function (s) { return s.kind !== 'proactive'; });
  const proactives = list.filter(function (s) { return s.kind === 'proactive'; });
  p.innerHTML = passives.map(function (s) {
    return '<option value="' + esc(s.id) + '"' + (s.id === curP ? ' selected' : '') + '>' + esc(s.name) + '</option>';
  }).join('');
  a.innerHTML = '<option value="off"' + (curA === 'off' ? ' selected' : '') + '>关闭（不主动）</option>' +
    proactives.map(function (s) {
      return '<option value="' + esc(s.id) + '"' + (s.id === curA ? ' selected' : '') + '>' + esc(s.name) + '</option>';
    }).join('');
}

function loadChatAnnounce(bot) {
  const cfg = (bot && bot.config) || {};
  const plan = cfg.announce || {};
  if ($('#csAnnEnabled')) $('#csAnnEnabled').checked = !!plan.enabled;
  if ($('#csAnnTime')) $('#csAnnTime').value = plan.time || '09:00';
  if ($('#csAnnSessions')) $('#csAnnSessions').value = (plan.sessions || []).join(',');
  if ($('#csAnnounce') && plan.text) $('#csAnnounce').value = plan.text;
}

function loadChatRoles(bot) {
  const sel = $('#csRole');
  if (!sel) return;
  const cfg = (bot && bot.config) || {};
  const cur = cfg.role_id || '';
  const roles = state.roles || [];
  sel.innerHTML = '<option value="">无（自定义）</option>' + roles.map(function (r) {
    return '<option value="' + esc(r.id) + '"' + (r.id === cur ? ' selected' : '') + '>' + esc(r.name) + ' — ' + esc(r.desc || '') + '</option>';
  }).join('');
  const duty = cfg.duty || {};
  if ($('#csDutyStart')) $('#csDutyStart').value = duty.start ?? 9;
  if ($('#csDutyEnd')) $('#csDutyEnd').value = duty.end ?? 23;
}

function loadChatModels(bot) {
  const sel = $('#csModel');
  if (!sel) return;
  const globalModel = (state.ai && state.ai.model) || '';
  const cur = (state.providers || []).find(function (p) { return p.id === state.provider; });
  const models = ((cur && cur.models) || []).slice();
  const chosen = (bot.config && bot.config.llm_model) || '';
  if (chosen && models.indexOf(chosen) === -1) models.unshift(chosen);
  if (!chosen && globalModel && models.indexOf(globalModel) === -1) models.unshift(globalModel);
  sel.innerHTML = '<option value="">跟随全局（' + esc(globalModel || '默认') + '）</option>' +
    models.map(function (m) {
      return '<option value="' + esc(m) + '"' + (m === chosen ? ' selected' : '') + '>' + esc(m) + '</option>';
    }).join('');
  const hint = $('#csModelHint');
  if (hint) hint.textContent = chosen ? ('当前固定：' + chosen) : ('当前跟随全局：' + (globalModel || '未设置'));
}

async function loadChatAccounts(bot) {
  const sel = $('#csAccount');
  if (!sel) return;
  sel.innerHTML = '<option>检测中…</option>';
  try {
    const data = await api('/api/qq/accounts');
    const items = data.items || [];
    if (!items.length) { sel.innerHTML = '<option value="">未检测到已登录 QQ</option>'; return; }
    const current = (bot.config && (bot.config.uin || bot.config.self_id)) || '';
    sel.innerHTML = items.map(function (a) {
      const on = a.uin === current ? ' selected' : '';
      return '<option value="' + esc(a.uin) + '"' + on + '>' + esc(a.nickname || a.uin) + '（' + esc(a.uin) + '）' + (a.injected ? ' · 已注入' : '') + '</option>';
    }).join('');
  } catch (e) { sel.innerHTML = '<option value="">账号检测失败</option>'; }
}

async function switchChatAccount() {
  const bot = botById(state.activeBotId);
  const uin = $('#csAccount') && $('#csAccount').value;
  if (!bot || !uin) return toast('先选择账号', true);
  if (!await confirmDialog('把「' + bot.name + '」切换到 QQ ' + uin + '？会重新注入该账号。')) return;
  try {
    const r = await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/account', { method: 'POST', body: { uin } });
    toast(r.groups_synced ? '已切换并同步群列表' : '已切换（群列表未同步，请手动点「同步账号/群」）', !r.groups_synced);
    await loadBots();
    openChatSettings();
  } catch (e) { toast('切换失败：' + e.message, true); }
}

async function saveChatBot() {
  const bot = botById(state.activeBotId);
  if (!bot) return toast('先选机器人', true);
  try {
    const persona = $('#csPersona').value;
    if (persona && persona !== bot.persona) {
      await api('/api/bots/' + encodeURIComponent(bot.id) + '/persona', { method: 'POST', body: { text: persona } });
    }
    await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/duty', { method: 'POST', body: { duty: $('#csDuty').value.trim() } });
    const dutyStart = $('#csDutyStart');
    const dutyEnd = $('#csDutyEnd');
    if (dutyStart && dutyEnd) {
      await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/duty', { method: 'POST', body: { start: Number(dutyStart.value || 9), end: Number(dutyEnd.value || 23) } });
    }
    const modelSel = $('#csModel');
    if (modelSel) {
      await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/model', { method: 'POST', body: { model: modelSel.value } });
    }
    toast('机器人设置已保存');
    await loadBots();
  } catch (e) { toast('保存失败：' + e.message, true); }
}

async function closeChatSheet() {
  $('#chatSheet').hidden = true;
  $('#backdrop').hidden = true;
}

// ---------------------------------------------------------- friends menu
async function loadFriends() {
  const menu = $('#friendsMenu');
  if (!state.activeBotId) { menu.innerHTML = '<div class="empty">先选机器人</div>'; menu.hidden = false; return; }
  menu.innerHTML = '<div class="empty">加载中…</div>';
  menu.hidden = false;
  try {
    const data = await api('/api/qq/friends?bot_id=' + encodeURIComponent(state.activeBotId));
    const items = data.items || [];
    menu.innerHTML = items.length
      ? items.map(function (f) {
          const name = f.remark || f.nickname || f.user_id;
          return '<button class="menu-item" data-uid="' + esc(f.user_id) + '">' + icon('user') +
            '<span>' + esc(name) + '</span><em>' + esc(f.user_id) + '</em></button>';
        }).join('')
      : '<div class="empty">没有好友数据（协议端未返回）</div>';
    $$('#friendsMenu .menu-item').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const uid = btn.getAttribute('data-uid');
        menu.hidden = true;
        const sid = 'qq:user:' + uid;
        if (!state.sessions.some(function (s) { return s.session_id === sid; })) {
          state.sessions.unshift({ session_id: sid, kind: 'private', name: (btn.textContent || uid).trim(), count: 0, last_ts: 0 });
        }
        setSession(sid);
      });
    });
  } catch (e) {
    menu.innerHTML = '<div class="empty">好友列表失败：' + esc(e.message) + '</div>';
  }
}

// ------------------------------------------------------------- login qr
let qrTimer = null;
function startQrWatch(imgId, hintId) {
  stopQrWatch();
  const tick = async function () {
    try {
      const st = await api('/api/qq/login');
      const img = document.getElementById(imgId);
      const hint = document.getElementById(hintId);
      if (!img || !hint) return stopQrWatch();
      if (st.logged_in) {
        state.qqLogin = { uin: st.uin, nickname: st.nickname };
        hint.textContent = 'QQ 已登录：' + (st.nickname || '') + '（' + st.uin + '），无需扫码';
        img.style.display = 'none';
        return;
      }
      hint.textContent = '请用手机 QQ 扫描下方二维码登录（每 3 秒刷新）';
      img.style.display = 'block';
      img.src = '/api/qq/window.png?ts=' + Date.now();
    } catch (e) { /* keep trying */ }
  };
  tick();
  qrTimer = setInterval(tick, 3000);
}
function stopQrWatch() {
  if (qrTimer) { clearInterval(qrTimer); qrTimer = null; }
}

function openWizard() {
  state.wiz = { platform: null, view: 'qr' };
  renderWizard();
  $('#wizard').hidden = false;
}

const WIZ_PLATFORMS = [
  { id: 'qq-dream', name: '梦神 QQ', icon: 'qq', note: '扫码登录本机 QQ', ready: true },
  { id: 'qq-official', name: '官方 QQ', icon: 'shield', note: '开放平台 AppID / Secret', ready: true },
  { id: 'wechat', name: '微信', icon: 'wechat', note: '待接入', ready: false },
  { id: 'wecom', name: '企业微信', icon: 'wecom', note: '待接入', ready: false },
  { id: 'feishu', name: '飞书', icon: 'feishu', note: '待接入', ready: false },
  { id: 'telegram', name: 'Telegram', icon: 'telegram', note: '待接入', ready: false },
  { id: 'discord', name: 'Discord', icon: 'discord', note: '待接入', ready: false },
];

function renderWizard() {
  const body = $('#wizBody');
  const w = state.wiz;
  if (!w.platform) {
    $('#wizTitle').textContent = '新建机器人';
    body.innerHTML = '<div class="kind-grid">' + WIZ_PLATFORMS.map(function (p) {
      const color = PLATFORM_COLOR[p.id === 'qq-dream' ? 'qq' : (p.id === 'qq-official' ? 'qq' : p.id)] || '#8899aa';
      return '<button class="kind' + (p.ready ? '' : ' disabled') + '" data-platform="' + p.id + '">' +
        '<span class="kind-ico" style="color:' + color + '">' + icon(p.icon) + '</span>' +
        '<b>' + esc(p.name) + (p.ready ? '' : '<em class="soon">待接入</em>') + '</b>' +
        '<span>' + esc(p.note) + '</span></button>';
    }).join('') + '</div>';
    $$('#wizBody .kind').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const id = btn.getAttribute('data-platform');
        const p = WIZ_PLATFORMS.find(function (x) { return x.id === id; });
        if (!p.ready) return toast(p.name + ' 适配器还没接入', true);
        w.platform = id;
        w.view = id === 'qq-official' ? 'manual' : 'qr';
        renderWizard();
      });
    });
    return;
  }
  renderQqScreen();
}

function renderQqScreen() {
  const w = state.wiz;
  const official = w.platform === 'qq-official';
  const manual = official || w.view === 'manual';
  const title = official ? '官方 QQ' : '梦神 QQ';
  $('#wizTitle').textContent = title;
  const topHint = manual ? (official ? '开放平台 AppID 接入' : '手动输入') : '扫码登录';
  const switchLabel = official ? '' : (manual ? '← 扫码登录' : '手动输入 →');

  const qrBlock =
    '<div class="wiz-hero">' +
      '<div class="wiz-sub" style="margin-bottom:4px">选择要接入的 QQ</div>' +
      '<div id="wizAccountList" class="acct-list">检测中…</div>' +
      '<img id="qqQrImg" class="qr-hero" alt="QQ 登录二维码" />' +
      '<div class="hint" id="qqQrHint">检测 QQ 登录状态…</div>' +
      '<button class="link-btn" id="qqOpenBtn" type="button">打不开？点此唤起 QQ 窗口</button>' +
    '</div>';

  const manualBlock =
    '<div class="wiz-hero small">' +
      '<img id="wizOffQr" class="qr-small" alt="官方机器人二维码" />' +
      '<div class="hint">扫码打开机器人主页</div>' +
    '</div>' +
    '<label class="field"><span>AppID</span><input id="wizAppId" placeholder="1020xxxxx" autocomplete="off" /></label>' +
    '<label class="field"><span>AppSecret</span><input id="wizSecret" type="password" placeholder="AppSecret" autocomplete="new-password" /></label>' +
    '<label class="field row-inline"><span>沙箱环境</span><input type="checkbox" id="wizSandbox" /></label>';

  $('#wizBody').innerHTML =
    '<div class="wiz-top"><span class="wiz-sub">' + esc(topHint) + '</span>' +
      (switchLabel ? '<button class="link-btn" id="wizSwitchView">' + switchLabel + '</button>' : '') +
    '</div>' +
    (manual ? manualBlock : qrBlock) +
    '<div class="wiz-actions"><button class="link-btn" id="wizBack">← 返回</button>' +
      '<button class="btn primary" id="wizCreate">创建机器人</button></div>' +
    '<details class="wiz-more"><summary>更多设置</summary>' +
      '<label class="field"><span>名字（默认取 QQ 昵称）</span><input id="wizName" placeholder="留空自动使用昵称" /></label>' +
      '<label class="field"><span>定位</span><input id="wizTitleInput" placeholder="如 QQ 群助手" /></label>' +
      '<label class="field"><span>人设</span><textarea id="wizPersona" rows="3">你是群里的助手，先给结论再给步骤，说话简洁。</textarea></label>' +
      (official ? '' : '<label class="field row-inline"><span>创建时启动内置驱动</span><input type="checkbox" id="wizDriver" checked /></label>') +
    '</details>';

  const switchBtn = $('#wizSwitchView');
  if (switchBtn) switchBtn.addEventListener('click', function () {
    w.view = manual ? 'qr' : 'manual';
    stopQrWatch();
    renderWizard();
  });
  $('#wizBack').addEventListener('click', function () { stopQrWatch(); w.platform = null; renderWizard(); });
  $('#wizCreate').addEventListener('click', createBot);

  if (!manual) {
    loadWizAccounts();
    startQrWatch('qqQrImg', 'qqQrHint');
    const openBtn = document.getElementById('qqOpenBtn');
    if (openBtn) openBtn.addEventListener('click', async function () {
      try {
        const r = await api('/api/qq/focus', { method: 'POST' });
        toast(r.ok ? '已调出 QQ 窗口' : (r.hint || '没找到 QQ 窗口，请手动打开'), !r.ok);
      } catch (e) { toast('调出失败：' + e.message, true); }
    });
  } else {
    const appIdInput = document.getElementById('wizAppId');
    const qrImg = document.getElementById('wizOffQr');
    const refresh = function () {
      if (qrImg) qrImg.src = '/api/official/qr?ts=' + Date.now() + '&app_id=' + encodeURIComponent(appIdInput && appIdInput.value.trim() ? appIdInput.value.trim() : '');
    };
    if (appIdInput) appIdInput.addEventListener('input', refresh);
    refresh();
  }
}

async function loadWizAccounts() {
  const box = $('#wizAccountList');
  if (!box) return;
  try {
    const data = await api('/api/qq/accounts');
    const items = data.items || [];
    if (!items.length) {
      box.innerHTML = '<div class="hint">未检测到已登录的 QQ，请先用手机扫码登录</div>';
      return;
    }
    state.wiz.accounts = items;
    if (!state.wiz.uin && items.length === 1) state.wiz.uin = items[0].uin;
    box.innerHTML = items.map(function (a) {
      const on = state.wiz.uin === a.uin ? ' on' : '';
      return '<button class="acct' + on + '" data-uin="' + esc(a.uin) + '">' +
        '<b>' + esc(a.nickname || a.uin) + '</b><span>' + esc(a.uin) + (a.injected ? ' · 已注入' : '') + '</span></button>';
    }).join('');
    $$('#wizAccountList .acct').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.wiz.uin = btn.getAttribute('data-uin');
        loadWizAccounts();
      });
    });
  } catch (e) {
    box.innerHTML = '<div class="hint">账号检测失败：' + esc(e.message) + '</div>';
  }
}

async function createBot() {
  const w = state.wiz;
  const official = w.platform === 'qq-official';
  const typed = ($('#wizName') && $('#wizName').value.trim()) || '';
  const name = typed || (state.qqLogin && state.qqLogin.nickname) || (official ? '官方机器人' : 'QQ 助手');
  const driverAuto = !official && !!($('#wizDriver') && $('#wizDriver').checked);
  const body = {
    platform: 'qq',
    name,
    title: ($('#wizTitleInput') && $('#wizTitleInput').value.trim()) || '',
    persona: ($('#wizPersona') && $('#wizPersona').value) || '',
    transport: official ? 'official' : 'onebot',
    mode: official ? 'official' : 'dream',
    config: official ? {} : { driver_auto: driverAuto, uin: state.wiz.uin || '' },
  };
  try {
    const bot = await api('/api/bots', { method: 'POST', body });
    stopQrWatch();
    $('#wizard').hidden = true;
    if (official) {
      const appId = ($('#wizAppId') && $('#wizAppId').value.trim()) || '';
      const secret = ($('#wizSecret') && $('#wizSecret').value.trim()) || '';
      if (appId && secret) {
        try {
          await api('/api/official/config', { method: 'PUT', body: { app_id: appId, secret, sandbox: $('#wizSandbox').checked } });
          toast('官方通道已配置，正在连接…');
        } catch (e) { toast('官方通道配置失败：' + e.message, true); }
      } else {
        toast('已创建，稍后可在对话设置里补 AppID/Secret', true);
      }
    } else if (!driverAuto) {
      toast('已创建（未启动内置驱动）', true);
    }
    toast('已创建：' + bot.name);
    await loadBots();
    selectBot(bot.id);
  } catch (e) { toast('创建失败：' + e.message, true); }
}

// ------------------------------------------------------------------- ws
function connect() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  try { state.ws = new WebSocket(proto + '://' + location.host + '/ws/events'); } catch (e) { return; }
  state.ws.onopen = () => { $('#conn').classList.add('ok'); $('#conn b').textContent = '实时'; };
  state.ws.onclose = () => { $('#conn').classList.remove('ok'); $('#conn b').textContent = '重连中'; setTimeout(connect, 2500); };
  state.ws.onmessage = (m) => { try { const d = JSON.parse(m.data); if (d && d.kind) pushEvent(d.event || d); } catch (e) {} };
}

// -------------------------------------------------------------- gateway
async function refreshGateway() {
  try {
    state.gateway = await api('/api/gateway/status');
  } catch (e) { state.gateway = null; }
}

async function restartGateway() {
  try { await api('/api/gateway/restart', { method: 'POST' }); toast('驱动重启中…'); setTimeout(refreshGateway, 1500); }
  catch (e) { toast('重启失败：' + e.message, true); }
}

// ------------------------------------------------------ five-tab console
function roleName(id) {
  const role = state.shift && (state.shift.roles || []).find(function (item) { return item.role_id === id; });
  return (role && role.name) || SHIFT_NAMES[id] || id || '—';
}

function fmtDateTime(ms) {
  if (!ms) return '—';
  const d = new Date(Number(ms));
  if (isNaN(d.getTime())) return '—';
  return String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0') + ' ' + hm(ms);
}

function fmtWhen(ms) {
  if (!ms) return '—';
  const d = new Date(Number(ms));
  if (isNaN(d.getTime())) return '—';
  const now = new Date();
  const same = d.toDateString() === now.toDateString();
  return (same ? '今天 ' : '') + hm(ms);
}

function fmtBytes(n) {
  const value = Number(n || 0);
  if (value < 1024) return value + ' B';
  if (value < 1024 * 1024) return (value / 1024).toFixed(1) + ' KB';
  return (value / 1024 / 1024).toFixed(2) + ' MB';
}

function noticeBadge(ok) {
  if (ok === null || ok === undefined) return '<i class="pill mute">未发公告</i>';
  return ok ? '<i class="pill ok">公告读回一致</i>' : '<i class="pill bad">公告失败</i>';
}

async function loadShift() {
  const meta = $('#shiftMeta');
  if (meta) meta.textContent = '加载中…';
  try {
    const data = await api('/api/roles/state');
    state.shift = data;
    renderShift();
    renderBots();
    renderWbModel();
  } catch (e) {
    if (meta) meta.textContent = '加载失败：' + e.message;
    const box = $('#shiftRoles');
    if (box) box.innerHTML = '<div class="empty">加载失败：' + esc(e.message) + '</div>';
  }
}

function renderShift() {
  const d = state.shift;
  if (!d) return;
  const meta = $('#shiftMeta');
  if (meta) meta.textContent = '服务时间 ' + hm(Date.now()) + ' · /api/roles/state';
  if ($('#shiftCurrent')) $('#shiftCurrent').textContent = d.name + ' · ' + d.shift_label;
  if ($('#shiftWindow')) $('#shiftWindow').textContent = d.shift_start + '–' + d.shift_end + ' · 角色 ' + d.role_id;
  if ($('#shiftNext')) $('#shiftNext').textContent = d.next_name ? (fmtWhen(d.next_at) + ' · ' + d.next_name + ' ' + d.next_shift_label) : '—';
  if ($('#shiftCard')) $('#shiftCard').textContent = d.group_card || d.name || '—';
  if ($('#shiftLast')) $('#shiftLast').textContent = d.last_switch_ts ? (fmtDateTime(d.last_switch_ts) + ' · ' + roleName(d.last_role_id)) : '—';
  renderShiftRoles();
  renderShiftLog();
  const notice = d.notice || {};
  if ($('#shiftNotice')) $('#shiftNotice').textContent = notice.content || '暂无公告';
  if ($('#shiftNoticeSource')) {
    const source = notice.source === 'gateway' ? 'OneBot 读回' : (notice.source === 'event' ? '最近切班记录' : '内置公告');
    $('#shiftNoticeSource').textContent = source + (notice.group_id ? ' · 群 ' + notice.group_id : '') + (notice.error ? ' · ' + notice.error : '');
  }
}

function renderShiftRoles() {
  const box = $('#shiftRoles');
  if (!box) return;
  const d = state.shift;
  if (!d || !(d.roles || []).length) { box.innerHTML = '<div class="empty">没有班次数据</div>'; return; }
  const order = SHIFT_ORDER.concat((d.roles || []).map(function (r) { return r.role_id; }).filter(function (id) { return SHIFT_ORDER.indexOf(id) === -1; }));
  const roles = (d.roles || []).slice().sort(function (a, b) { return order.indexOf(a.role_id) - order.indexOf(b.role_id); });
  box.innerHTML = roles.map(function (r) {
    const current = r.role_id === d.role_id;
    return '<div class="role-row' + (current ? ' current' : '') + '">' +
      '<div class="role-time"><b>' + esc(r.shift_label) + '</b><span>' + esc(r.shift_start) + '–' + esc(r.shift_end) + '</span></div>' +
      '<div class="role-body"><div class="role-title"><b>' + esc(r.name) + '</b>' +
      (current ? '<i class="pill ok">当前</i>' : '') +
      '<i class="pill mute">' + esc(r.persona_chars) + ' 字</i></div>' +
      '<div class="role-duty">' + esc(r.duty || '—') + '</div>' +
      '<div class="role-sub">群名片 ' + esc(r.group_card || r.name) + ' · sha256 ' + esc(r.persona_sha16) + '</div></div>' +
      '<button class="btn sm' + (current ? '' : ' primary') + '" data-switch-role="' + esc(r.role_id) + '">' + (current ? '重新切换' : '切到此班') + '</button>' +
      '</div>';
  }).join('');
}

function renderShiftLog() {
  const box = $('#shiftLog');
  if (!box) return;
  const items = (state.shift && state.shift.recent_switches) || [];
  if (!items.length) { box.innerHTML = '<div class="empty">还没有切班记录</div>'; return; }
  box.innerHTML = items.map(function (item) {
    const errors = (item.errors || []).join('；');
    return '<div class="shift-log-row">' +
      '<div class="shift-log-main"><b>' + esc(roleName(item.role_id)) + '</b>' + noticeBadge(item.notice_ok) +
      '<span class="dim">群消息 ' + esc(item.messages_sent == null ? '—' : item.messages_sent) + '</span></div>' +
      '<div class="shift-log-sub">' + fmtDateTime(item.ts) + ' · ' + esc(item.trigger || '—') +
      (errors ? ' · <span class="bad-text" title="' + esc(errors) + '">' + esc(errors.slice(0, 52)) + '</span>' : '') + '</div>' +
      '</div>';
  }).join('');
}

async function loadMemory() {
  const meta = $('#memMeta');
  if (meta) meta.textContent = '加载中…';
  const role = $('#memRole') ? $('#memRole').value : '';
  try {
    const factsQuery = '/api/memory/facts?limit=500' + (role ? '&role_id=' + encodeURIComponent(role) : '');
    const results = await Promise.all([
      api('/api/memory/persons?limit=500'),
      api(factsQuery),
      api('/api/memory/runs?limit=20'),
    ]);
    state.mem = {
      persons: results[0].items || [],
      facts: results[1].items || [],
      runs: results[2].items || [],
    };
    populateMemRoles();
    renderMemory();
  } catch (e) {
    if (meta) meta.textContent = '加载失败：' + e.message;
    const box = $('#memFacts');
    if (box) box.innerHTML = '<div class="empty">加载失败：' + esc(e.message) + '</div>';
  }
}

function populateMemRoles() {
  const sel = $('#memRole');
  if (!sel) return;
  const current = sel.value;
  const ids = SHIFT_ORDER.slice();
  (state.mem.persons || []).forEach(function (p) { if (p.role_id && ids.indexOf(p.role_id) === -1) ids.push(p.role_id); });
  (state.mem.facts || []).forEach(function (f) { if (f.role_id && ids.indexOf(f.role_id) === -1) ids.push(f.role_id); });
  sel.innerHTML = '<option value="">全部</option>' + ids.map(function (id) {
    return '<option value="' + esc(id) + '">' + esc(roleName(id)) + ' · ' + esc(id) + '</option>';
  }).join('');
  if (ids.indexOf(current) !== -1) sel.value = current;
}

function renderMemory() {
  const meta = $('#memMeta');
  if (meta) meta.textContent = '真实记忆库 · 删除需二次确认';
  renderMemFacts();
  renderMemRuns();
}

function renderMemFacts() {
  const box = $('#memFacts');
  if (!box) return;
  const query = (($('#memSearch') || {}).value || '').trim().toLowerCase();
  const facts = (state.mem.facts || []).slice();
  const persons = state.mem.persons || [];
  const profileOf = function (roleId, personId) {
    return persons.find(function (p) { return p.role_id === roleId && p.person_id === personId; }) || {};
  };
  const groups = {};
  facts.forEach(function (fact) {
    const profile = profileOf(fact.role_id, fact.person_id);
    const label = profile.nickname || ('QQ ' + fact.person_id);
    const hay = [fact.fact, fact.person_id, label, roleName(fact.role_id), fact.role_id].join(' ').toLowerCase();
    if (query && hay.indexOf(query) === -1) return;
    const key = fact.role_id + '|' + fact.person_id;
    if (!groups[key]) groups[key] = { role_id: fact.role_id, person_id: fact.person_id, label: label, profile: profile, facts: [] };
    groups[key].facts.push(fact);
  });
  const keys = Object.keys(groups);
  if ($('#memFactMeta')) {
    const total = keys.reduce(function (n, key) { return n + groups[key].facts.length; }, 0);
    $('#memFactMeta').textContent = total + ' 条 · ' + keys.length + ' 人';
  }
  if (!keys.length) { box.innerHTML = '<div class="empty">没有匹配的记忆事实</div>'; return; }
  box.innerHTML = keys.map(function (key) {
    const group = groups[key];
    return '<div class="mem-person"><div class="mem-person-head"><div><b>' + esc(group.label) + '</b>' +
      '<span class="dim">' + esc(roleName(group.role_id)) + ' · ' + esc(group.role_id) + ' · person ' + esc(group.person_id) + '</span></div>' +
      '<span class="pill mute">' + group.facts.length + ' 条</span></div>' +
      group.facts.map(function (fact) {
        return '<div class="fact-row"><div class="fact-text">' + esc(fact.fact) + '</div>' +
          '<div class="fact-side"><span title="置信度">' + Math.round(Number(fact.confidence || 0) * 100) + '%</span>' +
          '<span title="更新时间">' + fmtDateTime(fact.updated_at || fact.created_at) + '</span>' +
          '<button class="btn sm danger" data-del-fact="' + esc(fact.id) + '" data-kind="person">删除</button></div></div>';
      }).join('') + '</div>';
  }).join('');
}

function renderMemRuns() {
  const box = $('#memRuns');
  if (!box) return;
  const runs = state.mem.runs || [];
  if (!runs.length) { box.innerHTML = '<div class="empty">还没有抽取记录</div>'; return; }
  const status = function (value) {
    const cls = value === 'ok' ? 'ok' : (value === 'failed' ? 'bad' : (value === 'running' ? 'warn' : 'mute'));
    return '<i class="pill ' + cls + '">' + esc(value || '—') + '</i>';
  };
  box.innerHTML = '<div class="ops-table-wrap"><table class="ops-table"><thead><tr>' +
    '<th>时间</th><th>角色</th><th>人</th><th>状态</th><th>facts</th><th>error</th></tr></thead><tbody>' +
    runs.map(function (run) {
      return '<tr><td>' + fmtDateTime(run.created_at) + '</td><td>' + esc(roleName(run.role_id)) + '</td>' +
        '<td>' + esc(run.person_id || '—') + '</td><td>' + status(run.status) + '</td>' +
        '<td>' + esc(run.facts_written == null ? 0 : run.facts_written) + '</td>' +
        '<td class="ellipsis" title="' + esc(run.error || '') + '">' + esc(run.error || '—') + '</td></tr>';
    }).join('') + '</tbody></table></div>';
}

async function loadPersonas() {
  const meta = $('#personaMeta');
  if (meta) meta.textContent = '加载中…';
  try {
    const data = await api('/api/personas');
    state.personas = data.items || [];
    renderPersonas();
  } catch (e) {
    if (meta) meta.textContent = '加载失败：' + e.message;
    const box = $('#personaList');
    if (box) box.innerHTML = '<div class="empty">加载失败：' + esc(e.message) + '</div>';
  }
}

function renderPersonas() {
  const box = $('#personaList');
  if (!box) return;
  const meta = $('#personaMeta');
  if (meta) meta.textContent = '四班 · 小梦/小粉对照 cyber-gf 原文';
  const order = SHIFT_ORDER.concat((state.personas || []).map(function (p) { return p.role_id; }).filter(function (id) { return SHIFT_ORDER.indexOf(id) === -1; }));
  const items = (state.personas || []).slice().sort(function (a, b) { return order.indexOf(a.role_id) - order.indexOf(b.role_id); });
  if (!items.length) { box.innerHTML = '<div class="empty">没有可编辑的人设</div>'; return; }
  box.innerHTML = items.map(function (p) {
    const cyber = p.cyber_gf
      ? (p.cyber_ok ? '<i class="pill ok">与 cyber-gf 原文一致</i>' : '<i class="pill bad">与 cyber-gf 原文不一致</i>')
      : '<i class="pill mute">非 cyber-gf 原文</i>';
    const builtin = p.builtin_match ? '<i class="pill ok">与代码原文一致</i>' : '<i class="pill warn">与代码原文不一致</i>';
    return '<article class="persona-card" data-persona-role="' + esc(p.role_id) + '">' +
      '<header class="persona-head"><div><b>' + esc(roleName(p.role_id)) + '</b>' +
      '<span class="dim">' + esc(p.role_id) + ' · ' + esc(p.shift_label || '') + ' · ' + fmtDateTime(p.updated_at) + '</span></div>' +
      '<div class="persona-badges">' + cyber + builtin + '</div></header>' +
      '<div class="persona-meta"><span>' + esc(p.chars) + ' 字</span><code>sha256 ' + esc(p.sha256_16) + '</code>' +
      '<span class="dim">代码原文 ' + esc(p.builtin_chars) + ' 字 · ' + esc(p.builtin_sha256_16) + '</span></div>' +
      '<textarea id="personaText-' + esc(p.role_id) + '" spellcheck="false">' + esc(p.persona) + '</textarea>' +
      '<div class="row"><span class="hint">保存按原文写入，保留末尾换行；修改后立即用于回复。</span>' +
      '<button class="btn primary sm" data-save-persona="' + esc(p.role_id) + '">保存人设</button></div>' +
      '</article>';
  }).join('');
}

async function loadOps() {
  const meta = $('#opsMeta');
  if (meta) meta.textContent = '加载中…';
  try {
    const results = await Promise.all([
      api('/api/ops/summary'),
      api('/api/ops/backups'),
      api('/api/ops/deployments'),
    ]);
    state.ops = { summary: results[0], backups: results[1], deployments: results[2] };
    try {
      state.releases = await api('/api/ops/releases');
      state.releaseLog = await api('/api/ops/releases/log?lines=40');
    } catch (e) {
      state.releases = { error: e.message, current: {}, tags: [], status: null, history: [], active: false };
    }
    try {
      state.tests = await api('/api/ops/tests');
    } catch (e) {
      state.tests = { error: e.message, items: [], current: null, read_only: false, active: false };
    }
    renderOps();
  } catch (e) {
    if (meta) meta.textContent = '加载失败：' + e.message;
    const box = $('#opsSummary');
    if (box) box.innerHTML = '<div class="empty">加载失败：' + esc(e.message) + '</div>';
  }
}

function opsRow(label, value) {
  return '<div class="ops-kv-row"><span>' + esc(label) + '</span><b>' + value + '</b></div>';
}

function renderOps() {
  const data = state.ops;
  if (!data || !data.summary) return;
  const summary = data.summary;
  const meta = $('#opsMeta');
  if (meta) meta.textContent = 'v' + summary.version + ' · ' + (summary.git.branch || '—') + '@' + (summary.git.commit || '—');
  const gateway = summary.gateway || {};
  const driver = summary.driver || {};
  const db = summary.db || {};
  const backups = summary.backups || {};
  const deployments = summary.deployments || {};
  if ($('#opsSummary')) {
    $('#opsSummary').innerHTML = '<div class="ops-kv">' +
      opsRow('版本', 'v' + esc(summary.version || '—')) +
      opsRow('Git', esc((summary.git.branch || '—') + ' @ ' + (summary.git.commit || '—')) + '<span class="dim"> · ' + esc(summary.git.tag || '—') + '</span>') +
      opsRow('网关', '<i class="dot ' + (gateway.ready ? 'ok' : 'bad') + '"></i>' + (gateway.ready ? 'ready' : 'down') +
        '<span class="dim"> · ' + esc(gateway.mode || '—') + (gateway.nickname ? ' · ' + esc(gateway.nickname) : '') + (gateway.latency_ms != null ? ' · ' + esc(gateway.latency_ms) + 'ms' : '') + '</span>') +
      opsRow('驱动', (driver.installed ? '已安装' : '未安装') + '<span class="dim"> · ' + esc(driver.version || '—') + (driver.path ? ' · ' + esc(driver.path) : '') + '</span>') +
      opsRow('数据库', esc(db.size_mb != null ? db.size_mb + ' MB' : '—') + '<span class="dim"> · WAL ' + esc(fmtBytes(db.wal_bytes || 0)) + ' · ' + esc(db.path || '') + '</span>') +
      opsRow('备份', esc(backups.count || 0) + ' 个<span class="dim"> · ' + esc(backups.dir || '') + '</span>') +
      opsRow('部署', esc(deployments.count || 0) + ' 次<span class="dim"> · ' + esc(deployments.dir || '') + '</span>') +
      '</div>';
  }
  const ports = summary.ports || [];
  if ($('#opsPorts')) {
    $('#opsPorts').innerHTML = ports.length
      ? '<div class="ops-table-wrap"><table class="ops-table"><thead><tr><th>服务</th><th>地址</th><th>监听</th></tr></thead><tbody>' +
        ports.map(function (p) {
          return '<tr><td>' + esc(p.name) + '</td><td>' + esc(p.host) + ':' + esc(p.port) + '</td>' +
            '<td><i class="dot ' + (p.open ? 'ok' : 'bad') + '"></i>' + (p.open ? 'LISTEN' : 'closed') + '</td></tr>';
        }).join('') + '</tbody></table></div>'
      : '<div class="empty">没有端口数据</div>';
  }
  const backupItems = data.backups.items || [];
  if ($('#opsBackupMeta')) $('#opsBackupMeta').textContent = '共 ' + backupItems.length + ' 个 · ' + (data.backups.dir || '');
  if ($('#opsBackups')) {
    $('#opsBackups').innerHTML = backupItems.length
      ? '<div class="ops-table-wrap"><table class="ops-table"><thead><tr><th>文件</th><th>来源</th><th>大小</th><th>时间</th></tr></thead><tbody>' +
        backupItems.map(function (item) {
          return '<tr><td class="ellipsis" title="' + esc(item.path) + '">' + esc(item.name) + '</td>' +
            '<td><i class="pill ' + (item.source === 'staging' ? 'warn' : 'mute') + '">' + esc(item.source) + '</i></td>' +
            '<td>' + esc(item.size_mb) + ' MB</td><td>' + esc(item.mtime_iso || '') + '</td></tr>';
        }).join('') + '</tbody></table></div>'
      : '<div class="empty">还没有备份文件</div>';
  }
  const deployItems = data.deployments.items || [];
  if ($('#opsDeployMeta')) $('#opsDeployMeta').textContent = '共 ' + deployItems.length + ' 次 · ' + (data.deployments.dir || '');
  if ($('#opsDeployments')) {
    $('#opsDeployments').innerHTML = deployItems.length
      ? '<div class="ops-table-wrap"><table class="ops-table"><thead><tr><th>Tag</th><th>版本</th><th>Commit</th><th>完成时间</th><th>结果</th><th>备注</th></tr></thead><tbody>' +
        deployItems.map(function (item) {
          const ok = item.promote_ok !== false && item.verify_ok !== false;
          return '<tr><td>' + esc(item.tag || item.file) + '</td><td>' + esc(item.version || '—') + '</td>' +
            '<td>' + esc((item.commit || '—').slice(0, 10)) + '</td><td>' + esc(item.finished_at || item.mtime_iso || '—') + '</td>' +
            '<td><i class="pill ' + (ok ? 'ok' : 'bad') + '">' + (ok ? 'promote ok' : 'failed') + '</i></td>' +
            '<td class="ellipsis" title="' + esc(item.notes || '') + '">' + esc(item.notes || '—') + '</td></tr>';
        }).join('') + '</tbody></table></div>'
      : '<div class="empty">还没有部署报告</div>';
  }
  renderRelease();
  renderTests();
}

function releaseStateClass(value) {
  if (value === 'done') return 'ok';
  if (value === 'failed') return 'bad';
  if (value === 'rolled_back') return 'warn';
  return 'warn';
}

function releaseStateLabel(value) {
  return {
    starting: '启动中',
    validated: '已校验',
    backup: '备份中',
    promoting: '替换中',
    smoke: '冒烟中',
    verifying: '业务校验',
    done: '完成',
    rolled_back: '已回滚',
    failed: '失败',
  }[value] || (value || '未开始');
}

function setConsoleTimer(name, active, fn) {
  if (active && !state[name]) state[name] = setInterval(fn, 3000);
  if (!active && state[name]) {
    clearInterval(state[name]);
    state[name] = null;
  }
}

function renderRelease() {
  const rel = state.releases;
  if (!rel) return;
  if (rel.error) {
    if ($('#releaseStatus')) $('#releaseStatus').innerHTML = '<div class="empty">发版数据不可用：' + esc(rel.error) + '</div>';
    return;
  }
  const current = rel.current || {};
  const status = rel.status || {};
  const active = !!rel.active || ['starting', 'validated', 'backup', 'promoting', 'smoke', 'verifying'].indexOf(status.state) !== -1;
  if ($('#releaseCurrent')) {
    $('#releaseCurrent').textContent = '当前 v' + (current.version || '—') + ' · ' + (current.tag || '未打 tag') + ' · ' + (current.commit || '—');
  }
  const sel = $('#releaseTag');
  if (sel) {
    const previous = sel.value;
    const tags = rel.tags || [];
    sel.innerHTML = tags.length
      ? tags.map(function (t) {
        return '<option value="' + esc(t.tag) + '">' + esc(t.tag) + ' · ' + esc((t.commit || '').slice(0, 8)) + ' · ' + esc((t.date || '').slice(0, 10)) + '</option>';
      }).join('')
      : '<option value="">没有可用的 annotated tag</option>';
    const wanted = previous || status.tag || (tags[0] && tags[0].tag) || '';
    if (wanted && tags.some(function (t) { return t.tag === wanted; })) sel.value = wanted;
    const confirmInput = $('#releaseConfirm');
    if (confirmInput && !confirmInput.value) confirmInput.placeholder = wanted ? ('RELEASE ' + wanted) : 'RELEASE <tag>';
  }
  const startBtn = $('#releaseStart');
  if (startBtn) {
    startBtn.disabled = active || !(rel.tags || []).length;
    startBtn.textContent = active ? '发版运行中…' : '开始发版';
  }
  const hint = $('#releaseHint');
  if (hint) {
    hint.textContent = rel.production
      ? '生产实例：发版会重启控制面，请确认后执行'
      : (active ? '3 秒轮询状态与日志' : '确认词不会被预填；dry-run 默认勾选');
  }
  const rollbackBtn = $('#releaseRollback');
  if (rollbackBtn) {
    const previousTag = status.previous || '';
    const canRollback = status.state === 'done' && !status.dry_run && previousTag && previousTag !== status.tag && !active;
    rollbackBtn.hidden = !canRollback;
    if (canRollback) {
      rollbackBtn.setAttribute('data-tag', previousTag);
      rollbackBtn.textContent = '回滚到 ' + previousTag;
    }
  }
  const box = $('#releaseStatus');
  if (box) {
    if (!status.state) {
      box.innerHTML = '<div class="empty">还没有发版任务。选标签、勾 dry-run、输入确认词后开始。</div>';
    } else {
      const steps = (status.steps || []).map(function (step, index) {
        return '<div class="release-step ' + (step.ok ? 'ok' : 'bad') + '">' +
          '<span class="release-step-index">' + (index + 1) + '</span>' +
          '<div><b>' + esc(step.name || '—') + '</b><span>' + esc(step.detail || '') + '</span></div>' +
          '<time>' + esc((step.at || '').replace('T', ' ')) + '</time></div>';
      }).join('');
      let tail = '';
      if (status.state === 'rolled_back') tail = '<div class="release-note warn">已回滚到 ' + esc(status.previous || '—') + '</div>';
      if (status.state === 'failed') tail = '<div class="release-note bad">失败：' + esc(status.error || '—') + '</div>';
      if (status.state === 'done' && status.dry_run) tail = '<div class="release-note">dry-run 完成，未改生产。</div>';
      if (status.state === 'done' && !status.dry_run) tail = '<div class="release-note ok">已发版到 ' + esc(status.tag || '—') + '</div>';
      box.innerHTML = '<div class="release-status-head"><i class="pill ' + releaseStateClass(status.state) + '">' + esc(releaseStateLabel(status.state)) + '</i>' +
        '<b>' + esc(status.tag || '—') + '</b><span class="dim">' + esc(status.id || '') + ' · ' + esc((status.started_at || '').replace('T', ' ')) + '</span>' +
        '<span class="dim">当前步骤 ' + esc(status.step || '—') + '</span></div>' +
        '<div class="release-steps">' + (steps || '<div class="empty">没有步骤</div>') + '</div>' + tail;
    }
  }
  const log = $('#releaseLog');
  if (log) {
    const lines = (state.releaseLog && state.releaseLog.lines) || [];
    log.textContent = lines.length ? lines.join('\n') : '（暂无日志）';
  }
  setConsoleTimer('releaseTimer', active, loadReleaseState);
}

async function loadReleaseState() {
  try {
    state.releases = await api('/api/ops/releases');
    state.releaseLog = await api('/api/ops/releases/log?lines=40');
    renderRelease();
    const status = (state.releases && state.releases.status) || {};
    if (['done', 'rolled_back', 'failed'].indexOf(status.state) !== -1 && !state.releases.active) {
      setConsoleTimer('releaseTimer', false, loadReleaseState);
      loadOps();
    }
  } catch (e) {
    toast('发版状态刷新失败：' + e.message, true);
    setConsoleTimer('releaseTimer', false, loadReleaseState);
  }
}

async function startRelease() {
  const rel = state.releases || {};
  const tag = ($('#releaseTag') || {}).value || '';
  const confirmText = ($('#releaseConfirm') || {}).value || '';
  const dry = !!($('#releaseDry') || {}).checked;
  const force = !!($('#releaseForce') || {}).checked;
  if (!tag) return toast('没有可用的 tag', true);
  if (confirmText !== 'RELEASE ' + tag) return toast('确认词必须是 RELEASE ' + tag, true);
  const tip = dry ? 'dry-run：只校验，不备份/替换/发版。' : '真实发版：会备份、替换生产并冒烟，失败自动回滚。';
  if (!(await confirmDialog('确认 ' + (dry ? 'dry-run ' : '发版 ') + tag + '？\n' + tip))) return;
  try {
    const result = await api('/api/ops/releases', { method: 'POST', body: { tag: tag, confirm: confirmText, dry_run: dry, force_window: force } });
    toast('已提交：' + result.id + '（' + result.state + '）');
    state.releases.status = { id: result.id, tag: tag, dry_run: dry, state: 'starting', step: 'validate', steps: [], started_at: '', error: '', previous: '' };
    state.releases.active = true;
    renderRelease();
    setConsoleTimer('releaseTimer', true, loadReleaseState);
  } catch (e) {
    toast('发版启动失败：' + e.message, true);
  }
}

async function rollbackRelease() {
  const btn = $('#releaseRollback');
  const tag = btn && btn.getAttribute('data-tag');
  const confirmText = ($('#releaseConfirm') || {}).value || '';
  if (!tag) return;
  if (confirmText !== 'ROLLBACK ' + tag) return toast('回滚确认词必须是 ROLLBACK ' + tag, true);
  if (!(await confirmDialog('确认回滚到 ' + tag + '？\n执行器会把当前 tag 当 previous，失败自动再回滚。'))) return;
  try {
    const result = await api('/api/ops/releases/rollback', { method: 'POST', body: { tag: tag, confirm: confirmText } });
    toast('已提交回滚：' + result.id);
    state.releases.status = { id: result.id, tag: tag, dry_run: false, state: 'starting', step: 'validate', steps: [], started_at: '', error: '', previous: '' };
    state.releases.active = true;
    renderRelease();
    setConsoleTimer('releaseTimer', true, loadReleaseState);
  } catch (e) {
    toast('回滚启动失败：' + e.message, true);
  }
}

function testStateLabel(value) {
  return { running: '运行中', passed: '通过', failed: '失败' }[value] || (value || '—');
}

function renderTests() {
  const data = state.tests;
  if (!data) return;
  const current = data.current || null;
  const active = !!data.active || (current && current.state === 'running');
  if ($('#testMeta')) $('#testMeta').textContent = data.read_only ? '生产只读 · 不在生产跑测试' : 'staging 可运行 · 全量 pytest';
  const btn = $('#testRun');
  if (btn) {
    btn.disabled = !!data.read_only || active;
    btn.textContent = active ? 'pytest 运行中…' : '跑 pytest';
  }
  const items = data.items || [];
  const cards = items.map(function (item) {
    const cls = item.state === 'passed' ? 'ok' : 'bad';
    return '<div class="test-row"><div><i class="pill ' + cls + '">' + esc(item.kind) + '</i><b>' + esc(item.passed) + ' passed</b>' +
      (item.failed ? '<span class="pill bad">' + esc(item.failed) + ' failed</span>' : '') +
      '<span class="dim">' + esc((item.finished_at || '').replace('T', ' ')) + ' · ' + esc(item.log || '') + '</span></div>' +
      (item.failed_items && item.failed_items.length ? '<div class="test-failed">' + item.failed_items.map(esc).join('<br>') + '</div>' : '') + '</div>';
  }).join('');
  let currentHtml = '';
  if (current) {
    currentHtml = '<div class="test-row current"><div><i class="pill ' + (current.state === 'passed' ? 'ok' : (current.state === 'failed' ? 'bad' : 'warn')) + '">当前 ' + esc(testStateLabel(current.state)) + '</i>' +
      (current.passed != null ? '<b>' + esc(current.passed) + ' passed</b>' : '') +
      (current.failed ? '<span class="pill bad">' + esc(current.failed) + ' failed</span>' : '') +
      '<span class="dim">' + esc(current.log || '') + '</span></div>' +
      (current.failed_items && current.failed_items.length ? '<div class="test-failed">' + current.failed_items.map(esc).join('<br>') + '</div>' : '') + '</div>';
  }
  if ($('#testResults')) $('#testResults').innerHTML = (currentHtml + cards) || '<div class="empty">还没有测试记录</div>';
  const log = $('#testLog');
  if (log) {
    const lines = (current && current.tail) || [];
    log.hidden = !lines.length;
    log.textContent = lines.join('\n');
  }
  setConsoleTimer('testTimer', active, loadTestState);
}

async function loadTestState() {
  try {
    state.tests = await api('/api/ops/tests');
    renderTests();
    const current = state.tests.current || {};
    if (['passed', 'failed'].indexOf(current.state) !== -1 && !state.tests.active) {
      setConsoleTimer('testTimer', false, loadTestState);
      toast('pytest ' + (current.state === 'passed' ? '通过' : '失败') + ' · ' + (current.passed || 0) + ' passed');
    }
  } catch (e) {
    toast('测试状态刷新失败：' + e.message, true);
    setConsoleTimer('testTimer', false, loadTestState);
  }
}

async function runTests() {
  if (!(await confirmDialog('跑全量 pytest？约 30–60 秒，只读 staging 数据，不碰生产。'))) return;
  const btn = $('#testRun');
  if (btn) { btn.disabled = true; btn.textContent = '启动中…'; }
  try {
    const result = await api('/api/ops/tests/run', { method: 'POST', body: { kind: 'pytest' } });
    toast('pytest 已启动：' + result.id);
    state.tests.current = { state: 'running', log: result.log, tail: [] };
    state.tests.active = true;
    renderTests();
    setConsoleTimer('testTimer', true, loadTestState);
  } catch (e) {
    toast('测试启动失败：' + e.message, true);
  } finally {
    if (btn && !(state.tests && state.tests.active)) { btn.disabled = false; btn.textContent = '跑 pytest'; }
  }
}

async function doOpsBackup() {
  const settings = (state.ops && state.ops.summary) || {};
  const dir = (settings.backups && settings.backups.dir) || '备份目录';
  if (!(await confirmDialog('立即备份当前 staging 数据库到 ' + dir + '？\n文件名以 staging-ccp- 开头，只清理同前缀旧文件；不会读取或改动生产数据库。'))) return;
  const btn = $('#opsBackup');
  if (btn) { btn.disabled = true; btn.textContent = '备份中…'; }
  try {
    const result = await api('/api/ops/backup', { method: 'POST', body: { confirm: true } });
    toast('备份完成：' + (result.name || result.file) + ' · ' + (result.size_mb || 0) + ' MB · ' + (result.messages || 0) + ' 条消息');
    await loadOps();
  } catch (e) {
    toast('备份失败：' + e.message, true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '立即备份'; }
  }
}

function bindConsole() {
  const shiftRefresh = $('#shiftRefresh');
  if (shiftRefresh) shiftRefresh.addEventListener('click', loadShift);
  const memRefresh = $('#memRefresh');
  if (memRefresh) memRefresh.addEventListener('click', loadMemory);
  const memRole = $('#memRole');
  if (memRole) memRole.addEventListener('change', loadMemory);
  const memSearch = $('#memSearch');
  if (memSearch) memSearch.addEventListener('input', renderMemFacts);
  const personaRefresh = $('#personaRefresh');
  if (personaRefresh) personaRefresh.addEventListener('click', loadPersonas);
  const opsRefresh = $('#opsRefresh');
  if (opsRefresh) opsRefresh.addEventListener('click', loadOps);
  const opsBackup = $('#opsBackup');
  if (opsBackup) opsBackup.addEventListener('click', doOpsBackup);
  const releaseTag = $('#releaseTag');
  if (releaseTag) releaseTag.addEventListener('change', function () {
    const input = $('#releaseConfirm');
    if (input) input.placeholder = 'RELEASE ' + releaseTag.value;
  });
  const releaseStart = $('#releaseStart');
  if (releaseStart) releaseStart.addEventListener('click', startRelease);
  const releaseRollback = $('#releaseRollback');
  if (releaseRollback) releaseRollback.addEventListener('click', rollbackRelease);
  const testRun = $('#testRun');
  if (testRun) testRun.addEventListener('click', runTests);

  document.addEventListener('click', async function (event) {
    const target = event.target;
    if (!target || !target.closest) return;
    const switchBtn = target.closest('[data-switch-role]');
    if (switchBtn) {
      const roleId = switchBtn.getAttribute('data-switch-role');
      const role = ((state.shift && state.shift.roles) || []).find(function (item) { return item.role_id === roleId; });
      if (!role) return;
      if (!(await confirmDialog('切换到「' + role.name + '」？会改昵称/群名片/群公告，并向假网关群发一条交班消息。'))) return;
      try {
        const result = await api('/api/roles/switch', { method: 'POST', body: { role_id: roleId, notify: true } });
        const notice = result.notice_ok === null ? '未发公告' : (result.notice_ok ? '公告读回一致' : '公告失败');
        toast('已切到 ' + (result.name || role.name) + ' · 群消息 ' + (result.messages_sent || 0) + ' · ' + notice, result.ok === false);
        await loadShift();
        await loadBots();
      } catch (e) {
        toast('切班失败：' + e.message, true);
      }
      return;
    }
    const delBtn = target.closest('[data-del-fact]');
    if (delBtn) {
      const id = delBtn.getAttribute('data-del-fact');
      const kind = delBtn.getAttribute('data-kind') || 'person';
      const fact = (state.mem.facts || []).find(function (item) { return String(item.id) === String(id); });
      if (!(await confirmDialog('删除这条记忆？删除后模型不会再引用：\n' + ((fact && fact.fact) || '').slice(0, 120)))) return;
      try {
        await api('/api/memory/facts/' + encodeURIComponent(id) + '?kind=' + encodeURIComponent(kind), { method: 'DELETE' });
        toast('已删除记忆');
        await loadMemory();
      } catch (e) {
        toast('删除失败：' + e.message, true);
      }
      return;
    }
    const saveBtn = target.closest('[data-save-persona]');
    if (saveBtn) {
      const roleId = saveBtn.getAttribute('data-save-persona');
      const persona = (state.personas || []).find(function (item) { return item.role_id === roleId; });
      const textarea = $('#personaText-' + roleId);
      if (!persona || !textarea) return;
      const text = textarea.value;
      if (!text.trim()) return toast('人设不能为空', true);
      if (text === persona.persona) return toast('内容没有变化');
      if (!(await confirmDialog('保存「' + roleName(roleId) + '」人设？当前 ' + text.length + ' 字，保存后立即生效。'))) return;
      try {
        await api('/api/personas', { method: 'PUT', body: { role_id: roleId, name: persona.name, persona: text } });
        toast('人设已保存');
        await loadPersonas();
      } catch (e) {
        toast('保存失败：' + e.message, true);
      }
    }
  });
}

// --------------------------------------------------------------- routing
function switchView(view) {
  state.view = view;
  if (location.hash !== '#' + view) history.replaceState(null, '', '#' + view);
  $$('.tab').forEach((t) => t.classList.toggle('on', t.getAttribute('data-view') === view));
  $$('#mobileNav button[data-view]').forEach((t) => t.classList.toggle('on', t.getAttribute('data-view') === view));
  const views = {
    workbench: '#viewWorkbench',
    revoke: '#viewRevoke',
    logs: '#viewLogs',
    settings: '#viewSettings',
    shift: '#viewShift',
    memory: '#viewMemory',
    persona: '#viewPersona',
    ops: '#viewOps',
  };
  Object.keys(views).forEach(function (key) {
    const el = $(views[key]);
    if (el) el.hidden = key !== view;
  });
  if (view === 'revoke') loadRevoke();
  if (view === 'logs') loadLogs();
  if (view === 'settings') loadSettings();
  if (view === 'shift') loadShift();
  if (view === 'memory') loadMemory();
  if (view === 'persona') loadPersonas();
  if (view === 'ops') loadOps();
}

function bind() {
  $$('.tab').forEach((t) => t.addEventListener('click', () => switchView(t.getAttribute('data-view'))));
  $('#newBotBtn').addEventListener('click', openWizard);
  $$('#mobileNav button[data-view]').forEach(function (b) {
    b.addEventListener('click', function () { switchView(b.getAttribute('data-view')); });
  });
  const mNew = $('#mobileNew');
  if (mNew) mNew.addEventListener('click', openWizard);
  $('#wizClose').addEventListener('click', () => { $('#wizard').hidden = true; stopQrWatch(); });
  $('#backdrop').addEventListener('click', function () { closeSheet(); closeChatSheet(); });
  $('#sheetClose').addEventListener('click', closeSheet);
  $('#sheetSave').addEventListener('click', saveSheet);
  $('#sheetToggle').addEventListener('click', async () => {
    const bot = botById(state.sheetBotId); if (!bot) return;
    await api('/api/bots/' + encodeURIComponent(bot.id) + '/work', { method: 'POST', body: { enabled: bot.work_state === 'paused' } });
    await loadBots(); closeSheet();
  });
  $('#prevChat').addEventListener('click', () => cycleSession(-1));
  $('#nextChat').addEventListener('click', () => cycleSession(1));
  $('#chatMenuBtn').addEventListener('click', () => { const m = $('#chatMenu'); m.hidden = !m.hidden; $('#friendsMenu').hidden = true; });
  $('#friendsBtn').addEventListener('click', () => { const m = $('#friendsMenu'); if (m.hidden) loadFriends(); else m.hidden = true; $('#chatMenu').hidden = true; });
  $('#chatCfgBtn').addEventListener('click', openChatSettings);
  $('#chatSheetClose').addEventListener('click', closeChatSheet);
  $('#csSave').addEventListener('click', saveChatSettings);
  $('#csBotSave').addEventListener('click', saveChatBot);
  const csSwitch = $('#csSwitchAccount');
  if (csSwitch) csSwitch.addEventListener('click', switchChatAccount);
  function bindStrategySelect(sel, key) {
    if (!sel) return;
    sel.addEventListener('change', async function () {
      const bot = botById(state.activeBotId);
      if (!bot) return;
      const body = {};
      body[key] = sel.value;
      if (key === 'proactive' && sel.value === 'off') body.proactive = '';
      try {
        await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/strategies', { method: 'POST', body: body });
        toast('策略已更新');
        await loadBots();
      } catch (e) { toast('更新失败：' + e.message, true); }
    });
  }
  const csRole = $('#csRole');
  if (csRole) csRole.addEventListener('change', async function () {
    const bot = botById(state.activeBotId);
    if (!bot) return;
    try {
      await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/role', { method: 'POST', body: { role_id: csRole.value } });
      toast(csRole.value ? '已套用角色模板' : '已改为自定义');
      await loadBots();
      openChatSettings();
    } catch (e) { toast('套用失败：' + e.message, true); }
  });
  const annSave = $('#csAnnSave');
  if (annSave) annSave.addEventListener('click', async function () {
    const bot = botById(state.activeBotId);
    if (!bot) return toast('先选机器人', true);
    const sessions = ($('#csAnnSessions').value || '').split(',').map(function (s) { return s.trim(); }).filter(Boolean);
    try {
      await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/announce_schedule', { method: 'POST', body: {
        enabled: $('#csAnnEnabled').checked,
        time: $('#csAnnTime').value || '09:00',
        sessions: sessions,
        text: ($('#csAnnounce').value || '').trim(),
      }});
      toast('定时公告已保存');
      await loadBots();
    } catch (e) { toast('保存失败：' + e.message, true); }
  });
  const announceBtn = $('#csAnnounceSend');
  if (announceBtn) announceBtn.addEventListener('click', async function () {
    const bot = botById(state.activeBotId);
    const text = ($('#csAnnounce') || {}).value || '';
    if (!bot) return toast('先选机器人', true);
    if (!state.activeSession) return toast('先选会话', true);
    if (!text.trim()) return toast('先写公告内容', true);
    try {
      await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/announce', { method: 'POST', body: { session_id: state.activeSession, text: text.trim() } });
      toast('公告已发送');
      if ($('#csAnnounce')) $('#csAnnounce').value = '';
    } catch (e) { toast('发送失败：' + e.message, true); }
  });
  bindStrategySelect($('#csPassiveStrategy'), 'passive');
  bindStrategySelect($('#csProactiveStrategy'), 'proactive');
  const csModelSel = $('#csModel');
  if (csModelSel) csModelSel.addEventListener('change', async function () {
    const bot = botById(state.activeBotId);
    if (!bot) return;
    try {
      await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/model', { method: 'POST', body: { model: csModelSel.value } });
      toast(csModelSel.value ? ('已切换模型：' + csModelSel.value) : '已改为跟随全局模型');
      await loadBots();
      openChatSettings();
    } catch (e) { toast('切换失败：' + e.message, true); }
  });
  $('#csDelete').addEventListener('click', async () => {
    const bot = botById(state.activeBotId);
    if (!bot) return;
    if (!(await confirmDialog('移除「' + bot.name + '」？该机器人的会话与消息会一并删除。'))) return;
    try {
      await api('/api/bots/' + encodeURIComponent(bot.id), { method: 'DELETE' });
      state.activeBotId = null; state.activeSession = null;
      closeChatSheet();
      toast('已移除 ' + bot.name);
      await loadBots();
      renderMessages(); renderChatHeader();
    } catch (e) { toast('移除失败：' + e.message, true); }
  });
  $('#csSync').addEventListener('click', async () => {
    try {
      const bot = botById(state.activeBotId);
      const r = await api('/api/fleet/sync', { method: 'POST', body: { bot_id: bot ? bot.id : null } });
      const bad = r.groups_synced === false;
      toast(bad ? ('OneBot 当前账号是 ' + (r.synced_account || '?') + '，未覆盖群列表') : '已同步账号与群列表', bad);
      await loadBots();
      openChatSettings();
    } catch (e) { toast('同步失败：' + e.message, true); }
  });
  $('#csAnti').addEventListener('click', async () => { const b = botById(state.activeBotId); if (!b) return; await api('/api/bots/' + b.id, { method: 'PATCH', body: { antirevoke_enabled: !b.antirevoke_enabled } }); await loadBots(); openChatSettings(); });
  $('#csWork').addEventListener('click', async () => { const b = botById(state.activeBotId); if (!b) return; await api('/api/bots/' + b.id + '/work', { method: 'POST', body: { enabled: b.work_state === 'paused' } }); await loadBots(); openChatSettings(); });
  const wbModel = $('#wbModel');
  if (wbModel) wbModel.addEventListener('change', async function () {
    const bot = botById(state.activeBotId);
    if (!bot || !wbModel.value) return;
    const parts = wbModel.value.split('|');
    try {
      await api('/api/fleet/bots/' + encodeURIComponent(bot.id) + '/model', { method: 'POST', body: { provider: parts[0], model: parts[1] } });
      toast('已切换模型：' + parts[0] + ' · ' + parts[1]);
      await loadBots();
      renderWbModel();
    } catch (e) { toast('切换失败：' + e.message, true); }
  });
  $('#chatSend').addEventListener('click', sendChat);
  $('#chatInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); }
  });
  const aiKeyInput = $('#aiKey');
  if (aiKeyInput) {
    aiKeyInput.addEventListener('focus', function () {
      if (aiKeyInput.readOnly) {
        aiKeyInput.readOnly = false;
        aiKeyInput.type = 'password';
        aiKeyInput.value = '';
        aiKeyInput.placeholder = '贴新的 API Key';
      }
    });
    aiKeyInput.addEventListener('blur', function () {
      if (!aiKeyInput.value.trim() && aiKeyInput.dataset.hint) setKeyField(aiKeyInput.dataset.hint);
    });
  }
  const aiSaveBtn = $('#aiSave');
  if (aiSaveBtn) aiSaveBtn.addEventListener('click', saveSettings);
  let autoSaveTimer = null;
  function scheduleAutoSave() {
    if (autoSaveTimer) clearTimeout(autoSaveTimer);
    autoSaveTimer = setTimeout(function () { saveSettings(true); }, 700);
  }
  ['aiBase', 'aiModel', 'aiKey', 'cfgAiEnabled', 'cfgMention', 'cfgCooldown', 'cfgMaxTokens'].forEach(function (id) {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener('change', scheduleAutoSave);
    if (el.tagName === 'INPUT' && el.type === 'text') el.addEventListener('input', scheduleAutoSave);
  });
  const aiTestBtn = $('#aiTest');
  if (aiTestBtn) aiTestBtn.addEventListener('click', testAi);
  const aiProBtn = $('#aiProactiveTest');
  if (aiProBtn) aiProBtn.addEventListener('click', testProactive);
  const SETTINGS_INDEX = [
    { pane: 'ai', title: 'AI 模型', keys: 'AI 模型 厂商 deepseek kimi 千问 腾讯 密钥 key 模型 内置 本地 ollama 测试连接' },
    { pane: 'strategy', title: '对话策略', keys: '对话策略 策略 @ 冷却 概率 上限 时段 主动答疑 值班活跃 静默' },
    { pane: 'roles', title: '角色与值班', keys: '角色 管家 值班客服 值班 交接 人设' },
    { pane: 'announce', title: '公告与主动', keys: '公告 主动 定时 发布 试发' },
    { pane: 'insights', title: '效果看板', keys: '看板 数据 统计 延迟 命中 模型分布 收发' },
    { pane: 'gateway', title: '内置驱动', keys: '驱动 安装 启动 停止 卸载 snowluma 自启' },
  ];
  const sInput = $('#settingsSearch');
  const sRes = $('#settingsResults');
  if (sInput && sRes) {
    const render = function () {
      const q = sInput.value.trim().toLowerCase();
      if (!q) { sRes.hidden = true; sRes.innerHTML = ''; return; }
      const hits = SETTINGS_INDEX.filter(function (it) {
        return it.title.toLowerCase().includes(q) || it.keys.toLowerCase().includes(q);
      });
      sRes.innerHTML = hits.length
        ? hits.map(function (it) { return '<button data-pane="' + it.pane + '">' + esc(it.title) + '</button>'; }).join('')
        : '<button disabled>没有匹配项</button>';
      sRes.hidden = false;
      $$('#settingsResults button').forEach(function (b) {
        b.addEventListener('click', function () {
          const pane = b.getAttribute('data-pane');
          if (pane) switchSettingsPane(pane);
          sRes.hidden = true;
          sInput.value = '';
        });
      });
    };
    sInput.addEventListener('input', render);
    sInput.addEventListener('focus', render);
    sInput.addEventListener('blur', function () { setTimeout(function () { sRes.hidden = true; }, 150); });
  }
  $$('#settingsNav button').forEach(function (b) {
    b.addEventListener('click', function () { switchSettingsPane(b.getAttribute('data-pane')); });
  });
  const logRefresh = $('#logRefresh');
  if (logRefresh) logRefresh.addEventListener('click', loadLogs);
  const logClear = $('#logClear');
  if (logClear) logClear.addEventListener('click', function () {
    logClearedAt = Date.now();
    loadLogs();
    toast('已清空视图（服务端记录仍保留）');
  });
  const logLevel = $('#logLevel');
  if (logLevel) logLevel.addEventListener('change', loadLogs);
  startLogTimer();
  const replySave = $('#replySave');
  if (replySave) replySave.addEventListener('click', saveSettings);
  const proSave = $('#proactiveSave');
  if (proSave) proSave.addEventListener('click', saveSettings);
  const drvRefresh = $('#drvRefresh');
  if (drvRefresh) drvRefresh.addEventListener('click', () => driverAction('refresh'));
  const drvStart = $('#drvStart');
  if (drvStart) drvStart.addEventListener('click', () => driverAction('start'));
  const drvStop = $('#drvStop');
  if (drvStop) drvStop.addEventListener('click', () => driverAction('stop'));
  const drvInstallStart = $('#drvInstallStart');
  if (drvInstallStart) drvInstallStart.addEventListener('click', () => driverAction('install'));
  const drvUninstall = $('#drvUninstall');
  if (drvUninstall) drvUninstall.addEventListener('click', () => driverAction('uninstall'));
  const drvAuto = $('#drvAuto');
  if (drvAuto) drvAuto.addEventListener('change', saveDriverAuto);
  const gwRefresh = $('#gwRefresh');
  if (gwRefresh) gwRefresh.addEventListener('click', async function () {
    await loadSettings();
    toast('已刷新');
  });
  const gwStart = $('#gwStart');
  if (gwStart) gwStart.addEventListener('click', async function () {
    try {
      await api('/api/gateway/start', { method: 'POST' });
      toast('驱动启动中…');
      setTimeout(loadSettings, 2500);
    } catch (e) { toast('启动失败：' + e.message, true); }
  });
  const offSave = $('#offSave');
  if (offSave) offSave.addEventListener('click', saveOfficial);
  const offTest = $('#offTest');
  if (offTest) offTest.addEventListener('click', testOfficial);
  $('#dutySave').addEventListener('click', saveDuty);
  bindConsole();

  document.addEventListener('click', (e) => {
    const menu = $('#chatMenu');
    if (menu && !e.target.closest('#chatMenu') && !e.target.closest('#chatMenuBtn')) menu.hidden = true;
  });
}

async function boot() {
  bind();
  try {
    const info = await api('/api/system/info');
    state.webVersion = info.web_version || '';
  } catch (e) { state.webVersion = ''; }
  setInterval(async function () {
    try {
      const info = await api('/api/system/info');
      const v = info.web_version || '';
      if (v && state.webVersion && v !== state.webVersion) location.reload();
    } catch (e) { /* 服务重启中，等待下一轮 */ }
  }, 8000);
  await loadBots();
  renderWbModel();
  loadShift();
  await loadActivity();
  await loadSettings();
  connect();
  refreshGateway();
  const hash = (location.hash || '').replace('#', '');
  if (['settings', 'revoke', 'logs', 'shift', 'memory', 'persona', 'ops'].indexOf(hash) !== -1) switchView(hash);
  if (hash.indexOf('settings-') === 0) {
    switchView('settings');
    switchSettingsPane(hash.slice('settings-'.length));
  }
  if (hash === 'chatcfg') { switchView('workbench'); setTimeout(openChatSettings, 900); }
  if (hash === 'new') openWizard();
  const wizHash = {
    'new-dream': ['qq-dream', 'qr'],
    'new-official': ['qq-official', 'manual'],
    'new-qq': ['qq-dream', 'qr'],
    'new-qq-manual': ['qq-official', 'manual'],
  }[hash];
  if (wizHash) {
    openWizard();
    state.wiz.platform = wizHash[0];
    state.wiz.view = wizHash[1];
    renderWizard();
  }
  setInterval(refreshGateway, 5000);
  setInterval(loadActivity, 8000);
  setInterval(function () { if (state.activeSession) loadMessages(); }, 6000);
}

boot();