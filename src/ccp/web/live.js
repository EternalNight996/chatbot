/* Chatbot Console v1.4.0 - live data adapter.
 * Same-origin, loopback only. Synchronous XHR on first paint keeps the
 * prototype's synchronous data model; subsequent refreshes are async. */
(function () {
  'use strict';

  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function hhmm(v) { var d = new Date(Number(v) || Date.now()); return pad(d.getHours()) + ':' + pad(d.getMinutes()); }
  function hhmmss(v) { var d = new Date(Number(v) || Date.now()); return pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds()); }
  function mdh(v) { var d = new Date(Number(v) || Date.now()); return pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + hhmm(v); }
  function cut(s, n) { s = String(s == null ? '' : s).replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n) + '…' : s; }
  function mask(u) { u = String(u || ''); return u.length >= 8 ? u.slice(0, 4) + ' **** ' + u.slice(-4) : u; }
  function arr(x, key) { return (x && x[key]) || []; }

  var CACHE_KEY = 'chatbot.v14.live.v2';
  var T0 = (window.performance && performance.now) ? performance.now() : Date.now();

  // 只读已预取的原始 JSON；真正的网络请求在 refreshRaw() 里异步完成。
  function q(url) {
    var raw = window.__RAW__;
    return raw && Object.prototype.hasOwnProperty.call(raw, url) ? raw[url] : null;
  }

  function fetchJson(url) {
    var base = (typeof window !== 'undefined' && window.__CCP_API_BASE__) ? window.__CCP_API_BASE__ : '';
    return fetch(base + url, { headers: { accept: 'application/json' }, cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
  }

  function refreshRaw(heavy) {
    var raw = window.__RAW__ || (window.__RAW__ = {});
    var core = [
      '/api/system/info',
      '/api/ops/summary',
      '/api/gateway/status',
      '/api/driver/status',
      '/api/roles/state',
      '/api/logs?limit=300',
      '/api/observe/events?limit=30',
      '/api/fleet/bots',
      '/api/instances'
    ];
    var heavyUrls = [
      '/api/personas',
      '/api/personas/presets',
      '/api/ops/releases',
      '/api/ops/backups',
      '/api/ops/deployments',
      '/api/memory/facts?limit=300',
      '/api/memory/runs?limit=20',
      '/api/memory/persons?limit=300',
      '/api/antirevoke?limit=50'
    ];
    var urls = heavy ? core.concat(heavyUrls) : core;
    return Promise.all(urls.map(function (u) {
      return fetchJson(u).then(function (j) { if (j !== null) raw[u] = j; });
    })).then(function () {
      var items = ((raw['/api/fleet/bots'] || {}).items) || [];
      return Promise.all(items.map(function (b) {
        if (b.transport === 'wechat') {
          var su = '/api/wechat/sessions?bot_id=' + encodeURIComponent(b.id);
          return fetchJson(su).then(function (wx) {
            if (wx !== null) raw[su] = wx;
            var list = (((wx || {}).items) || []);
            return Promise.all(list.map(function (s) {
              var mu = '/api/wechat/messages?bot_id=' + encodeURIComponent(b.id) + '&chat=' + encodeURIComponent(s.username || '') + '&limit=60';
              return fetchJson(mu).then(function (m) { if (m !== null) raw[mu] = m; });
            }));
          });
        }
        var cu = '/api/fleet/bots/' + encodeURIComponent(b.id) + '/chats';
        return fetchJson(cu).then(function (chats) {
          if (chats !== null) raw[cu] = chats;
          var sessions = (((chats || {}).items) || []).filter(function (s) { return s.session_id && s.count > 0; });
          return Promise.all(sessions.map(function (s) {
            var mu = '/api/chat/messages?session_id=' + encodeURIComponent(s.session_id) + '&bot_id=' + encodeURIComponent(b.id) + '&limit=60';
            return fetchJson(mu).then(function (m) { if (m !== null) raw[mu] = m; });
          }));
        });
      }));
    }).then(function () { return raw; });
  }

  function countdown(nextAt) {
    var ms = Number(nextAt) - Date.now();
    if (!nextAt || isNaN(ms)) return '—';
    if (ms <= 0) return '已到';
    var h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000);
    return pad(h) + ':' + pad(m);
  }

  function build() {
    var out = { ok: false, at: Date.now() };
    var info = q('/api/system/info') || {};
    var summary = q('/api/ops/summary') || {};
    var gw = q('/api/gateway/status') || summary.gateway || {};
    var driver = q('/api/driver/status') || {};
    var roles = q('/api/roles/state') || {};
    var personas = q('/api/personas') || { items: [] };
    var presetRes = q('/api/personas/presets') || { items: [] };
    var personaItems = arr(personas, 'items').slice();
    (arr(presetRes, 'items') || []).forEach(function (p) {
      if (!personaItems.some(function (x) { return x.role_id === p.id; })) {
        personaItems.push({
          role_id: p.id, name: p.name, persona: p.prompt,
          updated_at: 0, builtin_match: false, preset: true
        });
      }
    });
    var releases = q('/api/ops/releases') || { tags: [] };
    var backups = arr(q('/api/ops/backups'), 'items');
    var deploys = arr(q('/api/ops/deployments'), 'items');
    var logs = arr(q('/api/logs?limit=300'), 'items');
    var events = arr(q('/api/observe/events?limit=30'), 'items');
    var factsRes = q('/api/memory/facts?limit=300') || { items: [], group_items: [] };
    var runs = arr(q('/api/memory/runs?limit=20'), 'items');
    var persons = arr(q('/api/memory/persons?limit=300'), 'items');
    var fleet = arr(q('/api/fleet/bots'), 'items');
    var instById = {};
    arr(q('/api/instances'), 'items').forEach(function (it) { instById[it.id] = it; });
    var antirevoke = q('/api/antirevoke?limit=50') || { items: [] };

    if (!info.version && !fleet.length) return out;
    out.ok = true;
    out.sys = info;
    out.summary = summary;
    out.gateway = gw;
    out.roles = roles;
    out.personasRaw = personas;
    out.releasesRaw = releases;
    out.persons = {};
    persons.forEach(function (p) { out.persons[p.person_id] = p.nickname || p.person_id; });

    var roleName = roles.name || '值班人';
    var roleLabel = roles.shift_label || '';
    var roleWindow = (roles.shift_start || '—') + '–' + (roles.shift_end || '—');
    var roleNow = (arr(roles, 'roles') || []).filter(function (r) { return r.role_id === roles.role_id; })[0] || {};
    var groups = [];
    var sessionMap = {};
    var messageMap = {};

    var bots = fleet.map(function (b) {
      var cfg = b.config || {};
      var platformLabel = { qq: 'QQ', wechat: '微信', feishu: '飞书', telegram: 'Telegram', discord: 'Discord', wecom: '企业微信', wechat_mp: '公众号' }[b.platform] || b.platform || '机器人';
      var rawName = b.name || '机器人';
      var displayName = rawName;
      if (b.transport === 'channel' && rawName !== platformLabel) displayName = rawName + '·' + platformLabel;
      var gs = cfg.groups || [];
      var gnames = cfg.group_names || {};
      var isWechat = b.transport === 'wechat';
      var chats = isWechat ? [] : arr(q('/api/fleet/bots/' + encodeURIComponent(b.id) + '/chats'), 'items');
      var sessions;
      if (isWechat) {
        var wxSessions = arr(q('/api/wechat/sessions?bot_id=' + encodeURIComponent(b.id)), 'items');
        sessions = wxSessions.map(function (s) {
          var username = String(s.username || '');
          var sid = 'wechat:' + (username.indexOf('@chatroom') >= 0 ? 'group:' : 'private:') + username;
          var msgs = arr(q('/api/wechat/messages?bot_id=' + encodeURIComponent(b.id) + '&chat=' + encodeURIComponent(username) + '&limit=60'), 'items');
          var last = msgs.length ? msgs[msgs.length - 1] : null;
          messageMap[b.id + ':' + sid] = msgs.map(function (m) {
            var mine = !!m.is_self || String(m.sender_username || '') === String(cfg.wxid || '');
            var rawText = String(m.content || '');
            var mtype = String(m.type || '文本');
            if (mtype !== '文本' || /^<\?xml/i.test(rawText)) {
              rawText = '[' + mtype + ']';
            }
            return {
              kind: mine ? 'out' : 'in',
              sender: mine ? (b.name || '我') : (m.sender_nickname || m.sender_name || m.sender_username || '对方'),
              time: hhmm((Number(m.create_time) || 0) * 1000),
              text: rawText,
              ai: false
            };
          });
          var isGroup = username.indexOf('@chatroom') >= 0;
          var display = String(s.nickname || username);
          var label = (isGroup ? '群·' : '私聊·') + display;
          return {
            id: sid,
            name: cut(label, 40),
            kind: isGroup ? 'group' : 'dm',
            platform: platformLabel,
            account: username,
            members: null,
            events: msgs.length,
            unread: Number(s.unread) || 0,
            time: hhmm((Number(s.last_time) || 0) * 1000),
            preview: last ? (cut((last.is_self || String(last.sender_username || '') === String(cfg.wxid || '')) ? (b.name || '我') : (last.sender_nickname || last.sender_name || last.sender_username || ''), 12) + '：' + cut(String(last.type || '文本') !== '文本' ? ('[' + last.type + ']') : last.content, 36)) : '暂无消息'
          };
        });
      } else {
        sessions = chats.filter(function (s) { return s.session_id; }).map(function (s) {
          var sid = s.session_id;
          var msgs = [];
          if (s.count > 0) msgs = arr(q('/api/chat/messages?session_id=' + encodeURIComponent(sid) + '&bot_id=' + encodeURIComponent(b.id) + '&limit=60'), 'items');
          var last = msgs.length ? msgs[msgs.length - 1] : null;
          messageMap[b.id + ':' + sid] = msgs.map(function (m) {
            return {
              kind: m.role === 'assistant' ? 'out' : (m.role === 'user' ? 'in' : 'sys'),
              sender: m.sender || (m.role === 'assistant' ? (b.name || '机器人') : '用户'),
              time: hhmm(m.ts),
              text: String(m.content || ''),
              ai: m.role === 'assistant'
            };
          });
          var account = sid.indexOf('group:') >= 0 ? sid.split(':').pop() : (sid.split(':').pop() || sid);
          var isGroup = s.kind === 'group' || s.kind === 'chat';
          var nm = String(s.name || '');
          if (!nm || nm.indexOf('oc_') === 0) nm = isGroup ? '未命名群聊' : '私聊';
          var label = isGroup ? ('群·' + nm) : ('私聊·' + nm);
          return {
            id: sid,
            name: cut(label, 40),
            kind: s.kind === 'group' ? 'group' : 'dm',
            platform: platformLabel,
            account: account,
            members: null,
            events: Number(s.count) || 0,
            unread: 0,
            time: hhmm(s.last_ts),
            preview: last ? (cut(last.sender || '', 12) + '：' + cut(last.content, 36)) : '暂无消息'
          };
        });
      }
      gs.forEach(function (gid) {
        groups.push({
          id: 'g' + gid,
          name: '群·' + (gnames[gid] || gid),
          account: String(gid),
          state: '已启用',
          members: '—',
          policy: '主动回复 ' + (cfg.strategy_proactive === 'off' ? 'off' : 'on')
        });
      });
      sessionMap[b.id] = sessions;
      var isOfficial = b.transport === 'official';
      var botInstId = (cfg.instance_id || (cfg.protocol_id === 'snowcat-b' ? 'snowcat-b' : 'snowcat-a'));
      var botInst = instById[botInstId];
      var liveOnline = botInst ? !!botInst.running : (b.work_state === 'working');
      return {
        id: b.id,
        config: cfg,
        name: displayName,
        role: b.title || '值班机器人',
        status: liveOnline ? 'online' : 'offline',
        init: String(displayName || '机').slice(-1),
        color: b.avatar_color || '#4b8dff',
        platform: platformLabel,
        account: b.transport === 'wechat' ? (cfg.account || cfg.wxid || '未绑定') : ((b.transport === 'channel' || isOfficial) ? (cfg.app_id ? ('AppID ' + cfg.app_id) : '未绑定') : (cfg.uin || cfg.self_id ? mask(cfg.uin || cfg.self_id) : '未绑定')),
        duty: '',
        window: '',
        remain: countdown(roles.next_at),
        groups: gs.length,
        sessions: sessions.length,
        unread: 0,
        memory: factsRes.items.length,
        personaV: 'v' + (b.persona_revision || 1),
        version: info.version || '—',
        bound: b.transport === 'wechat' ? !!(cfg.account || cfg.wxid || cfg.instance_id) : (isOfficial ? !!cfg.app_id : !!(cfg.uin || cfg.self_id)),
        hasSecret: !!cfg.has_secret,
        health: liveOnline ? 100 : 0,
        latency: gw.ready ? '在线' : null,
        instanceId: botInstId,
        model: cfg.llm_model || 'deepseek-chat',
        persona: b.persona || '',
        mode: b.mode || '',
        transport: b.transport || '',
        endpoint: cfg.onebot_url || b.endpoint || '',
        webSearch: cfg.web_search === true,
        proactiveEnabled: cfg.proactive_enabled !== false,
        mentionReply: cfg.mention_reply_enabled !== false,
        visionEnabled: !!cfg.vision_enabled,
        imageGenEnabled: !!cfg.image_gen_enabled,
        emojiEnabled: !!cfg.emoji_enabled,
        voiceEnabled: !!cfg.voice_enabled,
        selfId: cfg.self_id || cfg.uin || '',
        appId: cfg.app_id || '',
        protocol: b.transport === 'wechat' ? ('wechatauto ' + (cfg.protocol_id || '') + ' · 本地协议') : (isOfficial ? 'QQ 官方机器人 API v2' : ('SnowLuma ' + (driver.version || '') + ' · OneBot v11').replace('SnowLuma  ·', 'SnowLuma ·')),
        note: '群白名单 ' + gs.length + ' · 主动回复 ' + (cfg.strategy_proactive === 'off' ? '关闭' : '开启')
      };
    });

    out.bots = bots;
    out.sessions = sessionMap;
    out.messages = messageMap;
    out.whitelist = groups;
    out.instances = Object.keys(instById).map(function (k) { return instById[k]; });

    out.activity = events.slice().reverse().map(function (e) {
      var p = e.payload || {};
      var text = '';
      if (e.kind === 'llm.call.completed') text = (p.model || '') + ' · ' + (p.latency_ms || 0) + 'ms · ' + ((p.tokens_in || 0) + (p.tokens_out || 0)) + ' tokens';
      else if (e.kind === 'memory.extracted') text = '新增 ' + (p.facts || 0) + ' · 群记忆 ' + (p.group_facts || 0) + ' · ' + (p.elapsed_ms || 0) + 'ms';
      else if (e.kind === 'strategy.hit') text = (p.strategy || '') + (p.at_me ? ' · @我' : '');
      else text = cut(JSON.stringify(p), 90);
      return { time: hhmm(e.ts), dot: e.level === 'error' ? 'bad' : (e.level === 'warn' ? 'warn' : 'ok'), type: e.kind, text: text, bot: roleName };
    });

    var kindMap = { person: '人物', group: '群记忆', preference: '偏好', rule: '群规' };
    out.facts = (factsRes.items || []).map(function (f) {
      return {
        id: String(f.id),
        subject: out.persons[f.person_id] || (f.person_id ? ('用户 ' + f.person_id) : roleName),
        pred: (f.tags && f.tags[0]) || (kindMap[f.kind] || '事实'),
        obj: f.fact || f.fact_key || '',
        conf: Math.round((Number(f.confidence) || 0.9) * 100),
        src: Math.max(1, Number(f.hit_count) || 1),
        updated: mdh(f.updated_at),
        kind: kindMap[f.kind] || '事实',
        quote: f.fact || '',
        sourceTime: mdh(f.created_at),
        run: '#' + f.id
      };
    }).concat((factsRes.group_items || []).map(function (f) {
      return {
        id: String(f.id), subject: '群 ' + (f.group_id || ''), pred: '班次', obj: f.fact || '',
        conf: Math.round((Number(f.confidence) || 0.9) * 100), src: 1, updated: mdh(f.created_at),
        kind: '群记忆', quote: f.fact || '', sourceTime: mdh(f.created_at), run: '#' + f.id
      };
    }));
    out.runs = runs.map(function (r) {
      return {
        id: '#' + r.id, time: hhmm(r.created_at), scope: r.session_id || ('群 ' + (r.group_id || '')),
        add: Number(r.facts_written) || 0, merge: 0, conflict: 0,
        cost: r.status === 'ok' ? 'ok' : '失败'
      };
    });

    out.shifts = (arr(roles, 'roles') || []).map(function (r) {
      var state = r.role_id === roles.role_id ? 'active' : (r.role_id === roles.next_role_id ? 'next' : 'done');
      return {
        id: r.role_id, name: r.name, window: (r.shift_start || '') + '–' + (r.shift_end || ''),
        duty: r.duty || '', persona: (r.name || '') + ' · ' + (r.persona_chars || 0) + ' 字',
        state: state,
        stateLabel: state === 'active' ? '值守中' : (state === 'next' ? '下一班' : '已交班'),
        left: state === 'active' ? countdown(roles.next_at) : (state === 'next' ? hhmm(roles.next_at) + ' 接班' : '—')
      };
    });
    out.shiftLog = (arr(roles, 'recent_switches') || []).filter(function (s) { return s.role_id === 'xiaomeng' || s.role_id === 'xiaofen'; }).map(function (s) {
      return { time: hhmm(s.ts), text: (s.name || '') + ' 接班（' + (s.trigger === 'schedule' ? '定时' : s.trigger || '手动') + '）', by: s.notice_ok === true ? '旧版公告' : '上线招呼' };
    });

    out.personas = personaItems.map(function (p) {
      return {
        id: p.role_id, name: p.name,
        state: p.role_id === roles.role_id ? 'active' : 'history',
        chars: Number(p.chars) || String(p.persona || '').length,
        at: p.updated_at ? mdh(p.updated_at) : (p.preset ? '预设' : '内置'),
        by: p.preset ? '预设' : (p.builtin_match ? '内置' : '自定义'),
        note: p.preset ? '角色预设' : (p.builtin_match ? '内置人设' : '自定义人设'),
        text: p.persona || '',
        roleId: p.role_id,
        revision: p.persona_revision || 0
      };
    });

    out.shifts.forEach(function (s) {
      var p = out.personas.filter(function (x) { return x.id === s.id; })[0];
      if (p) s.persona = p.name + ' · ' + p.chars + ' 字';
    });

    var tags = (releases.tags || []);
    var curTag = (summary.git && summary.git.tag) || (tags[0] && tags[0].tag) || '';
    out.releases = tags.slice(0, 6).map(function (t, i) {
      return {
        tag: t.tag, state: t.tag === curTag ? 'current' : (i === 0 ? 'candidate' : 'rollback'),
        at: mdh(Date.parse(t.date) || 0), by: '', note: t.tag === curTag ? '当前生产' : '可回滚点',
        commit: String(t.commit || '').slice(0, 7)
      };
    });
    if (!out.releases.length && curTag) out.releases = [{ tag: curTag, state: 'current', at: '—', by: '', note: '当前生产', commit: String((summary.git && summary.git.commit) || '').slice(0, 7) }];

    out.backups = backups.slice(0, 6).map(function (b) {
      return { id: b.name, time: b.mtime_iso ? b.mtime_iso.replace('T', ' ').slice(5, 16) : '—', size: (b.size_mb || 0) + ' MB', state: 'ok', note: b.source === 'staging' ? 'staging 备份' : '生产备份' };
    });
    out.deployments = deploys.slice(0, 6).map(function (d) {
      return {
        tag: d.tag || d.name || '—',
        at: d.mtime_iso ? d.mtime_iso.replace('T', ' ').slice(5, 16) : (d.started_at || '—'),
        by: '',
        state: d.promote_ok === false ? '失败' : '成功',
        dur: ''
      };
    });

    out.logs = logs.map(function (l) {
      return { time: hhmmss(l.ts), level: String(l.level || 'info').toLowerCase(), src: l.logger || '', msg: cut(l.msg, 220) };
    });

    out.members = persons.slice(0, 8).map(function (p) {
      var nm = p.nickname || p.person_id;
      return { name: nm, role: '群成员', init: String(nm).slice(-1), color: '#4a6178', note: (p.msg_count || 0) + ' 条消息 · ' + (p.fact_count || 0) + ' 条记忆' };
    });

    out.meta = {
      roleId: roles.role_id || '',
      roleName: roleName,
      roleLabel: roleLabel,
      roleWindow: roleWindow,
      roleDuty: roleNow.duty || '',
      nextName: roles.next_name || '',
      nextAt: roles.next_at || 0,
      notice: (roles.notice && roles.notice.content) || '',
      gatewayReady: !!gw.ready,
      gatewayRunning: !!gw.running,
      gatewayPid: gw.pid || null,
      driverVersion: driver.version || '',
      driverUrl: (location.port === '18787' ? 'http://127.0.0.1:3010' : (driver.gateway && driver.gateway.http_port ? ('http://127.0.0.1:' + driver.gateway.http_port) : 'http://127.0.0.1:3010')),
      protocolPersonal: 'SnowLuma ' + (driver.version || '') + ' · OneBot v11',
      version: info.version || '',
      tag: curTag,
      commit: (summary.git && summary.git.commit) || '',
      facts: out.facts.length,
      conflicts: 0,
      sessions: Object.keys(sessionMap).reduce(function (n, k) { return n + sessionMap[k].length; }, 0),
      dbMb: (summary.db && summary.db.size_mb) || 0,
      antirevoke: (antirevoke.items || []).length
    };
    out.fp = [
      out.meta.roleId,
      out.meta.version,
      out.bots.map(function (b) {
        return [
          b.id, b.status, b.bound ? 1 : 0, b.instanceId || '',
          b.account || '', (b.config && b.config.deploy_pending) ? 1 : 0,
          b.config && b.config.onebot_url ? 1 : 0,
          b.sessions, b.memory
        ].join(':');
      }).join(','),
      (out.instances || []).map(function (x) {
        return [x.id, x.status, x.running ? 1 : 0, x.webui ? 1 : 0, x.webui_port, x.onebot_port].join(':');
      }).join(','),
      (out.activity[0] || {}).type + ':' + (out.activity[0] || {}).time,
      out.shifts.map(function (s) { return s.state; }).join(','),
      Object.keys(out.messages || {}).map(function (k) {
        var a = out.messages[k] || [];
        var z = a[a.length - 1] || {};
        return k + ':' + a.length + ':' + (z.time || '') + ':' + String(z.text || '').slice(0, 24);
      }).join('|')
    ].join('~');
    return out;
  }

  function readCache() {
    try {
      var c = JSON.parse(localStorage.getItem(CACHE_KEY) || 'null');
      if (c && c.ok) return c;
    } catch (e) { /* ignore */ }
    return null;
  }

  function writeCache(out) {
    try { localStorage.setItem(CACHE_KEY, JSON.stringify(out)); } catch (e) { /* quota / file:// */ }
  }

  function splash(show) {
    var el = document.getElementById('live-splash');
    if (!show) {
      if (el) {
        el.style.opacity = '0';
        setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 180);
      }
      return;
    }
    if (el) return;
    el = document.createElement('div');
    el.id = 'live-splash';
    el.innerHTML = '<div class="ls-card"><div class="ls-duck">🦆</div><div class="ls-title">Chatbot 指挥台</div><div class="ls-sub">正在连接控制面 127.0.0.1:8787…</div><div class="ls-bar"><i></i></div></div>';
    var css = document.createElement('style');
    css.textContent = '#live-splash{position:fixed;inset:0;z-index:99999;background:#0b1119;display:flex;align-items:center;justify-content:center;color:#dfe8f4;font-family:system-ui,"Microsoft YaHei",sans-serif;transition:opacity .18s}#live-splash .ls-card{text-align:center;min-width:220px}#live-splash .ls-duck{font-size:40px;line-height:1;margin-bottom:10px}#live-splash .ls-title{font-size:16px;font-weight:600;letter-spacing:.02em}#live-splash .ls-sub{margin-top:6px;font-size:12px;color:#8aa0b8}#live-splash .ls-bar{margin:16px auto 0;width:160px;height:3px;border-radius:2px;background:#1b2938;overflow:hidden}#live-splash .ls-bar i{display:block;width:40%;height:100%;background:#4b8dff;border-radius:2px;animation:lsmove 1.1s ease-in-out infinite}@keyframes lsmove{0%{transform:translateX(-30%)}50%{transform:translateX(190%)}100%{transform:translateX(-30%)}}';
    document.head.appendChild(css);
    document.body.appendChild(el);
  }

  var cached = readCache();
  if (cached) window.__LIVE__ = cached;
  if (!cached) splash(true);

  window.__liveBuild = build;
  window.__liveBuildAsync = function (opts) {
    return refreshRaw(!!(opts && opts.heavy)).then(function () {
      var out = build();
      writeCache(out);
      return out;
    });
  };

  function applyReady() {
    if (typeof window.__v14ApplyLive === 'function') {
      window.__v14ApplyLive();
      return;
    }
    setTimeout(applyReady, 30);
  }

  setInterval(function () {
    if (document.hidden || window.__liveBusy) return;
    if (typeof window.__liveRefresh === 'function') window.__liveRefresh({ toast: false, heavy: false });
  }, 10000);
  refreshRaw(true).then(function () {
    var out = build();
    window.__LIVE__ = out;
    window.__liveReadyMs = Math.round(((window.performance && performance.now) ? performance.now() : Date.now()) - T0);
    writeCache(out);
    splash(false);
    if (typeof window.__v14ApplyLive === 'function') window.__v14ApplyLive();
    else applyReady();
  }).catch(function () {
    splash(false);
  });
})();
