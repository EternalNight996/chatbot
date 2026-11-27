/* Chatbot Console v1.4.0 - live boot layer (inside the app IIFE). */
  var L = window.__LIVE__ || { ok: false };
  function liveMeta() { return L.meta || {}; }
  function liveRole() { return liveMeta().roleName || '值班人'; }
  function liveCountdown() {
    var t = Number(liveMeta().nextAt) || 0;
    if (!t) return '—';
    var ms = t - Date.now();
    if (ms <= 0) return '已到';
    var h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000);
    return ('0' + h).slice(-2) + ':' + ('0' + m).slice(-2);
  }
  var API_ERR_TEXT = {
    app_id_already_bound: 'AppID 已被绑定',
    app_id_and_secret_required: 'AppID 与 AppSecret 必填',
    official_registry_unavailable: '官方连接服务未就绪',
    official_bot_not_found: '官方机器人不存在',
    bot_id_required: '缺少 bot_id（存在多个官方机器人时必须指定）'
  };
  function apiErrText(j, status) {
    var d = j && (j.detail || j.error);
    if (d && typeof d === 'object') {
      var code = d.code || (j && j.code) || d.error || ('HTTP ' + status);
      var who = d.bot_name || d.bot_id;
      if (code === 'app_id_already_bound') return who ? ('AppID 已被 ' + who + ' 绑定') : 'AppID 已被绑定';
      var zh = API_ERR_TEXT[code];
      return (zh || code) + (who && !zh ? '（已绑定：' + who + '）' : '');
    }
    if (typeof d === 'string' && d) return API_ERR_TEXT[d] || d;
    if (j && j.code) return API_ERR_TEXT[j.code] || String(j.code);
    return 'HTTP ' + status;
  }
  function apiCall(path, method, body) {
    return fetch(path, {
      method: method || 'GET',
      headers: { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body)
    }).then(function (r) {
      return r.text().then(function (txt) {
        var j = {};
        try { j = txt ? JSON.parse(txt) : {}; } catch (e) { j = {}; }
        if (!r.ok) throw new Error(apiErrText(j, r.status));
        return j;
      });
    });
  }
  function replaceArray(target, src) {
    if (!src) return;
    target.length = 0;
    src.forEach(function (x) { target.push(x); });
  }
  function replaceMap(target, src) {
    if (!src) return;
    Object.keys(target).forEach(function (k) { delete target[k]; });
    Object.keys(src).forEach(function (k) { target[k] = src[k]; });
  }
  function applyLive() {
    L = window.__LIVE__ || { ok: false };
    if (!L.ok) {
      applyLive._clear();
      return false;
    }
    replaceArray(BOTS, L.bots);
    replaceMap(SESSIONS, L.sessions);
    replaceMap(MESSAGES, L.messages);
    replaceArray(ACTIVITY, L.activity);
    replaceArray(FACTS, L.facts);
    replaceArray(RUNS, L.runs);
    replaceArray(SHIFTS, L.shifts);
    replaceArray(SHIFT_LOG, L.shiftLog);
    replaceArray(PERSONAS, L.personas);
    replaceArray(RELEASES, L.releases);
    replaceArray(BACKUPS, L.backups);
    replaceArray(DEPLOYMENTS, L.deployments);
    replaceArray(LOGS, L.logs);
    replaceArray(WHITELIST, L.whitelist);
    replaceArray(MEMBERS, L.members);
    if (BOTS.length && !botById(state.lastBot)) {
      state.lastBot = BOTS[0].id;
      safeSet('chatbot.v14.lastBot', state.lastBot);
    }
    return true;
  }
  applyLive._clear = function () {
    [BOTS, ACTIVITY, FACTS, RUNS, SHIFTS, SHIFT_LOG, PERSONAS, RELEASES, BACKUPS, DEPLOYMENTS, LOGS, WHITELIST, MEMBERS].forEach(function (a) { a.length = 0; });
    [SESSIONS, MESSAGES].forEach(function (o) { Object.keys(o).forEach(function (k) { delete o[k]; }); });
  };
  function liveRefresh(opts) {
    if (opts === true) opts = { toast: false };
    if (!opts) opts = { toast: true, heavy: true };
    if (window.__liveBusy) return;
    window.__liveBusy = true;
    var job = window.__liveBuildAsync
      ? window.__liveBuildAsync({ heavy: !!opts.heavy })
      : Promise.reject(new Error('live_build_missing'));
    job.then(function (next) {
      if (next && next.ok) {
        var prev = window.__LIVE__ || {};
        var same = next.fp && prev.fp && next.fp === prev.fp;
        window.__LIVE__ = next;
        if (same) { if (opts.toast) showToast('已是最新'); return; }
        if (window.__pointerDown) { window.__pendingLive = next; return; }
        applyLive();
        renderApp();
        if (opts.toast) showToast('已同步控制面数据');
      } else if (opts.toast) {
        showToast('控制面没有响应，保留上一份快照', true);
      }
    }).catch(function () {
      if (opts.toast) showToast('控制面没有响应，保留上一份快照', true);
    }).then(function () { window.__liveBusy = false; });
  }
  window.__v14ApplyLive = function () { applyLive(); renderApp(); };
  window.__liveRefresh = liveRefresh;
  function flushPendingLive() {
    if (!window.__pendingLive || window.__pointerDown) return;
    window.__LIVE__ = window.__pendingLive;
    window.__pendingLive = null;
    applyLive();
    renderApp();
  }
  document.addEventListener('pointerdown', function () { window.__pointerDown = true; }, true);
  document.addEventListener('pointerup', function () { window.__pointerDown = false; setTimeout(flushPendingLive, 0); }, true);
  document.addEventListener('pointercancel', function () { window.__pointerDown = false; }, true);
  document.addEventListener('change', function (e) {
    if (e.target.id !== 'nbProtocol') return;
    var personal = e.target.value !== 'official';
    var a = document.getElementById('nbPersonal');
    var b = document.getElementById('nbOfficial');
    if (a) a.hidden = !personal;
    if (b) b.hidden = personal;
  });
  function toggleWork() {
    var r = state.route, bot = currentBot(r);
    if (!bot) return;
    var work = bot.status !== 'online';
    apiCall('/api/bots/' + encodeURIComponent(bot.id) + '/work', 'POST', { enabled: work })
      .then(function () { showToast(work ? '已恢复接待' : '已暂停接待'); liveRefresh(true); })
      .catch(function (e) { showToast('操作失败：' + e.message, true); });
  }
