/* ==========================================================================
   CCP Channel · 调度台（任务看板）
   - 数据：GET /channel/api/channel/tasks?limit=20；接口未就绪时用内置样例并标记“演示数据”
   - 批准：content_sha256 前 6 位匹配后启用；POST /channel/api/channel/tasks/{id}/approve
     携带 approver token（仅 sessionStorage，不写 URL / 持久存储 / 控制台）
   - 只读 / 离线 / 演示态不发起写请求
   - 无外链、无 CDN、无 console 输出
   ========================================================================== */
(function () {
  'use strict';

  var API_URL = '/channel/api/channel/tasks?limit=20';
  var CACHE_KEY = 'ccp.dispatch.snapshot.v1';
  var APPROVER_KEY = 'ccp.dispatch.approver.v1';
  var APPROVE_TIMEOUT = 10000;
  var MAX_CACHE = 20;

  var MANUAL_REASONS = ['manual_captcha', 'account_risk', 'verify_required'];

  var PLATFORM_NAMES = { douyin: '抖音', xhs: '小红书', wechat: '微信' };
  var INTENT_NAMES = {
    collect: '采集', publish: '发布', reply: '回复', dm: '私信',
    like: '点赞', moments: '朋友圈', analyze: '分析', mixed: '混合'
  };
  var STATE_NAMES = {
    queued: '排队中', running: '执行中', waiting_approval: '待批准',
    succeeded: '已完成', failed: '失败', rolled_back: '已回滚', cancelled: '已取消'
  };
  var STATE_TONES = {
    queued: 'gray', running: 'blue', waiting_approval: 'amber',
    succeeded: 'green', failed: 'red', rolled_back: 'purple', cancelled: 'gray'
  };
  var WAIT_NAMES = {
    content_approval: '内容待批', manual_captcha: '人工验证码',
    account_risk: '账号风险', verify_required: '需二次验证', quota: '配额等待'
  };
  var RISK_NAMES = { read: '只读', write: '写操作', high: '高风险' };
  var RISK_TONES = { read: 'gray', write: 'blue', high: 'red' };
  var STEP_NAMES = {
    pending: '待执行', running: '执行中', succeeded: '完成',
    failed: '失败', waiting_approval: '待批', skipped: '跳过'
  };
  var APPROVAL_NAMES = {
    pending: '待批准', approved: '已批准', rejected: '已拒绝', expired: '已过期', none: '无需审批'
  };
  var APPROVAL_TONES = { pending: 'amber', approved: 'green', rejected: 'red', expired: 'gray', none: 'gray' };
  var MODE_NAMES = { official: '官方开放平台', rpa: '本地 RPA 设备' };

  var S = {
    tasks: [],
    source: 'loading',       /* loading | live | demo | stale | offline */
    view: 'loading',         /* loading | ready | empty | offline */
    filter: 'all',
    q: '',
    error: null,
    demoReason: null,
    loading: false,
    lastSync: 0,
    hasLive: false,
    readOnly: false,
    targetId: null
  };

  var els = {};
  var toastTimer = 0;
  var searchTimer = 0;

  /* --------------------------------------------------------------- helpers */
  function $(sel, root) { return (root || document).querySelector(sel); }

  function el(tag, attrs, ...children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var val = attrs[key];
        if (val === undefined || val === null || val === false) return;
        if (key === 'class') node.className = val;
        else if (key === 'text') node.textContent = val;
        else if (key === 'dataset') Object.assign(node.dataset, val);
        else if (val === true) node.setAttribute(key, '');
        else node.setAttribute(key, String(val));
      });
    }
    appendAll(node, children);
    return node;
  }

  function appendAll(node, children) {
    if (children === undefined || children === null) return;
    var list = Array.isArray(children) ? children : [children];
    list.forEach(function (child) {
      if (child === null || child === undefined || child === false) return;
      if (Array.isArray(child)) { appendAll(node, child); return; }
      if (child.nodeType) node.appendChild(child);
      else node.appendChild(document.createTextNode(String(child)));
    });
  }

  function txt(value, fallback) {
    if (value === null || value === undefined || value === '') return fallback === undefined ? '—' : fallback;
    return String(value);
  }

  function obj(value) {
    return value && typeof value === 'object' ? value : {};
  }

  function arr(value) {
    return Array.isArray(value) ? value : [];
  }

  function num(value, fallback) {
    var n = Number(value);
    return isFinite(n) ? n : (fallback === undefined ? 0 : fallback);
  }

  function pad(n) { return String(n).padStart(2, '0'); }

  var FMT = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  });

  function toDate(ts) {
    if (ts === null || ts === undefined || ts === '') return null;
    if (ts instanceof Date) return isNaN(ts.getTime()) ? null : ts;
    if (typeof ts === 'number') {
      if (!isFinite(ts)) return null;
      var ms = ts < 1e12 ? ts * 1000 : ts;
      var d = new Date(ms);
      return isNaN(d.getTime()) ? null : d;
    }
    var p = Date.parse(String(ts));
    return isNaN(p) ? null : new Date(p);
  }

  function fmtTime(ts) {
    var d = toDate(ts);
    if (!d) return '—';
    return FMT.format(d).replace(/\//g, '-');
  }

  function fmtShort(ts) {
    var d = toDate(ts);
    if (!d) return '—';
    var s = FMT.format(d).replace(/\//g, '-');
    return s.length >= 16 ? s.slice(5) : s;
  }

  function fmtRelative(ts) {
    var d = toDate(ts);
    if (!d) return '';
    var diff = Date.now() - d.getTime();
    if (diff < 0) {
      var ahead = Math.round(-diff / 60000);
      return ahead < 60 ? ahead + ' 分钟后' : Math.round(ahead / 60) + ' 小时后';
    }
    if (diff < 60000) return '刚刚';
    if (diff < 3600000) return Math.floor(diff / 60000) + ' 分钟前';
    if (diff < 86400000) return Math.floor(diff / 3600000) + ' 小时前';
    return fmtShort(ts);
  }

  function fmtDuration(ms) {
    if (!isFinite(ms) || ms < 0) return '—';
    var sec = Math.round(ms / 1000);
    if (sec < 60) return sec + ' 秒';
    var min = Math.floor(sec / 60);
    if (min < 60) return min + ' 分 ' + (sec % 60) + ' 秒';
    return Math.floor(min / 60) + ' 小时 ' + (min % 60) + ' 分';
  }

  function fmtBytes(bytes) {
    var n = Number(bytes);
    if (!isFinite(n) || n <= 0) return '—';
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1048576).toFixed(1) + ' MB';
  }

  function expiresText(ts) {
    var d = toDate(ts);
    if (!d) return '—';
    var diff = d.getTime() - Date.now();
    if (diff <= 0) return fmtTime(ts) + '（已过期）';
    var min = Math.ceil(diff / 60000);
    return fmtTime(ts) + '（剩余 ' + min + ' 分钟）';
  }

  function platformName(key) { return PLATFORM_NAMES[key] || key || '未知平台'; }
  function intentName(key) { return INTENT_NAMES[key] || key || '—'; }
  function stateName(key) { return STATE_NAMES[key] || key || '未知'; }
  function waitName(key) { return WAIT_NAMES[key] || key || '—'; }
  function riskName(key) { return RISK_NAMES[key] || key || '—'; }
  function stepName(key) { return STEP_NAMES[key] || key || '—'; }
  function approvalName(key) { return APPROVAL_NAMES[key] || key || '—'; }
  function modeName(key) { return MODE_NAMES[key] || key || '—'; }

  function safeUrl(url) {
    return typeof url === 'string' && /^https?:\/\//i.test(url) ? url : null;
  }

  function safeImage(url) {
    if (typeof url !== 'string' || !url) return null;
    if (/^https?:\/\//i.test(url) || /^data:image\//i.test(url)) return url;
    return null;
  }

  function pill(text, tone, extra) {
    return el('span', {
      class: 'pill pill-' + (tone || 'gray') + (extra ? ' ' + extra : ''),
      text: text
    });
  }

  function chip(text, cls) {
    return el('span', { class: 'chip' + (cls ? ' ' + cls : ''), text: text });
  }

  function mono(text, cls) {
    return el('span', { class: 'mono' + (cls ? ' ' + cls : ''), text: txt(text) });
  }

  function copyBtn(value, label) {
    return el('button', {
      type: 'button',
      class: 'mini',
      'data-copy': value,
      title: '复制' + (label || ''),
      'aria-label': '复制' + (label || '')
    }, '复制');
  }

  function rows(items) {
    var dl = el('dl', { class: 'rows' });
    items.forEach(function (item) {
      if (!item) return;
      var label = item[0];
      var value = item[1];
      var cls = item[2] || '';
      var dd = el('dd', { class: cls });
      appendValue(dd, value);
      dl.appendChild(el('dt', { text: label }));
      dl.appendChild(dd);
    });
    return dl;
  }

  function appendValue(node, value) {
    if (value === null || value === undefined || value === '') {
      node.appendChild(el('span', { class: 'dim', text: '—' }));
      return;
    }
    if (Array.isArray(value)) {
      value.forEach(function (item, idx) {
        if (idx) node.appendChild(document.createTextNode(' '));
        appendValue(node, item);
      });
      return;
    }
    if (value.nodeType) { node.appendChild(value); return; }
    node.appendChild(document.createTextNode(String(value)));
  }

  /* --------------------------------------------------------------- toast */
  function showToast(message, tone) {
    if (!els.toast) return;
    els.toast.hidden = false;
    els.toast.textContent = message;
    els.toast.dataset.tone = tone || 'info';
    clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      els.toast.hidden = true;
    }, 3600);
  }

  function copyText(value) {
    var text = String(value || '');
    if (!text) return Promise.resolve(false);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { return true; }).catch(function () {
        return legacyCopy(text);
      });
    }
    return Promise.resolve(legacyCopy(text));
  }

  function legacyCopy(text) {
    try {
      var area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.left = '-9999px';
      document.body.appendChild(area);
      area.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(area);
      return ok;
    } catch (err) {
      return false;
    }
  }

  /* ---------------------------------------------------------- data cache */
  function readCache() {
    try {
      var raw = window.sessionStorage.getItem(CACHE_KEY);
      if (!raw) return null;
      var parsed = JSON.parse(raw);
      if (!parsed || !Array.isArray(parsed.tasks)) return null;
      return { tasks: parsed.tasks.slice(0, MAX_CACHE), ts: num(parsed.ts, 0) };
    } catch (err) {
      return null;
    }
  }

  function writeCache(tasks, ts) {
    try {
      window.sessionStorage.setItem(CACHE_KEY, JSON.stringify({
        ts: ts,
        tasks: tasks.slice(0, MAX_CACHE)
      }));
    } catch (err) {
      /* sessionStorage 不可用时不影响页面 */
    }
  }

  /* -------------------------------------------------------- approver token */
  function readApproverToken() {
    try {
      return window.sessionStorage.getItem(APPROVER_KEY) || '';
    } catch (err) {
      return '';
    }
  }

  function saveApproverToken(value) {
    try {
      if (value) window.sessionStorage.setItem(APPROVER_KEY, value);
      else window.sessionStorage.removeItem(APPROVER_KEY);
    } catch (err) {
      /* 会话存储不可用时仅保留在当前页面输入框 */
    }
  }

  function approverToken() {
    if (els.approver && typeof els.approver.value === 'string') {
      return els.approver.value.trim();
    }
    return readApproverToken().trim();
  }

  /* ------------------------------------------------------------- approval */
  function setApproveBusy(btn, busy) {
    if (!btn) return;
    if (busy) {
      btn.dataset.busy = '1';
      btn.disabled = true;
      btn.setAttribute('aria-busy', 'true');
      btn.textContent = '提交中…';
    } else {
      delete btn.dataset.busy;
      btn.removeAttribute('aria-busy');
      btn.textContent = '批准';
      btn.disabled = false;
    }
  }

  function approveErrorInfo(err) {
    var payload = err && err.payload && typeof err.payload === 'object' ? err.payload : {};
    var code = payload.code || payload.error;
    var message = payload.message || payload.detail || payload.error_message;
    if (!code && err && err.name === 'AbortError') code = 'timeout';
    if (!code && err && err.status) code = 'http_' + err.status;
    if (!code) code = 'network';
    if (!message && err && err.name === 'AbortError') message = '请求超时（10 秒）';
    if (!message && err && err.message) message = err.message;
    return {
      code: String(code),
      message: typeof message === 'string' ? message : ''
    };
  }

  function postApproval(taskId, hash, confirmWord, token) {
    var url = '/channel/api/channel/tasks/' + encodeURIComponent(taskId) + '/approve';
    var controller = new AbortController();
    var timer = window.setTimeout(function () { controller.abort(); }, APPROVE_TIMEOUT);
    return fetch(url, {
      method: 'POST',
      headers: {
        'Authorization': 'Bearer ' + token,
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify({
        decision: 'approve',
        content_sha256: hash,
        confirm_word: confirmWord,
        reason: 'dispatch page approve'
      }),
      cache: 'no-store',
      signal: controller.signal
    }).then(function (res) {
      return res.text().then(function (body) {
        var payload = null;
        if (body) {
          try { payload = JSON.parse(body); } catch (err) { payload = null; }
        }
        if (!res.ok) {
          var error = new Error('HTTP ' + res.status);
          error.status = res.status;
          error.payload = payload;
          throw error;
        }
        return payload && typeof payload === 'object' ? payload : {};
      });
    }).finally(function () {
      clearTimeout(timer);
    });
  }

  function refreshAfterApproval() {
    if (!S.loading) return loadTasks();
    return new Promise(function (resolve) {
      var started = Date.now();
      (function wait() {
        if (!S.loading) { resolve(loadTasks()); return; }
        if (Date.now() - started > 8000) { resolve(null); return; }
        window.setTimeout(wait, 150);
      })();
    });
  }

  /* ------------------------------------------------------------- loading */
  function fetchTasks() {
    var controller = new AbortController();
    var timer = window.setTimeout(function () { controller.abort(); }, 6000);
    return fetch(API_URL, {
      method: 'GET',
      headers: { 'Accept': 'application/json' },
      cache: 'no-store',
      signal: controller.signal
    }).then(function (res) {
      return res.text().then(function (body) {
        var payload = null;
        if (body) {
          try { payload = JSON.parse(body); } catch (err) { payload = null; }
        }
        if (!res.ok) {
          var e = new Error('HTTP ' + res.status);
          e.status = res.status;
          e.payload = payload;
          throw e;
        }
        if (payload === null) {
          throw new Error('响应不是有效 JSON');
        }
        return payload;
      });
    }).finally(function () {
      clearTimeout(timer);
    });
  }

  function normalizeList(payload) {
    if (Array.isArray(payload)) return payload;
    if (!payload || typeof payload !== 'object') return [];
    if (Array.isArray(payload.items)) return payload.items;
    if (Array.isArray(payload.tasks)) return payload.tasks;
    if (Array.isArray(payload.data)) return payload.data;
    if (payload.data && Array.isArray(payload.data.items)) return payload.data.items;
    return [];
  }

  function normalizeTask(raw, index) {
    var t = obj(raw);
    var approval = t.approval && typeof t.approval === 'object' ? Object.assign({}, t.approval) : null;
    if (approval && !approval.status) {
      var decision = String(approval.decision || '').toLowerCase();
      approval.status = decision === 'approve' || decision === 'approved'
        ? 'approved'
        : (decision === 'reject' || decision === 'rejected' ? 'rejected' : 'pending');
    }
    if (approval && approval.required === undefined) {
      approval.required = approval.status === 'pending';
    }
    var base = Object.assign({}, t);
    base.task_id = txt(t.task_id || t.id, 'tsk_unknown_' + index);
    base.title = txt(t.title, '未命名任务');
    base.intent = txt(t.intent, 'mixed');
    base.platform = txt(t.platform, 'douyin');
    base.account_id = txt(t.account_id, '—');
    base.account_name = txt(t.account_name || t.account_display_name, '');
    base.channel_mode = txt(t.channel_mode, 'official');
    base.target_ref = obj(t.target_ref);
    base.preview = obj(t.preview);
    base.content_artifact_id = t.content_artifact_id || '';
    base.content_sha256 = t.content_sha256 || (approval && approval.content_sha256) || '';
    base.state = txt(t.state, 'queued');
    base.risk = txt(t.risk, 'read');
    base.priority = txt(t.priority, 'P2');
    base.steps = arr(t.steps);
    base.attempts = num(t.attempts, 0);
    base.max_attempts = num(t.max_attempts, 3);
    base.idempotency_key = txt(t.idempotency_key, '');
    base.dedupe_key = txt(t.dedupe_key, '');
    base.approval = approval;
    base.artifacts = arr(t.artifacts);
    base.evidence = obj(t.evidence);
    base.quota = obj(t.quota);
    base.error = t.error && typeof t.error === 'object' ? t.error : null;
    base.created_at = t.created_at || null;
    base.started_at = t.started_at || null;
    base.finished_at = t.finished_at || null;
    base.bot_id = t.bot_id || '';
    base.thread_id = t.thread_id || '';
    base.room_id = t.room_id || '';
    return base;
  }

  function describeError(err) {
    if (err && err.name === 'AbortError') {
      return {
        code: 'timeout',
        title: '请求超时',
        detail: 'GET ' + API_URL + '\n6 秒内没有响应。'
      };
    }
    if (err && err.status) {
      var serverMsg = '';
      if (err.payload && typeof err.payload === 'object') {
        serverMsg = err.payload.detail || err.payload.message || err.payload.error || '';
        if (typeof serverMsg !== 'string') serverMsg = '';
      }
      return {
        code: 'http_' + err.status,
        title: 'HTTP ' + err.status,
        detail: 'GET ' + API_URL + '\nHTTP ' + err.status + (serverMsg ? '\n' + serverMsg : '')
      };
    }
    return {
      code: 'network',
      title: '网络错误',
      detail: 'GET ' + API_URL + '\n' + (err && err.message ? err.message : '无法连接控制面接口。')
    };
  }

  function enterOffline(info) {
    var cache = readCache();
    S.source = 'offline';
    S.readOnly = true;
    S.error = info || null;
    if (!(S.hasLive && S.tasks.length)) {
      S.tasks = cache ? cache.tasks.map(normalizeTask) : [];
      if (cache) S.lastSync = cache.ts;
    }
    S.view = S.tasks.length ? 'ready' : 'offline';
    renderAll();
  }

  function loadTasks(options) {
    var opts = options || {};
    if (S.loading) return Promise.resolve();
    S.loading = true;
    S.error = null;
    setRefreshBusy(true);
    if (!S.tasks.length) {
      S.view = 'loading';
      renderList();
    }
    setChrome();

    var started = Date.now();
    var minDelay = opts.initial ? 420 : 0;

    var work = fetchTasks().then(function (payload) {
      var list = normalizeList(payload).slice(0, MAX_CACHE).map(normalizeTask);
      var wait = Math.max(0, minDelay - (Date.now() - started));
      return new Promise(function (resolve) {
        window.setTimeout(function () {
          resolve(list);
        }, wait);
      });
    }).then(function (list) {
      S.tasks = list;
      S.hasLive = true;
      S.source = 'live';
      S.view = list.length ? 'ready' : 'empty';
      S.error = null;
      S.demoReason = null;
      S.readOnly = false;
      S.lastSync = Date.now();
      writeCache(list, S.lastSync);
      S.loading = false;
      setRefreshBusy(false);
      renderAll();
      if (opts.toast) showToast('已同步 ' + list.length + ' 条任务');
    }).catch(function (err) {
      var info = describeError(err);
      S.loading = false;
      setRefreshBusy(false);

      if (navigator.onLine === false) {
        enterOffline(info);
        if (opts.toast) showToast('网络离线，已切换到只读快照', 'warn');
        return;
      }

      if (S.hasLive && S.tasks.length) {
        S.error = info;
        S.source = 'stale';
        S.view = 'ready';
        S.readOnly = false;
        renderAll();
        if (opts.toast) showToast('刷新失败，保留上次同步数据', 'warn');
        return;
      }

      S.error = info;
      S.source = 'demo';
      S.demoReason = 'fallback';
      S.tasks = buildSamples();
      S.view = 'ready';
      S.readOnly = false;
      renderAll();
      if (opts.toast) showToast('接口未就绪，已切换到演示数据', 'warn');
    });

    return work;
  }

  /* --------------------------------------------------------------- chrome */
  function setRefreshBusy(busy) {
    if (!els.refresh) return;
    els.refresh.disabled = busy;
    els.refresh.classList.toggle('is-busy', busy);
    els.refresh.setAttribute('aria-busy', busy ? 'true' : 'false');
  }

  function setChrome() {
    var src = S.source;
    var syncing = S.loading;
    var badgeText = syncing ? '同步中' : ({
      loading: '连接中', live: '实时数据', demo: '演示数据',
      stale: '上次同步', offline: '离线只读'
    }[src] || '连接中');
    els.sourceBadge.dataset.source = syncing ? 'loading' : src;
    els.sourceBadge.textContent = badgeText;

    var connState = syncing ? 'syncing' : ({
      loading: 'syncing', live: 'live', demo: 'demo',
      stale: 'stale', offline: 'offline'
    }[src] || 'syncing');
    els.conn.dataset.state = connState;

    var connText = '';
    if (syncing) connText = '正在同步';
    else if (src === 'live') connText = '已同步 ' + fmtShort(S.lastSync);
    else if (src === 'demo') connText = '接口未就绪';
    else if (src === 'stale') connText = '刷新失败';
    else if (src === 'offline') connText = '网络离线';
    else connText = '正在同步';
    els.connText.textContent = connText;

    if (S.lastSync) {
      els.lastSync.textContent = '最近同步 ' + fmtTime(S.lastSync) + '（UTC+8）';
    } else {
      els.lastSync.textContent = '尚未同步';
    }
  }

  /* ---------------------------------------------------------------- KPIs */
  var KPI_DEFS = [
    { key: 'waiting', label: '待批', tone: 'warn' },
    { key: 'running', label: '执行中', tone: '' },
    { key: 'manual', label: '待人工', tone: 'bad' },
    { key: 'done', label: '已完成', tone: 'ok' },
    { key: 'failed', label: '失败', tone: 'bad' }
  ];

  function isManual(t) {
    return MANUAL_REASONS.indexOf(t.wait_reason) >= 0;
  }

  function matchesFilter(t, key) {
    if (key === 'all') return true;
    if (key === 'waiting') return t.state === 'waiting_approval' && !isManual(t);
    if (key === 'running') return t.state === 'running' && !isManual(t);
    if (key === 'manual') return isManual(t);
    if (key === 'done') return t.state === 'succeeded';
    if (key === 'failed') return t.state === 'failed';
    return true;
  }

  function countFilter(key) {
    return S.tasks.reduce(function (acc, t) {
      return acc + (matchesFilter(t, key) ? 1 : 0);
    }, 0);
  }

  function renderKpis() {
    els.kpis.textContent = '';
    KPI_DEFS.forEach(function (def) {
      var count = countFilter(def.key);
      var btn = el('button', {
        type: 'button',
        class: 'kpi' + (S.filter === def.key ? ' is-active' : ''),
        'data-kpi': def.key,
        'data-tone': def.tone || 'neutral',
        'aria-pressed': S.filter === def.key ? 'true' : 'false',
        title: '筛选：' + def.label
      },
        el('span', { class: 'kpi-num', text: String(count) }),
        el('span', { class: 'kpi-label', text: def.label })
      );
      els.kpis.appendChild(btn);
    });
  }

  function renderFilters() {
    var defs = [{ key: 'all', label: '全部' }].concat(KPI_DEFS.map(function (d) {
      return { key: d.key, label: d.label };
    }));
    els.filters.textContent = '';
    defs.forEach(function (def) {
      var btn = el('button', {
        type: 'button',
        role: 'tab',
        class: 'filter' + (S.filter === def.key ? ' is-active' : ''),
        'data-filter': def.key,
        'aria-selected': S.filter === def.key ? 'true' : 'false'
      },
        el('span', { text: def.label }),
        el('span', { class: 'filter-count', text: String(countFilter(def.key)) })
      );
      els.filters.appendChild(btn);
    });
  }

  /* ------------------------------------------------------------- banners */
  function renderBanners() {
    els.banners.textContent = '';
    var banners = [];

    if (S.source === 'offline') {
      var offline = el('div', { class: 'banner banner-offline', role: 'status', 'data-view': 'offline' });
      offline.appendChild(el('b', { text: '离线 · 只读快照' }));
      offline.appendChild(el('span', {
        text: S.lastSync
          ? '展示 ' + fmtTime(S.lastSync) + ' 的最后快照；所有写操作与审批已禁用。'
          : '当前没有可用快照，写操作与审批已禁用。'
      }));
      var oa = el('div', { class: 'banner-actions' });
      oa.appendChild(el('button', { type: 'button', class: 'btn', 'data-retry': '', text: '重试连接' }));
      offline.appendChild(oa);
      banners.push(offline);
    }

    if (S.error && S.source !== 'offline') {
      var isStale = S.source === 'stale';
      var errBox = el('div', {
        class: 'banner ' + (isStale ? 'banner-stale' : 'banner-error'),
        role: 'alert',
        'data-view': 'error'
      });
      errBox.appendChild(el('b', {
        text: isStale ? '刷新失败，保留上次同步数据' : '任务接口不可用，已切换到演示数据'
      }));
      errBox.appendChild(el('span', {
        class: 'banner-code',
        text: 'GET ' + API_URL + ' · ' + (S.error.title || S.error.code)
      }));
      var ea = el('div', { class: 'banner-actions' });
      ea.appendChild(el('button', { type: 'button', class: 'btn btn-ghost', 'data-retry': '', text: '重试' }));
      errBox.appendChild(ea);
      var det = el('details');
      det.appendChild(el('summary', { text: '错误详情' }));
      det.appendChild(el('pre', { class: 'banner-detail', text: S.error.detail || S.error.title || '未知错误' }));
      errBox.appendChild(det);
      banners.push(errBox);
    }

    if (S.source === 'demo') {
      var demo = el('div', { class: 'banner banner-demo', role: 'status', 'data-view': 'demo' });
      demo.appendChild(el('b', { text: '演示数据' }));
      demo.appendChild(el('span', {
        text: S.demoReason === 'manual'
          ? '当前展示内置样例（' + S.tasks.length + ' 条），不代表真实任务。'
          : '接口未就绪，以下为内置样例（' + S.tasks.length + ' 条），不代表真实任务；接口恢复后自动切换。'
      }));
      banners.push(demo);
    }

    banners.forEach(function (b) { els.banners.appendChild(b); });
  }

  /* ---------------------------------------------------------- state panel */
  function statePanel(opts) {
    var panel = el('div', { class: 'state-panel', role: 'status' });
    panel.appendChild(el('div', { class: 'state-icon' + (opts.tone ? ' is-' + opts.tone : ''), text: opts.icon || '·' }));
    panel.appendChild(el('h2', { text: opts.title }));
    panel.appendChild(el('p', { text: opts.desc }));
    if (opts.actions && opts.actions.length) {
      var actions = el('div', { class: 'state-actions' });
      opts.actions.forEach(function (a) { actions.appendChild(a); });
      panel.appendChild(actions);
    }
    return panel;
  }

  function emptyPanel() {
    return statePanel({
      icon: '∅',
      title: '还没有任务',
      desc: '接口已连通，当前 0 条任务。在 MengBot 里 @派工，或等 P1 接入主控制台后从“新建”创建。',
      actions: [
        el('button', { type: 'button', class: 'btn btn-primary', disabled: true, title: 'P1 接入主控制台后开放', text: '新建任务（P1）' }),
        el('button', { type: 'button', class: 'btn', 'data-demo': '', text: '查看示例' })
      ]
    });
  }

  function offlinePanel() {
    return statePanel({
      tone: 'bad',
      icon: '!',
      title: '离线，且没有可用快照',
      desc: '网络断开时调度台只能读取最后一次成功同步的快照。恢复连接后会自动重试。',
      actions: [
        el('button', { type: 'button', class: 'btn btn-primary', 'data-retry': '', text: '重试连接' }),
        el('button', { type: 'button', class: 'btn', 'data-demo': '', text: '查看示例' })
      ]
    });
  }

  function filteredEmpty() {
    return statePanel({
      icon: '⌕',
      title: '当前筛选下没有任务',
      desc: '换一个状态，或清空搜索条件再试。',
      actions: [
        el('button', {
          type: 'button', class: 'btn', 'data-reset-filter': '', text: '清除筛选'
        })
      ]
    });
  }

  /* -------------------------------------------------------------- skeleton */
  function skeletonCard() {
    var card = el('div', { class: 'task skeleton', 'aria-hidden': 'true' });
    var head = el('div', { class: 'task-head' });
    var title = el('div', { class: 'task-title' });
    title.appendChild(el('div', { class: 'sk-line w40' }));
    title.appendChild(el('div', { class: 'sk-line w60' }));
    title.appendChild(el('div', { class: 'sk-line w80' }));
    head.appendChild(title);
    card.appendChild(head);
    var fields = el('div', { class: 'fields' });
    for (var i = 0; i < 6; i += 1) fields.appendChild(el('div', { class: 'sk-field' }));
    card.appendChild(fields);
    return card;
  }

  /* --------------------------------------------------------------- fields */
  function fieldSection(index, label, key) {
    var sec = el('section', {
      class: 'field',
      'data-group': key,
      'aria-label': label
    });
    sec.appendChild(el('h3', { class: 'field-head' },
      el('span', { class: 'field-num', text: pad(index) }),
      el('span', { text: label })
    ));
    return sec;
  }

  function targetText(ref) {
    var map = { work_id: '作品', note_id: '笔记', comment_id: '评论', conv_id: '会话' };
    var parts = Object.keys(ref || {}).filter(function (k) {
      return ref[k] !== null && ref[k] !== undefined && ref[k] !== '' && map[k];
    }).map(function (k) {
      return map[k] + ' ' + ref[k];
    });
    return parts.length ? parts.join(' · ') : '新对象（未指定）';
  }

  function previewNode(preview) {
    var wrap = el('div', { class: 'preview' });
    if (preview.title) {
      wrap.appendChild(el('div', { class: 'preview-title', text: String(preview.title) }));
    }
    var body = preview.body || preview.text || preview.summary;
    if (body) {
      var s = String(body);
      wrap.appendChild(el('div', {
        class: 'preview-body',
        text: s.length > 120 ? s.slice(0, 120) + '…' : s
      }));
    }
    var images = arr(preview.images).concat(preview.image ? [preview.image] : []);
    if (images.length) {
      var thumbs = el('div', { class: 'thumbs' });
      images.slice(0, 3).forEach(function (src, idx) {
        var safe = safeImage(src);
        if (safe) {
          thumbs.appendChild(el('img', {
            class: 'thumb',
            src: safe,
            alt: '预览图 ' + (idx + 1),
            loading: 'lazy'
          }));
        } else {
          thumbs.appendChild(el('div', { class: 'thumb-fallback', text: '图 ' + (idx + 1) }));
        }
      });
      wrap.appendChild(thumbs);
    }
    var topics = arr(preview.topics || preview.tags);
    if (topics.length) {
      var tags = el('div', { class: 'tags' });
      topics.slice(0, 5).forEach(function (topic) {
        tags.appendChild(el('span', { class: 'tag', text: '#' + String(topic) }));
      });
      wrap.appendChild(tags);
    }
    if (!preview.title && !body && !images.length && !topics.length) {
      wrap.appendChild(el('span', { class: 'muted', text: '无内容预览' }));
    }
    return wrap;
  }

  function stepsNode(steps) {
    if (!steps.length) return el('div', { class: 'muted', text: '暂无步骤' });
    var ol = el('ol', { class: 'steps' });
    steps.forEach(function (raw, idx) {
      var s = obj(raw);
      var state = txt(s.state, 'pending');
      var li = el('li', { class: 'step is-' + state });
      li.appendChild(el('span', { class: 'step-dot', 'aria-hidden': 'true' }));
      var body = el('div', { class: 'step-body' });
      var line = el('div', { class: 'step-line' });
      line.appendChild(el('span', { class: 'step-name', text: (num(s.seq, idx + 1)) + '. ' + txt(s.name, '未命名步骤') }));
      line.appendChild(el('span', { class: 'step-state', text: stepName(state) }));
      body.appendChild(line);
      var meta = [];
      if (s.started_at) meta.push('开始 ' + fmtShort(s.started_at));
      if (s.finished_at) meta.push('结束 ' + fmtShort(s.finished_at));
      if (s.error_code) meta.push('错误 ' + s.error_code);
      if (meta.length) body.appendChild(el('div', { class: 'step-meta', text: meta.join(' · ') }));
      li.appendChild(body);
      ol.appendChild(li);
    });
    return ol;
  }

  function artifactsNode(artifacts) {
    if (!artifacts.length) return el('div', { class: 'muted', text: '暂无产物' });
    var ul = el('ul', { class: 'artifacts' });
    artifacts.forEach(function (raw) {
      var a = obj(raw);
      var li = el('li', { class: 'artifact' });
      li.appendChild(el('div', { class: 'art-name', text: txt(a.name || a.artifact_id, '未命名产物') }));
      var meta = [];
      if (a.type) meta.push(String(a.type));
      if (a.bytes !== undefined) meta.push(fmtBytes(a.bytes));
      if (a.sha256) meta.push('sha ' + String(a.sha256).slice(0, 12));
      if (a.expires_at) meta.push('过期 ' + fmtShort(a.expires_at));
      li.appendChild(el('div', { class: 'art-meta', text: meta.join(' · ') || '无元数据' }));
      var link = safeUrl(a.preview_url);
      if (link) {
        li.appendChild(el('a', {
          class: 'mini-link', href: link, target: '_blank', rel: 'noopener noreferrer', text: '打开预览'
        }));
      }
      ul.appendChild(li);
    });
    return ul;
  }

  function quotaNode(quota) {
    var wrap = el('div');
    var used = num(quota.used, 0);
    var limit = num(quota.limit, 0);
    var ratio = limit > 0 ? Math.min(1, used / limit) : 0;
    var line = el('div', { class: 'quota-line' });
    line.appendChild(el('span', { class: 'quota-num', text: used + ' / ' + (limit || '—') }));
    line.appendChild(el('span', {
      class: 'muted',
      text: limit > 0 ? (used >= limit ? '今日已用满' : '剩余 ' + (limit - used) + ' 条') : '未配置限额'
    }));
    wrap.appendChild(line);
    var bar = el('div', { class: 'quota-bar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': String(limit || 0), 'aria-valuenow': String(used) });
    bar.appendChild(el('div', {
      class: 'quota-fill' + (limit > 0 && used >= limit ? ' is-full' : ''),
      style: 'width:' + Math.round(ratio * 100) + '%'
    }));
    wrap.appendChild(bar);
    if (quota.platform_day_key) {
      wrap.appendChild(el('div', { class: 'muted', text: '配额日 ' + quota.platform_day_key }));
    }
    if (quota.cost_units !== undefined) {
      wrap.appendChild(el('div', { class: 'muted', text: '消耗 ' + quota.cost_units + ' 单位' }));
    }
    return wrap;
  }

  function errorNode(error) {
    if (!error) return el('div', { class: 'ok-line', text: '无错误' });
    var box = el('div', { class: 'error-box' });
    box.appendChild(el('div', { class: 'error-code', text: txt(error.code, 'unknown_error') }));
    if (error.message) box.appendChild(el('div', { class: 'error-msg', text: String(error.message) }));
    box.appendChild(el('div', {
      class: 'muted',
      text: error.retryable ? '可重试' : '不可重试'
    }));
    if (error.hint) box.appendChild(el('div', { class: 'error-hint', text: String(error.hint) }));
    return box;
  }

  function approvalField(t, readonly) {
    var sec = fieldSection(6, '审批', 'approval');
    var a = t.approval;
    var status = a ? txt(a.status, 'pending') : 'none';
    var hash = String(t.content_sha256 || (a && a.content_sha256) || '');
    var expiresDate = a && a.expires_at ? toDate(a.expires_at) : null;
    var expired = !!(expiresDate && expiresDate.getTime() <= Date.now());
    var displayStatus = status === 'pending' && expired ? 'expired' : status;

    var statusRow = el('div', { class: 'approval-status' });
    statusRow.appendChild(pill(approvalName(displayStatus), APPROVAL_TONES[displayStatus] || 'gray'));
    if (a && a.required) statusRow.appendChild(chip('必需'));
    sec.appendChild(statusRow);

    sec.appendChild(rows([
      ['审批人', a && (a.approved_by || a.decided_by || a.actor) ? String(a.approved_by || a.decided_by || a.actor) : '—'],
      ['批准时间', a && (a.approved_at || a.decided_at || a.created_at) ? fmtTime(a.approved_at || a.decided_at || a.created_at) : '—'],
      ['有效期', a && a.expires_at ? expiresText(a.expires_at) : '—'],
      ['内容 hash', hash ? mono(hash.slice(0, 12) + '…') : '—'],
      ['回滚', t.rollback ? txt(t.rollback.method, '—') + ' · ' + txt(t.rollback.window, '—') : '按平台能力回滚']
    ]));

    if (t.state === 'waiting_approval' || (a && a.status === 'pending')) {
      sec.appendChild(approvalChecklist(t, a, hash));
      sec.appendChild(verifyBlock(t, hash, readonly, expired));
    } else if (status === 'approved') {
      sec.appendChild(el('div', { class: 'approval-note', text: '一次性 token 已签发，执行前绑定 args_hash；不可复用。' }));
    } else if (status === 'rejected') {
      sec.appendChild(el('div', { class: 'approval-note', text: '已拒绝：任务转 failed，未调用适配器。' }));
    } else if (status === 'none') {
      sec.appendChild(el('div', { class: 'approval-note', text: '只读或低风险写操作，无需审批。' }));
    }
    return sec;
  }

  function approvalChecklist(t, a, hash) {
    var det = el('details', { class: 'approval-check' });
    det.appendChild(el('summary', { text: '审批要素核对（8 项）' }));
    var ul = el('ul');
    var items = [
      '平台 + 账号：' + platformName(t.platform) + ' · ' + txt(t.account_name, t.account_id) + ' · ' + t.account_id,
      '内容预览：' + txt(t.preview && t.preview.title, '见内容组'),
      'hash 前 12 位：' + (hash ? hash.slice(0, 12) : '缺失'),
      '目标对象：' + targetText(t.target_ref),
      '风险：' + riskName(t.risk) + (t.risk === 'high' ? '（写操作，需人工审批）' : ''),
      '配额影响：今日第 ' + num(t.quota && t.quota.used, 0) + '/' + (num(t.quota && t.quota.limit, 0) || '—') + ' 条',
      '回滚：' + (t.rollback ? txt(t.rollback.method, '—') + '，' + txt(t.rollback.window, '—') : '按平台能力'),
      '有效期：10 分钟，一次性 token'
    ];
    items.forEach(function (line) { ul.appendChild(el('li', { text: line })); });
    det.appendChild(ul);
    return det;
  }

  function verifyBlock(t, hash, readonly, expired) {
    var wrap = el('div', { class: 'verify' });
    var inputId = 'verify-' + String(t.task_id).replace(/[^A-Za-z0-9_-]/g, '_');
    var hintId = inputId + '-hint';

    wrap.appendChild(el('label', {
      class: 'verify-label',
      for: inputId,
      text: '输入 content_sha256 前 6 位以启用批准'
    }));

    var row = el('div', { class: 'verify-row' });
    var input = el('input', {
      type: 'text',
      id: inputId,
      class: 'verify-input',
      maxlength: '6',
      placeholder: '6 位十六进制',
      autocomplete: 'off',
      spellcheck: 'false',
      inputmode: 'text',
      'data-verify-input': '',
      'aria-describedby': hintId
    });
    if (readonly || !hash || expired) input.disabled = true;
    var btn = el('button', {
      type: 'button',
      class: 'btn btn-approve',
      'data-approve': '',
      disabled: true,
      text: '批准'
    });
    row.appendChild(input);
    row.appendChild(btn);
    wrap.appendChild(row);

    var hint = el('div', { class: 'verify-hint', id: hintId, 'data-verify-hint': '' });
    if (expired) {
      hint.textContent = '审批已过期（10 分钟有效），批准保持禁用；需重新发起审批。';
    } else if (readonly) {
      hint.textContent = '离线只读：审批输入与写按钮已禁用。';
    } else if (!hash) {
      hint.textContent = '缺少 content_sha256，无法启用批准。';
    } else if (S.source === 'demo') {
      hint.textContent = '演示数据：hash 可校验，但不会提交审批。';
    } else {
      hint.textContent = '批准默认禁用；hash 匹配后启用，提交需顶栏 approver token。';
    }
    wrap.appendChild(hint);

    var actions = el('div', { class: 'verify-actions' });
    actions.appendChild(el('button', {
      type: 'button', class: 'btn', disabled: true,
      title: '本轮未接入，保持禁用', text: '拒绝'
    }));
    actions.appendChild(el('button', {
      type: 'button', class: 'btn', disabled: true,
      title: '本轮未接入，保持禁用', text: '要求修改'
    }));
    wrap.appendChild(actions);

    wrap.appendChild(el('div', {
      class: 'verify-ro',
      text: readonly ? '离线只读：审批输入与写按钮已禁用。' : '批准提交需顶栏 approver token；其余操作只读。'
    }));

    return wrap;
  }

  function identityField(t) {
    var sec = fieldSection(1, '身份', 'identity');
    var idRow = el('span');
    idRow.appendChild(mono(t.task_id));
    idRow.appendChild(copyBtn(t.task_id, '任务 ID'));
    idRow.appendChild(el('button', {
      type: 'button',
      class: 'mini',
      'data-copy': location.origin + '/channel/dispatch#/dispatch/' + encodeURIComponent(t.task_id),
      title: '复制任务深链',
      'aria-label': '复制任务深链'
    }, '链接'));
    sec.appendChild(rows([
      ['任务 ID', idRow],
      ['父任务', t.parent_task_id ? mono(t.parent_task_id) : '—（根任务）'],
      ['意图', intentName(t.intent) + '（' + t.intent + '）'],
      ['创建人', (t.created_by && (t.created_by.name || t.created_by.id))
        ? String(t.created_by.name || t.created_by.id) + '（' + String(t.created_by.type || 'human') + '）'
        : '—']
    ]));
    return sec;
  }

  function targetField(t) {
    var sec = fieldSection(2, '目标', 'target');
    var account = el('div');
    if (t.account_name) account.appendChild(el('div', { text: t.account_name }));
    account.appendChild(mono(t.account_id));
    sec.appendChild(rows([
      ['平台', platformName(t.platform) + '（' + t.platform + '）'],
      ['账号', account],
      ['通道', modeName(t.channel_mode) + '（' + t.channel_mode + '）'],
      ['目标对象', targetText(t.target_ref)]
    ]));
    return sec;
  }

  function contentField(t) {
    var sec = fieldSection(3, '内容', 'content');
    var sha = String(t.content_sha256 || '');
    var shaNode = el('div');
    if (sha) {
      shaNode.appendChild(mono(sha));
      shaNode.appendChild(el('div', {
        class: 'dim',
        text: '前 12 位 ' + sha.slice(0, 12) + ' · 前 6 位 ' + sha.slice(0, 6)
      }));
    } else {
      shaNode.appendChild(el('span', { class: 'dim', text: '—（未绑定内容）' }));
    }
    sec.appendChild(rows([
      ['内容产物', t.content_artifact_id ? mono(t.content_artifact_id) : '—'],
      ['SHA-256', shaNode]
    ]));
    sec.appendChild(el('div', { class: 'field-subhead', text: '预览' }));
    sec.appendChild(previewNode(t.preview));
    return sec;
  }

  function stateField(t) {
    var sec = fieldSection(4, '状态', 'state');
    sec.appendChild(rows([
      ['状态', pill(stateName(t.state), STATE_TONES[t.state] || 'gray')],
      ['等待原因', t.wait_reason ? waitName(t.wait_reason) : '—'],
      ['风险', pill(riskName(t.risk), RISK_TONES[t.risk] || 'gray')],
      ['优先级', chip(t.priority)]
    ]));
    return sec;
  }

  function executionField(t) {
    var sec = fieldSection(5, '执行', 'execution');
    sec.appendChild(stepsNode(t.steps));
    var retry = el('div');
    retry.appendChild(el('span', { text: t.attempts + ' / ' + t.max_attempts }));
    if (t.next_retry_at) retry.appendChild(el('span', { class: 'dim', text: ' · 下次 ' + fmtTime(t.next_retry_at) }));
    sec.appendChild(rows([
      ['尝试', retry],
      ['幂等键', t.idempotency_key ? mono(t.idempotency_key) : '—'],
      ['去重键', t.dedupe_key ? mono(t.dedupe_key) : '—']
    ]));
    return sec;
  }

  function artifactsField(t) {
    var sec = fieldSection(7, '产物', 'artifacts');
    sec.appendChild(artifactsNode(t.artifacts));
    return sec;
  }

  function evidenceField(t) {
    var sec = fieldSection(8, '证据', 'evidence');
    var e = t.evidence || {};
    var readback = safeUrl(e.readback_url);
    var readbackNode = readback
      ? el('a', { href: readback, target: '_blank', rel: 'noopener noreferrer', text: readback })
      : (e.readback_url ? el('span', { class: 'path', text: String(e.readback_url) }) : '—');
    var shot = e.screenshot_path ? el('span', { class: 'path', text: String(e.screenshot_path) }) : '—';
    sec.appendChild(rows([
      ['trace id', e.adapter_trace_id ? mono(e.adapter_trace_id) : '—'],
      ['请求摘要', e.request_digest ? mono(String(e.request_digest)) : '—'],
      ['响应摘要', e.response_digest ? mono(String(e.response_digest)) : '—'],
      ['截图', shot],
      ['回读', readbackNode]
    ]));
    if (e.device_id) sec.appendChild(el('div', { class: 'muted', text: '设备 ' + e.device_id }));
    return sec;
  }

  function quotaField(t) {
    var sec = fieldSection(9, '配额', 'quota');
    sec.appendChild(quotaNode(t.quota || {}));
    return sec;
  }

  function errorField(t) {
    var sec = fieldSection(10, '错误', 'error');
    sec.appendChild(errorNode(t.error));
    return sec;
  }

  function timeField(t) {
    var sec = fieldSection(11, '时间', 'time');
    var duration = '—';
    var start = toDate(t.started_at);
    var end = toDate(t.finished_at);
    if (start && end) duration = fmtDuration(end.getTime() - start.getTime());
    sec.appendChild(rows([
      ['创建', fmtTime(t.created_at) + (t.created_at ? ' · ' + fmtRelative(t.created_at) : '')],
      ['开始', fmtTime(t.started_at)],
      ['结束', fmtTime(t.finished_at)],
      ['耗时', duration]
    ]));
    return sec;
  }

  function relationsField(t) {
    var sec = fieldSection(12, '关联', 'relations');
    sec.appendChild(rows([
      ['bot', t.bot_id ? mono(t.bot_id) : '—'],
      ['thread', t.thread_id ? mono(t.thread_id) : '—'],
      ['room', t.room_id ? mono(t.room_id) : '—（单聊）']
    ]));
    return sec;
  }

  /* ---------------------------------------------------------------- cards */
  function renderTaskCard(t) {
    var hash = String(t.content_sha256 || (t.approval && t.approval.content_sha256) || '');
    var readonly = S.readOnly || S.source === 'offline';
    var card = el('article', {
      class: 'task' + (readonly ? ' is-readonly' : '') + (S.targetId === t.task_id ? ' is-target' : ''),
      id: 'task-' + String(t.task_id).replace(/[^A-Za-z0-9_-]/g, '_'),
      'data-task-id': t.task_id,
      'data-state': t.state,
      'data-hash': hash,
      'data-group-count': '12'
    });

    var head = el('header', { class: 'task-head' });
    var titleWrap = el('div', { class: 'task-title' });
    var kicker = el('div', { class: 'task-kicker' });
    kicker.appendChild(chip(platformName(t.platform), 'chip-platform'));
    kicker.appendChild(chip(modeName(t.channel_mode)));
    kicker.appendChild(chip(intentName(t.intent)));
    kicker.appendChild(chip(t.priority));
    if (S.source === 'demo') kicker.appendChild(chip('演示数据', 'chip-demo'));
    titleWrap.appendChild(kicker);

    var h2 = el('h2', { 'data-field': 'title', text: t.title });
    titleWrap.appendChild(h2);

    var sub = el('div', { class: 'task-sub' });
    sub.appendChild(mono(t.task_id));
    sub.appendChild(el('span', { text: '·' }));
    sub.appendChild(el('span', { text: t.account_name ? t.account_name + ' / ' + t.account_id : t.account_id }));
    sub.appendChild(el('span', { text: '·' }));
    sub.appendChild(el('span', { text: '创建于 ' + fmtShort(t.created_at) }));
    titleWrap.appendChild(sub);

    var pills = el('div', { class: 'task-pills' });
    pills.appendChild(pill(stateName(t.state), STATE_TONES[t.state] || 'gray'));
    if (t.wait_reason) pills.appendChild(pill(waitName(t.wait_reason), 'amber'));
    pills.appendChild(pill(riskName(t.risk), RISK_TONES[t.risk] || 'gray'));
    head.appendChild(titleWrap);
    head.appendChild(pills);
    card.appendChild(head);

    var fields = el('div', { class: 'fields' });
    fields.appendChild(identityField(t));
    fields.appendChild(targetField(t));
    fields.appendChild(contentField(t));
    fields.appendChild(stateField(t));
    fields.appendChild(executionField(t));
    fields.appendChild(approvalField(t, readonly));
    fields.appendChild(artifactsField(t));
    fields.appendChild(evidenceField(t));
    fields.appendChild(quotaField(t));
    fields.appendChild(errorField(t));
    fields.appendChild(timeField(t));
    fields.appendChild(relationsField(t));
    card.appendChild(fields);

    return card;
  }

  function visibleTasks() {
    var q = S.q.trim().toLowerCase();
    return S.tasks.filter(function (t) {
      if (!matchesFilter(t, S.filter)) return false;
      if (!q) return true;
      var hay = [
        t.task_id, t.title, t.account_id, t.account_name, t.platform,
        INTENT_NAMES[t.intent] || '', t.intent, t.idempotency_key
      ].join(' ').toLowerCase();
      return hay.indexOf(q) >= 0;
    });
  }

  function renderList() {
    els.taskList.textContent = '';
    els.taskList.setAttribute('aria-busy', S.view === 'loading' ? 'true' : 'false');

    if (S.view === 'loading') {
      els.taskList.appendChild(el('div', {
        class: 'loading-note',
        text: '正在同步任务…' + (S.tasks.length ? '保留上次快照。' : '')
      }));
      els.taskList.appendChild(skeletonCard());
      els.taskList.appendChild(skeletonCard());
      return;
    }

    if (S.view === 'offline' && !S.tasks.length) {
      els.taskList.appendChild(offlinePanel());
      return;
    }

    if (S.view === 'empty') {
      els.taskList.appendChild(emptyPanel());
      return;
    }

    var list = visibleTasks();
    if (!list.length) {
      els.taskList.appendChild(filteredEmpty());
      return;
    }

    list.forEach(function (t) {
      els.taskList.appendChild(renderTaskCard(t));
    });
  }

  function renderAll() {
    setChrome();
    renderKpis();
    renderFilters();
    renderBanners();
    renderList();
  }

  /* --------------------------------------------------------------- events */
  function bindEvents() {
    if (els.approver) {
      els.approver.value = readApproverToken();
      els.approver.addEventListener('input', function () {
        saveApproverToken(els.approver.value);
      });
    }

    els.refresh.addEventListener('click', function () {
      loadTasks({ toast: true });
    });

    els.filters.addEventListener('click', function (event) {
      var btn = event.target.closest('[data-filter]');
      if (!btn) return;
      S.filter = btn.dataset.filter;
      renderKpis();
      renderFilters();
      renderList();
    });

    els.kpis.addEventListener('click', function (event) {
      var btn = event.target.closest('[data-kpi]');
      if (!btn) return;
      S.filter = btn.dataset.kpi;
      renderKpis();
      renderFilters();
      renderList();
    });

    els.q.addEventListener('input', function () {
      clearTimeout(searchTimer);
      searchTimer = window.setTimeout(function () {
        S.q = els.q.value;
        renderList();
      }, 120);
    });

    els.taskList.addEventListener('input', function (event) {
      var input = event.target.closest('[data-verify-input]');
      if (input) updateVerify(input);
    });

    els.taskList.addEventListener('click', function (event) {
      var copyEl = event.target.closest('[data-copy]');
      if (copyEl) {
        copyText(copyEl.dataset.copy).then(function (ok) {
          showToast(ok ? '已复制到剪贴板' : '复制失败，请手动选择文本', ok ? 'info' : 'warn');
        });
        return;
      }

      var approve = event.target.closest('[data-approve]');
      if (approve) {
        if (approve.disabled || approve.dataset.busy === '1') return;
        var card = approve.closest('[data-task-id]');
        if (!card) return;
        var input = card.querySelector('[data-verify-input]');
        var hint = card.querySelector('[data-verify-hint]');
        var hash = String(card.dataset.hash || '');
        var confirmWord = input ? input.value.trim().toLowerCase() : '';

        if (S.readOnly || S.source === 'offline') {
          showToast('只读状态不可提交审批', 'warn');
          return;
        }
        if (S.source === 'demo') {
          if (hint) {
            hint.textContent = '演示数据：不会发起写请求。';
            hint.classList.remove('is-ok');
            hint.classList.add('is-bad');
          }
          showToast('演示数据不可提交审批', 'warn');
          return;
        }

        var token = approverToken();
        if (!token) {
          if (hint) {
            hint.textContent = '未配置审批 token：请在顶栏输入 approver token（仅本机会话）。';
            hint.classList.remove('is-ok');
            hint.classList.add('is-bad');
          }
          showToast('未配置审批 token', 'warn');
          if (els.approver) els.approver.focus();
          return;
        }

        if (!hash || confirmWord.length !== 6) {
          showToast('请先输入完整的 6 位 hash', 'warn');
          return;
        }

        setApproveBusy(approve, true);
        postApproval(card.dataset.taskId, hash, confirmWord, token).then(function () {
          if (input) input.value = '';
          if (hint) {
            hint.textContent = '已提交，正在按服务端状态刷新。';
            hint.classList.remove('is-bad');
            hint.classList.add('is-ok');
          }
          showToast('已批准，正在刷新');
          return refreshAfterApproval();
        }).then(function () {
          if (S.source !== 'live') {
            showToast('已批准，但任务列表刷新失败，请手动刷新', 'warn');
          }
        }).catch(function (err) {
          var info = approveErrorInfo(err);
          setApproveBusy(approve, false);
          if (input) {
            var current = input.value.trim().toLowerCase();
            var stillValid = /^[0-9a-f]{6}$/.test(current) && hash.slice(0, 6) === current;
            approve.disabled = !stillValid;
          }
          if (hint) {
            hint.textContent = '错误码 ' + info.code + (info.message ? ' · ' + info.message : '');
            hint.classList.remove('is-ok');
            hint.classList.add('is-bad');
          }
          showToast('批准失败：' + info.code, 'bad');
        });
        return;
      }

      var retry = event.target.closest('[data-retry]');
      if (retry) { loadTasks({ toast: true }); return; }

      var demo = event.target.closest('[data-demo]');
      if (demo) {
        S.source = 'demo';
        S.demoReason = 'manual';
        S.tasks = buildSamples();
        S.view = 'ready';
        S.filter = 'all';
        S.q = '';
        els.q.value = '';
        renderAll();
        showToast('已载入内置演示数据', 'warn');
        return;
      }

      var reset = event.target.closest('[data-reset-filter]');
      if (reset) {
        S.filter = 'all';
        S.q = '';
        els.q.value = '';
        renderAll();
      }
    });

    window.addEventListener('offline', function () {
      enterOffline({ code: 'offline', title: '网络离线', detail: '浏览器已离线。' });
      showToast('网络已断开，已切换到只读快照', 'warn');
    });

    window.addEventListener('online', function () {
      showToast('网络已恢复，正在重新同步');
      loadTasks({ toast: true });
    });

    document.addEventListener('keydown', function (event) {
      if (event.key !== 'r' && event.key !== 'R') return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      var tag = (event.target && event.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      event.preventDefault();
      loadTasks({ toast: true });
    });
  }

  function updateVerify(input) {
    var card = input.closest('[data-task-id]');
    if (!card) return;
    var expected = String(card.dataset.hash || '').toLowerCase();
    var value = input.value.trim().toLowerCase();
    var btn = card.querySelector('[data-approve]');
    var hint = card.querySelector('[data-verify-hint]');
    if (!btn || !hint) return;

    var valid = /^[0-9a-f]{6}$/.test(value) && expected.slice(0, 6) === value;
    btn.disabled = !valid;
    hint.classList.toggle('is-ok', valid);
    hint.classList.toggle('is-bad', !valid && value.length >= 6);

    if (!value) {
      hint.textContent = S.source === 'demo'
        ? '演示数据：hash 可校验，但不会提交审批。'
        : '批准默认禁用；hash 匹配后启用，提交需顶栏 approver token。';
    } else if (valid) {
      hint.textContent = S.source === 'demo'
        ? '校验通过：演示数据不会提交审批。'
        : '校验通过：前 6 位匹配；点击批准将提交（需 approver token）。';
    } else {
      hint.textContent = value.length < 6
        ? '需输入 6 位十六进制（当前 ' + value.length + '/6）。'
        : '不匹配，批准按钮保持禁用。';
    }
  }

  /* --------------------------------------------------------- sample data */
  function swatch(from, to) {
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="92" height="76">' +
      '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">' +
      '<stop stop-color="' + from + '"/><stop offset="1" stop-color="' + to + '"/>' +
      '</linearGradient></defs><rect width="92" height="76" rx="10" fill="url(#g)"/>' +
      '<path d="M16 54h60M16 44h38" stroke="rgba(255,255,255,.55)" stroke-width="4" stroke-linecap="round"/>' +
      '</svg>';
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
  }

  function buildSamples() {
    var now = Date.now();
    var M = 60000;
    var h1 = '9c2e41d7a0b3f58c2d6e9a41b7c3d05e8f2a6b9c1d4e7f0a3b6c9d2e5f8a1b4c';
    var h2 = '4b7d02e9c1a8f36d5e2b9c04a7d1e8f3b6c9a2d5e8f1b4c7d0a3e6f9b2c5d8af';
    var h3 = 'd1f8a3c6e9b247d05a8c1f4e7b0d3a6c9e2f5b8d1a4c7e0f3b6d9a2c5e8f1b4c';
    var h4 = '7a2c5e8f1b4d0a3c6e9f2b5d8a1c4e7f0b3d6a9c2e5f8b1d4a7c0e3f6b9d2a5b';
    var h5 = 'c3e6a9d2f5b8c1e4a7d0f3b6c9e2a5d8f1b4c7e0a3d6f9b2c5e8a1d4f7b0c3e6';
    var thumbs = [
      swatch('#1d4ed8', '#12b7f5'),
      swatch('#0f766e', '#22c55e'),
      swatch('#7c3aed', '#ec4899')
    ];

    return [
      {
        task_id: 'tsk_7f3a9c2e1b04',
        parent_task_id: null,
        title: '抖音图文：三种降本方案',
        created_by: { type: 'mengbot', id: 'bot_meng_01', name: '小梦' },
        intent: 'publish',
        platform: 'douyin',
        account_id: 'acct_dy_001',
        account_name: '小梦 · 抖音企业号',
        channel_mode: 'official',
        target_ref: {},
        content_artifact_id: 'art_01J8Z3K4M5N6P7Q8R9S0T1',
        content_sha256: h1,
        preview: {
          title: '三种降本方案，第三种最容易被忽略',
          body: '同样的人力预算，为什么有的团队能把交付周期压到一半？我们把 37 个项目的账拆开看，发现真正拉开差距的不是工具，而是第三步的复用机制。',
          images: thumbs,
          topics: ['降本增效', '企业服务', '抖音图文']
        },
        state: 'waiting_approval',
        wait_reason: 'content_approval',
        risk: 'high',
        priority: 'P1',
        steps: [
          { seq: 1, name: 'preflight_account', state: 'succeeded', started_at: now - 5 * M, finished_at: now - 5 * M + 1200 },
          { seq: 2, name: 'preflight_content', state: 'succeeded', started_at: now - 5 * M + 2000, finished_at: now - 5 * M + 3400 },
          { seq: 3, name: 'publish_image', state: 'waiting_approval', started_at: null, finished_at: null },
          { seq: 4, name: 'readback_work', state: 'pending', started_at: null, finished_at: null },
          { seq: 5, name: 'emit_artifact', state: 'pending', started_at: null, finished_at: null }
        ],
        attempts: 0,
        max_attempts: 3,
        next_retry_at: null,
        idempotency_key: 'pub-dy-20261123-001',
        dedupe_key: 'dy:9c2e41d7:acct_dy_001',
        approval: {
          approval_id: 'apr_01J8Z4A2B6',
          status: 'pending',
          approved_by: null,
          approved_at: null,
          expires_at: now + 10 * M,
          content_sha256: h1,
          required: true
        },
        artifacts: [
          {
            artifact_id: 'art_01J8Z3K4M5N6P7Q8R9S0T1',
            type: 'image_set',
            name: '三种降本方案-3图.zip',
            sha256: h1,
            bytes: 1843200,
            preview_url: '',
            expires_at: null
          }
        ],
        evidence: {
          adapter_trace_id: 'trc_dy_7f3a9c2e',
          request_digest: 'sha256:1a2b3c4d5e6f',
          response_digest: '—',
          screenshot_path: '',
          readback_url: ''
        },
        quota: { platform_day_key: 'douyin:2026-11-23', used: 2, limit: 3, cost_units: 3 },
        error: null,
        created_at: now - 6 * M,
        started_at: now - 5 * M,
        finished_at: null,
        bot_id: 'bot_meng_01',
        thread_id: 'thr_9c2e41d7',
        room_id: null,
        rollback: { method: '删除作品', window: '发布后 10 分钟内可删', available: true }
      },
      {
        task_id: 'tsk_a18c04d9e772',
        parent_task_id: null,
        title: '小红书评论回复：note_66a1 尺码咨询',
        created_by: { type: 'mengbot', id: 'bot_meng_01', name: '小梦' },
        intent: 'reply',
        platform: 'xhs',
        account_id: 'acct_xhs_003',
        account_name: '小梦 · 小红书品牌号',
        channel_mode: 'rpa',
        target_ref: { note_id: 'note_66a1', comment_id: 'cmt_7712' },
        content_artifact_id: 'art_01J8Z5B7C8D9E0F1G2H3J4',
        content_sha256: h2,
        preview: {
          title: '回复 @momo：165/52 选 M 码',
          body: '姐妹身高体重和我差不多，我穿 M 码肩线正好；如果想要更宽松的效果可以拍 L 码，评论区置顶有尺码表。',
          images: [],
          topics: ['尺码咨询']
        },
        state: 'running',
        wait_reason: null,
        risk: 'write',
        priority: 'P2',
        steps: [
          { seq: 1, name: 'preflight_account', state: 'succeeded', started_at: now - 2 * M, finished_at: now - 2 * M + 900 },
          { seq: 2, name: 'publish_comment', state: 'running', started_at: now - 90 * 1000, finished_at: null },
          { seq: 3, name: 'readback_comment', state: 'pending', started_at: null, finished_at: null }
        ],
        attempts: 1,
        max_attempts: 3,
        next_retry_at: null,
        idempotency_key: 'reply-xhs-20261123-004',
        dedupe_key: 'xhs:4b7d02e9:cmt_7712',
        approval: {
          approval_id: 'apr_01J8Z5C0D1',
          status: 'approved',
          approved_by: '老板',
          approved_at: now - 4 * M,
          expires_at: now + 6 * M,
          content_sha256: h2,
          required: true
        },
        artifacts: [],
        evidence: {
          adapter_trace_id: 'trc_xhs_a18c04d9',
          request_digest: 'sha256:9f8e7d6c5b4a',
          response_digest: '—',
          screenshot_path: '',
          readback_url: ''
        },
        quota: { platform_day_key: 'xhs:2026-11-23', used: 1, limit: 2, cost_units: 1 },
        error: null,
        created_at: now - 3 * M,
        started_at: now - 2 * M,
        finished_at: null,
        bot_id: 'bot_meng_01',
        thread_id: 'thr_a18c04d9',
        room_id: null,
        rollback: { method: '删除评论', window: '发布后 5 分钟内可删', available: true }
      },
      {
        task_id: 'tsk_2b6d55c1a903',
        parent_task_id: 'tsk_7f3a9c2e1b04',
        title: '抖音图文：门店改造前后对比',
        created_by: { type: 'human', id: 'boss_01', name: '老板' },
        intent: 'publish',
        platform: 'douyin',
        account_id: 'acct_dy_001',
        account_name: '小梦 · 抖音企业号',
        channel_mode: 'official',
        target_ref: {},
        content_artifact_id: 'art_01J8Y0A1B2C3D4E5F6G7H8',
        content_sha256: h3,
        preview: {
          title: '12 平米小店，改造后翻台率翻倍',
          body: '改造前动线绕、备餐区挤；改造后把出餐口前移 1.2 米，高峰期少走 40 步。完整清单放在评论区。',
          images: [thumbs[1]],
          topics: ['门店改造', '餐饮经营']
        },
        state: 'succeeded',
        wait_reason: null,
        risk: 'high',
        priority: 'P2',
        steps: [
          { seq: 1, name: 'preflight_account', state: 'succeeded', started_at: now - 30 * M, finished_at: now - 30 * M + 800 },
          { seq: 2, name: 'preflight_content', state: 'succeeded', started_at: now - 30 * M + 1000, finished_at: now - 30 * M + 2200 },
          { seq: 3, name: 'publish_image', state: 'succeeded', started_at: now - 30 * M + 3000, finished_at: now - 29 * M },
          { seq: 4, name: 'readback_work', state: 'succeeded', started_at: now - 29 * M + 2000, finished_at: now - 29 * M + 4200 },
          { seq: 5, name: 'emit_artifact', state: 'succeeded', started_at: now - 29 * M + 5000, finished_at: now - 29 * M + 6000 }
        ],
        attempts: 1,
        max_attempts: 3,
        next_retry_at: null,
        idempotency_key: 'pub-dy-20261123-002',
        dedupe_key: 'dy:d1f8a3c6:acct_dy_001',
        approval: {
          approval_id: 'apr_01J8Y0B9C2',
          status: 'approved',
          approved_by: '老板',
          approved_at: now - 32 * M,
          expires_at: now - 22 * M,
          content_sha256: h3,
          required: true
        },
        artifacts: [
          {
            artifact_id: 'art_01J8Y0C3D4',
            type: 'image',
            name: '门店改造对比图.jpg',
            sha256: h3,
            bytes: 642048,
            preview_url: '',
            expires_at: null
          }
        ],
        evidence: {
          adapter_trace_id: 'trc_dy_2b6d55c1',
          request_digest: 'sha256:3c4d5e6f7a8b',
          response_digest: 'sha256:8b9c0d1e2f3a',
          screenshot_path: '',
          readback_url: 'https://example.invalid/fake/work/2b6d55c1'
        },
        quota: { platform_day_key: 'douyin:2026-11-23', used: 3, limit: 3, cost_units: 3 },
        error: null,
        created_at: now - 31 * M,
        started_at: now - 30 * M,
        finished_at: now - 29 * M,
        bot_id: 'bot_meng_01',
        thread_id: 'thr_2b6d55c1',
        room_id: null,
        rollback: { method: '删除作品', window: '发布后 10 分钟内可删', available: true }
      },
      {
        task_id: 'tsk_9e01f7b62c48',
        parent_task_id: null,
        title: '微信私信：课程咨询批量回复',
        created_by: { type: 'routine', id: 'rt_lead_follow', name: '意向客户跟进' },
        intent: 'dm',
        platform: 'wechat',
        account_id: 'acct_wx_002',
        account_name: '小梦 · 微信客服号',
        channel_mode: 'official',
        target_ref: { conv_id: 'conv_wx_5521' },
        content_artifact_id: 'art_01J8Y1D4E5F6G7H8J9K0L1',
        content_sha256: h4,
        preview: {
          title: '课程咨询回复（第 3 版）',
          body: '您好，11 月班还剩 6 个名额，本周报名可以锁定早鸟价；我把课程大纲和试听链接发您，方便时看下。',
          images: [],
          topics: ['私信回复', '课程咨询']
        },
        state: 'failed',
        wait_reason: null,
        risk: 'write',
        priority: 'P2',
        steps: [
          { seq: 1, name: 'preflight_account', state: 'succeeded', started_at: now - 47 * M, finished_at: now - 47 * M + 700 },
          { seq: 2, name: 'send_dm', state: 'failed', started_at: now - 46 * M, finished_at: now - 45 * M, error_code: 'rate_limited' },
          { seq: 3, name: 'readback_message', state: 'skipped', started_at: null, finished_at: null }
        ],
        attempts: 3,
        max_attempts: 3,
        next_retry_at: now + 10 * M,
        idempotency_key: 'dm-wx-20261123-007',
        dedupe_key: 'wx:7a2c5e8f:conv_wx_5521',
        approval: {
          approval_id: 'apr_01J8Y1E6F7',
          status: 'approved',
          approved_by: '老板',
          approved_at: now - 50 * M,
          expires_at: now - 40 * M,
          content_sha256: h4,
          required: true
        },
        artifacts: [],
        evidence: {
          adapter_trace_id: 'trc_wx_9e01f7b6',
          request_digest: 'sha256:5e6f7a8b9c0d',
          response_digest: 'sha256:0d1e2f3a4b5c',
          screenshot_path: '',
          readback_url: ''
        },
        quota: { platform_day_key: 'wechat:2026-11-23', used: 1, limit: 3, cost_units: 2 },
        error: {
          code: 'rate_limited',
          message: '平台返回 429，按 2s / 4s 退避 2 次后仍失败。',
          retryable: true,
          hint: '建议 10 分钟后重试；若持续 429，改用官方客服接口通道。'
        },
        created_at: now - 48 * M,
        started_at: now - 47 * M,
        finished_at: now - 45 * M,
        bot_id: 'bot_meng_01',
        thread_id: 'thr_9e01f7b6',
        room_id: null,
        rollback: { method: '撤回消息', window: '发送后 2 分钟内可撤回', available: false }
      },
      {
        task_id: 'tsk_5d02b7e4c9a1',
        parent_task_id: null,
        title: '抖音评论回复：售后咨询 88301',
        created_by: { type: 'mengbot', id: 'bot_meng_01', name: '小梦' },
        intent: 'reply',
        platform: 'douyin',
        account_id: 'acct_dy_rpa_002',
        account_name: '矩阵号 02 · RPA',
        channel_mode: 'rpa',
        target_ref: { work_id: 'dy_work_7421', comment_id: 'cmt_88301' },
        content_artifact_id: 'art_01J8Y2G8H9J0K1L2M3N4P5',
        content_sha256: h5,
        preview: {
          title: '回复 @阿凯：保修期内免费换新',
          body: '您这台在保修期内，直接走免费换新；私信我订单尾号，今天安排寄出，运费我们承担。',
          images: [],
          topics: ['售后', '评论回复']
        },
        state: 'running',
        wait_reason: 'manual_captcha',
        risk: 'high',
        priority: 'P0',
        steps: [
          { seq: 1, name: 'preflight_account', state: 'succeeded', started_at: now - 8 * M, finished_at: now - 8 * M + 600 },
          { seq: 2, name: 'open_comment', state: 'succeeded', started_at: now - 8 * M + 1000, finished_at: now - 8 * M + 5200 },
          { seq: 3, name: 'publish_reply', state: 'running', started_at: now - 7 * M, finished_at: null }
        ],
        attempts: 1,
        max_attempts: 3,
        next_retry_at: null,
        idempotency_key: 'reply-dy-20261123-011',
        dedupe_key: 'dy:c3e6a9d2:cmt_88301',
        approval: {
          approval_id: 'apr_01J8Y2H0J1',
          status: 'approved',
          approved_by: '老板',
          approved_at: now - 10 * M,
          expires_at: now + 2 * M,
          content_sha256: h5,
          required: true
        },
        artifacts: [],
        evidence: {
          adapter_trace_id: 'trc_dy_5d02b7e4',
          request_digest: 'sha256:6f7a8b9c0d1e',
          response_digest: '—',
          screenshot_path: 'D:\\Chatbot\\staging\\data\\captcha\\dy_rpa_20261123_153812.png',
          readback_url: '',
          device_id: 'dev_rpa_002'
        },
        quota: { platform_day_key: 'douyin:2026-11-23', used: 4, limit: 6, cost_units: 1 },
        error: null,
        created_at: now - 9 * M,
        started_at: now - 8 * M,
        finished_at: null,
        bot_id: 'bot_meng_01',
        thread_id: 'thr_5d02b7e4',
        room_id: null,
        rollback: { method: '删除评论', window: '发布后 5 分钟内可删', available: true }
      }
    ];
  }

  /* ---------------------------------------------------------------- boot */
  function cacheEls() {
    els.sourceBadge = $('#sourceBadge');
    els.conn = $('#connState');
    els.connText = $('#connText');
    els.refresh = $('#btnRefresh');
    els.approver = $('#approverToken');
    els.kpis = $('#kpis');
    els.banners = $('#banners');
    els.filters = $('#filters');
    els.q = $('#q');
    els.taskList = $('#taskList');
    els.lastSync = $('#lastSync');
    els.toast = $('#toast');
  }

  function parseTargetId() {
    var m = /^#\/dispatch\/([^/?]+)/.exec(location.hash || '');
    if (!m) return null;
    try { return decodeURIComponent(m[1]); } catch (err) { return m[1]; }
  }

  function init() {
    cacheEls();
    if (!els.taskList) return;

    S.targetId = parseTargetId();
    if (!/^#\/dispatch/.test(location.hash || '')) {
      try { history.replaceState(null, '', '#/dispatch'); } catch (err) { /* file:// 下忽略 */ }
    }
    document.title = '调度台 · CCP Channel';

    bindEvents();

    var cache = readCache();
    if (cache && cache.tasks.length) {
      S.tasks = cache.tasks.map(normalizeTask);
      S.lastSync = cache.ts;
      S.source = 'stale';
      S.view = 'ready';
      setChrome();
      renderKpis();
      renderFilters();
      renderBanners();
      renderList();
    } else {
      renderAll();
    }

    loadTasks({ initial: true });

    if (S.targetId) {
      window.setTimeout(function () {
        var card = document.querySelector('[data-task-id="' + CSS.escape(S.targetId) + '"]');
        if (card) {
          card.scrollIntoView({ block: 'center', behavior: 'smooth' });
        }
      }, 900);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
