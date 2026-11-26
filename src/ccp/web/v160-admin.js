(function () {
  "use strict";
  var $ = function (s) { return document.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  var DEMO = new URLSearchParams(location.search).get("demo") === "1";
  var ACTOR = "web-admin";
  var S = {
    demo: DEMO, tab: "groups", bots: [], groups: [], events: {}, cfg: null, versions: [], diff: [],
    persona: null, history: [], preview: null, cfgBot: "", personaBot: "",
    flashKey: "", groupBanner: "", showVersions: false, showDiff: false, conflictData: null
  };
  var FIX = {
    bots: [
      { id: "bot_d8ce186e4af7", name: "值班小舟" },
      { id: "bot_b79b5fc677d7", name: "夜班小粉" },
      { id: "bot_8cf490aa131b", name: "答疑小满" }
    ],
    groups: [
      { group_id: "984074316", group_name: "代码百世书 · 群聊", bot_id: "bot_d8ce186e4af7", owner_id: "10001", status: "active", allowed_features: ["reply", "proactive", "knowledge"], hourly_cap: 5, daily_cap: 30, expires_at: 0, approved_by: "阿策" },
      { group_id: "725839104", group_name: "MengBot 用户群", bot_id: "bot_b79b5fc677d7", owner_id: "10002", status: "pending", allowed_features: ["reply"], hourly_cap: 3, daily_cap: 20, expires_at: 1796000000000, approved_by: "" },
      { group_id: "612345678", group_name: "旧测试群", bot_id: "bot_8cf490aa131b", owner_id: "10003", status: "revoked", allowed_features: ["reply", "knowledge"], hourly_cap: 2, daily_cap: 10, expires_at: 0, approved_by: "小梦" }
    ],
    events: {
      "612345678|bot_8cf490aa131b": [
        { ts: Date.now() - 86400000 * 8, actor: "阿策", action: "submit", from: "—", to: "pending", reason: "新群登记，等待群规" },
        { ts: Date.now() - 86400000 * 7, actor: "小梦", action: "approve", from: "pending", to: "active", reason: "群规已登记" },
        { ts: Date.now() - 86400000 * 2, actor: "阿策", action: "revoke", from: "active", to: "revoked", reason: "群规复核未通过" }
      ]
    },
    cfg: {
      bot_id: "bot_d8ce186e4af7", revision: 4,
      effective: { model: "deepseek-chat", persona_profile: { display_name: "值班小舟" }, reply_policy: { max_chars: 40 }, recommend_enabled: true, rate_limits: { hourly: 120, daily: 800 } },
      layers: [
        { key: "default", source: "code", values: { model: "deepseek-chat", reply_policy: { max_chars: 80 } } },
        { key: "global", source: "runtime", values: { recommend_enabled: false } },
        { key: "bot", source: "bots.config", values: { reply_policy: { max_chars: 40 }, recommend_enabled: true } },
        { key: "group", source: "group_channels · 984074316", values: { rate_limits: { hourly: 60 } } }
      ]
    },
    versions: [{ revision: 4, actor: "阿策", note: "收紧回复长度", ts: Date.now() - 86400000 }, { revision: 3, actor: "小梦", note: "开启推荐", ts: Date.now() - 86400000 * 3 }],
    diff: [{ path: "reply_policy.max_chars", from: 80, to: 40 }, { path: "recommend_enabled", from: false, to: true }],
    persona: {
      persona: "我是值班小舟，说话简短。", source: "bot", revision: 5,
      profile: { display_name: "值班小舟", tone: ["温和", "干练"], tone_strength: 3, length_mode: "standard", length_max: 40, step_length_max: 80, forbidden_phrases: ["作为AI助手", "很高兴为您服务"], self_disclosure: "on_ask", fallback_line: "我是这里的值班助手，有问题直接说。", delay_min_ms: 800, delay_max_ms: 1500, delay_by_length: true, humanize_enabled: true }
    },
    history: [{ revision: 5, actor: "阿策", note: "收紧语气", ts: Date.now() - 86400000 }, { revision: 4, actor: "小梦", note: "初版", ts: Date.now() - 86400000 * 4 }]
  };
  var BUILTIN = ["作为AI助手", "作为 AI 助手", "很高兴为您服务", "很高兴为你服务", "请问还有什么可以帮您", "我是人工智能", "我是 AI", "我只是一个程序", "我不能感情用事", "根据我的训练数据", "作为一个语言模型", "我无法感受", "我没有情感", "我是虚拟的", "我是机器人", "我不是真人", "请咨询人工", "转人工", "客服机器人", "自动回复", "系统提示", "免责声明", "本消息由AI生成", "AI生成", "模型生成", "机器人回复", "自动生成", "无法回答"].slice(0, 28);

  function esc(v) { return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function fmt(ts) { if (!ts) return "长期"; var d = new Date(ts); if (isNaN(d.getTime())) return "—"; return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
  function now() { return Date.now(); }
  function parse(v) { if (typeof v !== "string") return v; try { return JSON.parse(v); } catch (e) { return v; } }
  function toast(msg, bad) { var t = $("#toast"); t.textContent = msg; t.className = "toast" + (bad ? " bad" : ""); t.style.display = "block"; clearTimeout(t._t); t._t = setTimeout(function () { t.style.display = "none"; }, 3600); }
  function closeOverlay() { $("#overlay").innerHTML = ""; }
  function overlay(html) { $("#overlay").innerHTML = html; }
  function banner(tab, msg, bad) { var el = $("#" + (tab === "groups" ? "groupBanner" : tab === "config" ? "cfgBanner" : "personaBanner")); if (!el) return; el.className = "banner " + (bad ? "bad" : "info") + (msg ? " show" : ""); el.textContent = msg || ""; }
  function api(path, opt) {
    opt = opt || {};
    var headers = Object.assign({ "content-type": "application/json", "X-CCP-Actor": ACTOR }, opt.headers || {});
    return fetch(path, Object.assign({}, opt, { headers: headers })).then(function (r) {
      return r.text().then(function (t) {
        var j = {}; try { j = t ? JSON.parse(t) : {}; } catch (e) { j = {}; }
        if (!r.ok) {
          var detail = j && j.detail;
          var code = (j && j.code) || (detail && detail.code) || (j && j.error && j.error.code) || "";
          var msg = typeof detail === "string" ? detail : (detail && (detail.message || detail.error)) || (j && j.message) || code || ("HTTP " + r.status);
          var err = new Error(msg); err.status = r.status; err.code = code; err.payload = j; throw err;
        }
        return j;
      });
    });
  }
  function normLayers(x) { if (Array.isArray(x)) return x; var out = []; if (x && typeof x === "object") { ["default", "global", "bot", "group"].forEach(function (k) { if (x[k]) out.push({ key: k, source: x[k].source || k, values: x[k].values || x[k] }); }); } return out; }
  function normDiff(x) { if (Array.isArray(x)) return x; var c = (x && x.changes) || {}; return Object.keys(c).map(function (k) { return { path: k, from: c[k] && c[k].from, to: c[k] && c[k].to }; }); }
  function normGroup(g) { var f = parse(g.allowed_features); if (!Array.isArray(f)) f = []; return Object.assign({}, g, { allowed_features: f, hourly_cap: g.hourly_cap == null ? 0 : Number(g.hourly_cap), daily_cap: g.daily_cap == null ? 0 : Number(g.daily_cap) }); }
  function normEvent(e) { var d = parse(e.detail || {}); var from = (d && d.from) || e.from || ""; var to = (d && d.to) || e.to || ""; if (!from || !to) { var m = { create: ["—", "pending"], submit: ["—", "pending"], approve: ["pending", "active"], reject: ["pending", "rejected"], suspend: ["active", "suspended"], resume: ["suspended", "active"], revoke: ["active", "revoked"] }; if (m[e.action]) { from = from || m[e.action][0]; to = to || m[e.action][1]; } } return { ts: e.created_at || e.ts || 0, actor: e.actor || "", action: e.action || "", from: from || "—", to: to || "—", reason: e.reason || (d && d.reason) || "" }; }
  function groupKey(g) { return g.group_id + "|" + g.bot_id; }
  function groupByKey(k) { return S.groups.filter(function (g) { return groupKey(g) === k; })[0]; }
  function botName(id) { var b = S.bots.filter(function (x) { return x.id === id; })[0]; return b ? b.name : id; }
  function statusPill(s) { var m = { active: ["已生效", "on"], pending: ["待审批", "warn"], suspended: ["已暂停", "warn"], expired: ["已过期", "off"], revoked: ["已撤销", "off"], rejected: ["已拒绝", "off"] }; var x = m[s] || [s, ""]; return '<span class="pill ' + x[1] + '">' + esc(x[0]) + "</span>"; }
  function chips(a) { var m = { reply: "回复", proactive: "主动", recruit: "招募", knowledge: "知识", recommend: "推荐" }; return '<div class="chips">' + ((a && a.length) ? a.map(function (x) { return '<span class="chip">' + esc(m[x] || x) + "</span>"; }).join("") : '<span class="hint">—</span>') + "</div>"; }

  function showDemo() { var b = $("#demoBadge"); b.className = "badge show"; b.textContent = "演示数据（?demo=1）"; }
  function useDemo() {
    S.bots = JSON.parse(JSON.stringify(FIX.bots)); S.groups = JSON.parse(JSON.stringify(FIX.groups)); S.events = JSON.parse(JSON.stringify(FIX.events));
    S.cfg = JSON.parse(JSON.stringify(FIX.cfg)); S.versions = JSON.parse(JSON.stringify(FIX.versions)); S.diff = JSON.parse(JSON.stringify(FIX.diff));
    S.persona = JSON.parse(JSON.stringify(FIX.persona)); S.history = JSON.parse(JSON.stringify(FIX.history)); S.preview = null;
    S.cfgBot = S.bots[0].id; S.personaBot = S.bots[0].id; showDemo();
  }
  function refreshBotSelects() {
    var opts = S.bots.map(function (b) { return '<option value="' + esc(b.id) + '">' + esc(b.name) + " · " + esc(b.id.slice(0, 8)) + "</option>"; }).join("");
    $("#fBot").innerHTML = '<option value="">全部</option>' + opts;
    $("#cfgBot").innerHTML = opts; $("#personaBot").innerHTML = opts;
    if (!S.bots.length) { S.cfgBot = ""; S.personaBot = ""; return; }
    if (!S.cfgBot || !S.bots.some(function (b) { return b.id === S.cfgBot; })) S.cfgBot = S.bots[0].id;
    if (!S.personaBot || !S.bots.some(function (b) { return b.id === S.personaBot; })) S.personaBot = S.bots[0].id;
    $("#cfgBot").value = S.cfgBot; $("#personaBot").value = S.personaBot;
  }
  function renderBotsEmpty() {
    $("#groupTable").innerHTML = '<div class="empty">无机器人。先创建机器人后再配置授权/人设。</div>';
    $("#cfgEffective").textContent = "无机器人"; $("#cfgLayers").innerHTML = ""; $("#cfgRev").textContent = "revision —"; $("#cfgSource").textContent = "来源：—";
    $("#personaSource").textContent = "来源：—"; $("#previewBox").innerHTML = '<div class="empty">无机器人。</div>'; $("#personaHistory").innerHTML = '<div class="empty">无机器人。</div>'; $("#personaHistCount").textContent = "0 版";
  }
  function setTab(t) { S.tab = t; $$(".tabs button").forEach(function (b) { b.classList.toggle("on", b.getAttribute("data-tab") === t); }); $$(".tab").forEach(function (x) { x.hidden = x.id !== "tab-" + t; }); if (t === "groups") renderGroups(); if (t === "config") renderConfig(); if (t === "persona") renderPersona(); }
  function renderGroups() {
    var st = $("#fStatus").value, bt = $("#fBot").value, q = ($("#fSearch").value || "").trim().toLowerCase();
    if (!S.bots.length) { renderBotsEmpty(); return; }
    var rows = S.groups.filter(function (g) { return (!st || g.status === st) && (!bt || g.bot_id === bt) && (!q || (g.group_id + " " + (g.group_name || "") + " " + g.owner_id).toLowerCase().indexOf(q) >= 0); });
    $("#groupCount").textContent = rows.length + " / " + S.groups.length + " 行";
    $("#groupBanner").className = "banner bad" + (S.groupBanner ? " show" : ""); $("#groupBanner").textContent = S.groupBanner || "";
    if (!rows.length) { $("#groupTable").innerHTML = '<div class="empty">暂无授权行。点“新增授权”创建。</div>'; return; }
    $("#groupTable").innerHTML = '<table><thead><tr><th>群</th><th>机器人</th><th>群主</th><th>状态</th><th>能力</th><th>限额（时 / 日）</th><th>到期</th><th>审批人</th><th style="width:140px"></th></tr></thead><tbody>' + rows.map(function (g) {
      var k = groupKey(g);
      return '<tr id="grow-' + esc(k) + '" class="' + (S.flashKey === k ? "flash" : "") + '"><td><b>' + esc(g.group_name || g.group_id) + '</b><div class="mono">' + esc(g.group_id) + '</div></td><td>' + esc(botName(g.bot_id)) + '<div class="mono">' + esc(g.bot_id.slice(0, 10)) + '</div></td><td class="mono">' + esc(g.owner_id) + "</td><td>" + statusPill(g.status) + "</td><td>" + chips(g.allowed_features) + '</td><td class="mono">' + esc(g.hourly_cap) + " / " + esc(g.daily_cap) + '</td><td class="mono">' + fmt(g.expires_at) + "</td><td>" + esc(g.approved_by || "—") + '</td><td><button class="sm" data-act="edit-group" data-key="' + esc(k) + '">编辑</button> <button class="sm" data-act="approval" data-key="' + esc(k) + '">审批</button></td></tr>';
    }).join("") + "</tbody></table>";
    if (S.flashKey) { var el = document.getElementById("grow-" + S.flashKey); if (el) el.scrollIntoView({ block: "center" }); }
  }
  function groupForm(g) {
    var edit = !!g;
    return '<div class="modal-wrap"><div class="modal narrow"><div class="modal-head"><h3>' + (edit ? "编辑授权（群号/机器人锁定）" : "新增授权") + '</h3><span class="spacer"></span><button class="sm" data-act="close">关闭</button></div><div class="modal-body"><div class="form">'
      + '<label>群号<input id="gGid" value="' + esc(edit ? g.group_id : "") + '" ' + (edit ? "disabled" : "") + ' placeholder="例如 984074316"></label>'
      + '<label>机器人<select id="gBot" ' + (edit ? "disabled" : "") + ">" + S.bots.map(function (b) { return '<option value="' + esc(b.id) + '" ' + (edit && b.id === g.bot_id ? "selected" : "") + ">" + esc(b.name) + "</option>"; }).join("") + "</select></label>"
      + '<label>群主 ID<input id="gOwner" value="' + esc(edit ? g.owner_id : "") + '" placeholder="QQ 号"></label>'
      + '<label>群名（可选）<input id="gName" value="' + esc(edit ? g.group_name || "" : "") + '" placeholder="展示用"></label>'
      + '<label>每小时上限<input id="gHourly" type="number" min="0" value="' + esc(edit ? g.hourly_cap : 5) + '"></label>'
      + '<label>每日上限<input id="gDaily" type="number" min="0" value="' + esc(edit ? g.daily_cap : 30) + '"></label>'
      + '<label>到期（时间戳，0=长期）<input id="gExpires" type="number" value="' + esc(edit ? g.expires_at : 0) + '"></label>'
      + '<label>审批人（只读）<input value="' + esc(edit ? g.approved_by || "—" : "会话 actor") + '" disabled></label>'
      + '<div class="full"><div class="hint">允许能力（allowed_features）</div><div class="checks">' + ["reply", "proactive", "recruit", "knowledge", "recommend"].map(function (x) { return '<label><input type="checkbox" data-feature="' + x + '" ' + (edit && (g.allowed_features || []).indexOf(x) >= 0 ? "checked" : "") + "> " + x + "</label>"; }).join("") + "</div></div></div>"
      + '<div class="hint" style="margin-top:9px">' + (edit ? "群号与机器人不可改；换绑请走 rebind 二次确认。" : "重复 (群号, 机器人) 由后端返回 409，页面定位已有行，不静默覆盖。") + "</div>"
      + (edit ? '<div class="btnrow" style="margin-top:10px"><button class="danger" data-act="open-rebind" data-key="' + esc(groupKey(g)) + '">换绑（rebind，二次确认）</button></div>' : "")
      + '</div><div class="modal-foot"><button data-act="close">取消</button><button class="primary" data-act="save-group" data-key="' + (edit ? esc(groupKey(g)) : "") + '">' + (edit ? "保存修改" : "创建授权") + "</button></div></div></div>";
  }
  function openGroupModal(g) { overlay(groupForm(g)); }
  async function saveGroup(key) {
    if (S.demo) { toast("演示模式不写后端", true); return; }
    var gid = ($("#gGid").value || "").trim(), bot = $("#gBot").value, owner = ($("#gOwner").value || "").trim();
    var features = $$("[data-feature]").filter(function (x) { return x.checked; }).map(function (x) { return x.getAttribute("data-feature"); });
    var body = { group_id: gid, bot_id: bot, owner_id: owner, allowed_features: features, hourly_cap: +$("#gHourly").value, daily_cap: +$("#gDaily").value, expires_at: +$("#gExpires").value };
    if (!gid || !bot || !owner) { toast("群号、机器人、群主都要填", true); return; }
    if (!features.length) { toast("至少选择一项能力", true); return; }
    try {
      if (key) {
        var g = groupByKey(key); if (!g) return;
        delete body.group_id; delete body.bot_id;
        await api("/api/groups/" + encodeURIComponent(g.group_id) + "/" + encodeURIComponent(g.bot_id), { method: "PUT", body: JSON.stringify(body) });
        closeOverlay(); await loadGroups(); toast("已保存；群号/机器人保持锁定");
      } else {
        await api("/api/groups", { method: "POST", body: JSON.stringify(body) });
        closeOverlay(); await loadGroups(); toast("已创建授权");
      }
    } catch (e) {
      var code = (e && e.code) || (e && e.payload && e.payload.code) || "";
      if (!key && code === "group_bot_exists") {
        S.flashKey = gid + "|" + bot;
        S.groupBanner = "重复授权 409（group_bot_exists）：群 " + gid + " / " + botName(bot) + " 已存在，已定位到已有行；未覆盖。";
        closeOverlay(); await loadGroups(); toast("重复授权：已定位已有行，未覆盖", true);
      } else {
        banner("groups", "保存失败：" + e.message, true); toast("保存失败：" + e.message, true);
      }
    }
  }
  function openApproval(key) { approvalDrawer(key); }
  function approvalDrawer(key) {
    var g = groupByKey(key); if (!g) return;
    (async function () {
      try { await loadEvents(key); } catch (e) { banner("groups", "读取事件失败：" + e.message, true); }
      var ev = S.events[key] || [];
      overlay('<div class="drawer-wrap"><aside class="drawer"><div class="drawer-head"><h3>审批 / 事件 · ' + esc(g.group_name || g.group_id) + '</h3><span class="spacer"></span><button class="sm" data-act="close">关闭</button></div>'
        + '<div style="padding:12px 15px"><div class="kv"><dt>群 / 机器人</dt><dd>' + esc(g.group_id) + " / " + esc(botName(g.bot_id)) + "</dd><dt>状态</dt><dd>" + statusPill(g.status) + "</dd><dt>群主 / 审批人</dt><dd>" + esc(g.owner_id) + " / " + esc(g.approved_by || "—") + "</dd><dt>能力 / 限额</dt><dd>" + chips(g.allowed_features) + " · " + esc(g.hourly_cap) + "/" + esc(g.daily_cap) + "</dd></div></div>"
        + '<div style="padding:0 15px"><div class="hint">事件时间线（group_auth_events）</div></div><div class="timeline">' + (ev.length ? ev.map(function (x) { var cls = x.action === "approve" ? "ok" : (x.action === "revoke" || x.action === "reject" ? "bad" : ""); return '<div class="tl"><span class="dot ' + cls + '"></span><div><b>' + esc(x.action) + '</b> <span class="meta">' + new Date(x.ts).toLocaleString() + " · " + esc(x.actor) + " · " + esc(x.from) + " → " + esc(x.to) + '</span><div class="reason">' + esc(x.reason || "—") + "</div></div></div>"; }).join("") : '<div class="empty">还没有事件。</div>') + "</div>"
        + '<div style="padding:12px 15px;border-top:1px solid var(--line);margin-top:8px"><div class="hint" style="margin-bottom:6px">动作（理由对 reject/revoke 必填）</div><div class="btnrow">' + [["submit", "提交审批"], ["approve", "通过"], ["reject", "拒绝"], ["suspend", "暂停"], ["resume", "恢复"], ["revoke", "撤销"]].map(function (a) { return '<button class="sm ' + (a[0] === "revoke" ? "danger" : "") + '" data-act="evt" data-evt="' + a[0] + '" data-key="' + esc(key) + '">' + a[1] + "</button>"; }).join("") + '</div><input id="evtReason" placeholder="理由 / 备注" style="width:100%;margin-top:7px"></div></aside></div>');
    })();
  }
  async function eventAction(key, action) {
    if (S.demo) { toast("演示模式不写后端", true); return; }
    var g = groupByKey(key); if (!g) return;
    var reason = ($("#evtReason") || {}).value || "";
    if ((action === "reject" || action === "revoke") && !reason.trim()) { toast("拒绝/撤销必须填理由", true); return; }
    try {
      await api("/api/groups/" + encodeURIComponent(g.group_id) + "/" + encodeURIComponent(g.bot_id) + "/" + action, { method: "POST", body: JSON.stringify({ reason: reason }) });
      await loadGroups(); await loadEvents(key);
      approvalDrawer(key); toast("已记录 " + action);
    } catch (e) {
      banner("groups", "审批动作失败：" + e.message, true); toast("审批动作失败：" + e.message, true);
    }
  }
  function openRebind(key) {
    var g = groupByKey(key); if (!g) return;
    overlay('<div class="modal-wrap"><div class="modal narrow"><div class="modal-head"><h3>换绑机器人 · 二次确认</h3><span class="spacer"></span><button class="sm" data-act="close">关闭</button></div><div class="modal-body"><div class="banner info show">换绑会写审计；旧行 revoked，新行重新 pending/active；不会新增重复行。</div><div class="form"><label>原机器人<input value="' + esc(botName(g.bot_id)) + '" disabled></label><label>新机器人<select id="reBot">' + S.bots.filter(function (b) { return b.id !== g.bot_id; }).map(function (b) { return '<option value="' + esc(b.id) + '">' + esc(b.name) + "</option>"; }).join("") + '</select></label><label class="full">理由<input id="reReason" placeholder="例如：值班机器人更换"></label></div></div><div class="modal-foot"><button data-act="close">取消</button><button class="danger" data-act="do-rebind" data-key="' + esc(key) + '">确认换绑</button></div></div></div>');
  }
  async function doRebind(key) {
    if (S.demo) { toast("演示模式不写后端", true); return; }
    var g = groupByKey(key); if (!g) return;
    var nb = ($("#reBot") || {}).value, reason = ($("#reReason") || {}).value || "";
    if (!nb) { toast("选择新机器人", true); return; }
    if (!reason.trim()) { toast("换绑必须填理由", true); return; }
    try {
      await api("/api/groups/" + encodeURIComponent(g.group_id) + "/" + encodeURIComponent(g.bot_id) + "/rebind", { method: "POST", body: JSON.stringify({ new_bot_id: nb, reason: reason }) });
      closeOverlay(); await loadGroups(); toast("已换绑（二次确认；行数不变）");
    } catch (e) { banner("groups", "换绑失败：" + e.message, true); toast("换绑失败：" + e.message, true); }
  }
  async function loadBots() {
    try {
      var d = await api("/api/fleet/bots"); S.bots = d.items || []; refreshBotSelects();
      if (!S.bots.length) { renderBotsEmpty(); return false; }
      S.cfgBot = S.cfgBot || S.bots[0].id; S.personaBot = S.personaBot || S.bots[0].id; return true;
    } catch (e) { banner("groups", "加载机器人失败：" + e.message, true); renderBotsEmpty(); return false; }
  }
  async function loadGroups() {
    try { var d = await api("/api/groups"); S.groups = (d.items || []).map(normGroup); banner("groups", ""); renderGroups(); }
    catch (e) { S.groups = []; banner("groups", "加载群授权失败：" + e.message, true); renderGroups(); throw e; }
  }
  async function loadEvents(key) {
    var g = groupByKey(key); if (!g) return;
    var d = await api("/api/groups/" + encodeURIComponent(g.group_id) + "/" + encodeURIComponent(g.bot_id) + "/events");
    S.events[key] = (d.items || []).map(normEvent);
  }
  function renderConfig() {
    if (!S.cfg) { $("#cfgEffective").textContent = "无机器人或无配置"; $("#cfgLayers").innerHTML = ""; $("#cfgRev").textContent = "revision —"; $("#cfgSource").textContent = "来源：—"; $("#cfgVersions").hidden = true; $("#cfgDiff").hidden = true; return; }
    $("#cfgRev").textContent = "revision " + S.cfg.revision;
    var botLayer = normLayers(S.cfg.layers).filter(function (l) { return l.key === "bot"; })[0];
    $("#cfgSource").textContent = "来源：" + (botLayer ? botLayer.source : "effective");
    $("#cfgEffective").textContent = JSON.stringify(S.cfg.effective, null, 2);
    $("#cfgLayers").innerHTML = normLayers(S.cfg.layers).map(function (l) { return '<div class="layer ' + (l.key === "bot" ? "bot" : "") + '"><div class="lbl">' + esc(l.source) + ' <span class="spacer"></span><span class="badge">' + esc(l.key) + '</span></div><pre>' + esc(JSON.stringify(l.values, null, 2)) + "</pre></div>"; }).join("");
    $("#cfgVersions").hidden = !S.showVersions; $("#cfgDiff").hidden = !S.showDiff;
    $("#cfgVersions").innerHTML = S.showVersions ? '<table><thead><tr><th>revision</th><th>actor</th><th>note</th><th>时间</th></tr></thead><tbody>' + S.versions.map(function (v) { return '<tr><td class="mono">' + v.revision + "</td><td>" + esc(v.actor) + "</td><td>" + esc(v.note) + '</td><td class="mono">' + new Date(v.ts || v.created_at).toLocaleString() + "</td></tr>"; }).join("") + "</tbody></table>" : "";
    $("#cfgDiff").innerHTML = S.showDiff ? '<div class="card-head" style="padding:0 0 8px"><h3>结构化 diff</h3></div><table><thead><tr><th>path</th><th>from</th><th>to</th></tr></thead><tbody>' + S.diff.map(function (d) { return '<tr><td class="mono">' + esc(d.path) + '</td><td class="mono">' + esc(JSON.stringify(d.from)) + '</td><td class="mono">' + esc(JSON.stringify(d.to)) + "</td></tr>"; }).join("") + "</tbody></table>" : "";
    var b = $("#cfgBanner");
    if (S.conflictData) { b.className = "banner bad show"; b.textContent = "409 版本冲突：当前 revision " + (S.conflictData.current_revision == null ? "?" : S.conflictData.current_revision) + "；已刷新 diff，请重提或回滚。"; }
    else { b.className = "banner info show"; b.textContent = "写入必须带 base_revision；不匹配返回 409 + 当前 revision + diff。"; }
  }
  async function loadVersions() {
    try { var d = await api("/api/bots/" + encodeURIComponent(S.cfgBot) + "/config/versions"); S.versions = d.items || []; renderConfig(); } catch (e) { banner("config", "加载版本失败：" + e.message, true); }
  }
  async function loadConfig() {
    if (!S.cfgBot) { S.cfg = null; renderConfig(); return; }
    try {
      var d = await api("/api/bots/" + encodeURIComponent(S.cfgBot) + "/config");
      S.cfg = d; S.cfg.layers = normLayers(d.layers); S.conflictData = null; S.showVersions = false; S.showDiff = false;
      await loadVersions(); renderConfig();
    } catch (e) { S.cfg = null; renderConfig(); banner("config", "加载配置失败：" + e.message, true); }
  }
  function openConfigEdit() {
    if (!S.cfg) { toast("没有可编辑的配置", true); return; }
    var e = S.cfg.effective || {}, rp = e.reply_policy || {}, rl = e.rate_limits || {};
    overlay('<div class="modal-wrap"><div class="modal narrow"><div class="modal-head"><h3>编辑机器人配置 · ' + esc(botName(S.cfgBot)) + '</h3><span class="spacer"></span><button class="sm" data-act="close">关闭</button></div><div class="modal-body"><div class="form"><label>model<input id="cModel" value="' + esc(e.model || "") + '"></label><label>max_chars<input id="cMax" type="number" value="' + esc(rp.max_chars == null ? "" : rp.max_chars) + '"></label><label>推荐开关<select id="cRecommend"><option value="true" ' + (e.recommend_enabled ? "selected" : "") + '>开启</option><option value="false" ' + (e.recommend_enabled ? "" : "selected") + '>关闭</option></select></label><label>每小时上限<input id="cHourly" type="number" min="0" value="' + esc(rl.hourly == null ? "" : rl.hourly) + '"></label><label>每日上限<input id="cDaily" type="number" min="0" value="' + esc(rl.daily == null ? "" : rl.daily) + '"></label><label class="full">note<input id="cNote" placeholder="变更说明"></label></div><div class="hint" style="margin-top:8px">提交 base_revision = ' + S.cfg.revision + "；只发五键。</div></div><div class=\"modal-foot\"><button data-act=\"close\">取消</button><button class=\"primary\" data-act=\"save-config\">保存并发布</button></div></div></div>");
  }
  function fiveKeyConfig() {
    var e = S.cfg.effective || {}, rp = Object.assign({}, e.reply_policy || {}), rl = { hourly: +$("#cHourly").value, daily: +$("#cDaily").value };
    rp.max_chars = +$("#cMax").value;
    return { model: $("#cModel").value, persona_profile: e.persona_profile || {}, reply_policy: rp, recommend_enabled: $("#cRecommend").value === "true", rate_limits: rl };
  }
  async function saveConfig() {
    if (S.demo) { toast("演示模式不写后端", true); return; }
    var body = fiveKeyConfig(), old = S.cfg.revision;
    try {
      await api("/api/bots/" + encodeURIComponent(S.cfgBot) + "/config", { method: "PUT", body: JSON.stringify({ config: body, base_revision: old, note: $("#cNote").value || "" }) });
      closeOverlay(); await loadConfig(); toast("已保存，revision " + S.cfg.revision);
    } catch (e) {
      if (e.status === 409) { S.conflictData = e.payload || {}; S.diff = normDiff(e.payload && e.payload.diff); S.showDiff = true; S.showVersions = true; closeOverlay(); await loadConfig(); S.conflictData = e.payload || {}; S.diff = normDiff(e.payload && e.payload.diff); S.showDiff = true; S.showVersions = true; renderConfig(); toast("409 版本冲突，已显示 diff", true); }
      else { banner("config", "保存失败：" + e.message, true); toast("保存失败：" + e.message, true); }
    }
  }
  async function showDiff() {
    var to = S.cfg ? S.cfg.revision : 0, from = Math.max(1, to - 1);
    try { var d = await api("/api/bots/" + encodeURIComponent(S.cfgBot) + "/config/diff?from=" + from + "&to=" + to); S.diff = normDiff(d); S.showDiff = true; S.showVersions = true; renderConfig(); } catch (e) { banner("config", "diff 失败：" + e.message, true); }
  }
  async function simulate409() {
    if (!S.cfg) return;
    var body = fiveKeyConfig ? null : null;
    var e = S.cfg.effective || {};
    var config = { model: e.model || "", persona_profile: e.persona_profile || {}, reply_policy: Object.assign({}, e.reply_policy || {}), recommend_enabled: !!e.recommend_enabled, rate_limits: { hourly: (e.rate_limits || {}).hourly || 0, daily: (e.rate_limits || {}).daily || 0 } };
    try { await api("/api/bots/" + encodeURIComponent(S.cfgBot) + "/config", { method: "PUT", body: JSON.stringify({ config: config, base_revision: Math.max(0, S.cfg.revision - 1), note: "stale-base probe" }) }); toast("未返回 409（revision 可能已变化）", true); await loadConfig(); }
    catch (err) { if (err.status === 409) { S.conflictData = err.payload || {}; S.diff = normDiff(err.payload && err.payload.diff); S.showDiff = true; S.showVersions = true; await loadConfig(); S.conflictData = err.payload || {}; S.diff = normDiff(err.payload && err.payload.diff); S.showDiff = true; S.showVersions = true; renderConfig(); toast("已用旧 revision 触发 409", true); } else { banner("config", "409 探测失败：" + err.message, true); } }
  }
  function openRollback() {
    if (!S.cfg) return;
    var target = Math.max(1, S.cfg.revision - 1); S.rollbackTarget = target;
    overlay('<div class="modal-wrap"><div class="modal narrow"><div class="modal-head"><h3>回滚二次确认</h3><span class="spacer"></span><button class="sm" data-act="close">关闭</button></div><div class="modal-body"><div class="banner bad show">回滚到 revision ' + target + " 会覆盖当前 revision " + S.cfg.revision + "；确认后写新版本行并保留历史。</div><div class=\"hint\">差异见下方 diff 面板。</div></div><div class=\"modal-foot\"><button data-act=\"close\">取消</button><button class=\"danger\" data-act=\"do-rollback\">确认回滚</button></div></div></div>");
  }
  async function doRollback() {
    var target = S.rollbackTarget || Math.max(1, S.cfg.revision - 1);
    try { await api("/api/bots/" + encodeURIComponent(S.cfgBot) + "/config/rollback", { method: "POST", body: JSON.stringify({ revision: +target, base_revision: S.cfg.revision }) }); S.rollbackTarget = null; closeOverlay(); await loadConfig(); toast("已回滚"); } catch (e) { banner("config", "回滚失败：" + e.message, true); }
  }
  function renderPersona() {
    if (!S.persona) { $("#personaSource").textContent = "来源：—"; $("#previewBox").innerHTML = '<div class="empty">无机器人。</div>'; $("#personaHistory").innerHTML = '<div class="empty">无机器人。</div>'; $("#personaHistCount").textContent = "0 版"; return; }
    var p = S.persona.profile || {};
    var src = S.persona.source || ""; var srcLabel = src === "bot" ? "机器人自定义" : src === "template" ? "班次模板" : (src || "—");
    $("#personaSource").textContent = "来源：" + srcLabel;
    $("#pName").value = p.display_name || ""; $("#pToneStrength").value = p.tone_strength == null ? 3 : p.tone_strength; $("#pTone").value = (p.tone || []).join(", "); $("#pLengthMax").value = p.length_max == null ? 40 : p.length_max; $("#pStepMax").value = p.step_length_max == null ? 80 : p.step_length_max; $("#pFallback").value = p.fallback_line || ""; $("#pForbidden").value = (p.forbidden_phrases || []).join(", "); $("#pDelayMin").value = p.delay_min_ms == null ? 800 : p.delay_min_ms; $("#pDelayMax").value = p.delay_max_ms == null ? 1500 : p.delay_max_ms; $("#pDelayByLength").checked = !!p.delay_by_length; $("#pHumanize").checked = !!p.humanize_enabled;
    $$("#pSelfDisclosure button").forEach(function (b) { b.classList.toggle("on", b.getAttribute("data-self") === p.self_disclosure); });
    $("#personaFields").disabled = !p.humanize_enabled; $("#rawNotice").hidden = !!p.humanize_enabled;
    $("#humanizeBadge").className = "badge " + (p.humanize_enabled ? "" : "warn"); $("#humanizeBadge").textContent = p.humanize_enabled ? "拟人已开启" : "原始策略（拟人关闭）";
    $("#personaRev").textContent = "revision " + S.persona.revision + " · 历史 " + S.history.length + " 版";
    $("#personaHistCount").textContent = S.history.length + " 版";
    $("#personaHistory").innerHTML = '<table><thead><tr><th>revision</th><th>actor</th><th>note</th><th>时间</th></tr></thead><tbody>' + S.history.map(function (h) { return '<tr><td class="mono">' + h.revision + "</td><td>" + esc(h.actor) + "</td><td>" + esc(h.note) + '</td><td class="mono">' + new Date(h.ts || h.created_at).toLocaleString() + "</td></tr>"; }).join("") + "</tbody></table>";
    renderPreview();
  }
  function renderPreview() {
    var box = $("#previewBox");
    if (!S.persona) { box.innerHTML = '<div class="empty">无机器人。</div>'; return; }
    if (!S.preview) { box.innerHTML = '<div class="empty">正在请求真实预览…</div>'; return; }
    var mode = (S.persona.profile || {}).self_disclosure || "on_ask";
    var greet = S.preview.greet || {}, know = S.preview.know || {}, ai = S.preview.ai || {};
    var matrix = { proactive: "是的，我是 AI 助手小舟，在群里帮大家值班；有问题直接说。", on_ask: "是的，我是 AI 助手；有什么问题直接说。", minimal: "是的，我是 AI 助手。" };
    box.innerHTML = '<div class="preview-row"><div class="u">在吗<div class="hint">问候</div></div><div><div class="a">' + esc(greet.text || "—") + '</div><div class="hint">rule_hits: ' + esc((greet.rule_hits || []).length) + " · " + esc(greet.chars || 0) + " 字 · 预计 " + esc(greet.delay_ms || 0) + 'ms</div></div></div>'
      + '<div class="preview-row"><div class="u">群规是什么<div class="hint">知识问答</div></div><div><div class="a">' + esc(know.text || "—") + '</div><div class="hint">rule_hits: ' + esc((know.rule_hits || []).length) + " · " + esc(know.chars || 0) + " 字</div></div></div>"
      + '<div class="preview-row"><div class="u">你是机器人吗<div class="hint">被问身份 · 当前 ' + esc(mode) + '</div></div><div><div class="a">' + esc(ai.text || "—") + '</div><div class="preview-matrix">' + ["proactive", "on_ask", "minimal"].map(function (m) { return '<div class="pm"><b>' + m + "</b><span>" + esc(matrix[m]) + '</span><span class="ok">承认 AI</span></div>'; }).join("") + '</div></div></div>';
  }
  async function refreshPreview() {
    if (!S.persona || !S.personaBot) return;
    var cases = [["greet", "在吗"], ["know", "群规是什么"], ["ai", "你是机器人吗"]];
    try {
      var out = {};
      for (var i = 0; i < cases.length; i++) { out[cases[i][0]] = await api("/api/bots/" + encodeURIComponent(S.personaBot) + "/persona/preview", { method: "POST", body: JSON.stringify({ sample_user_text: cases[i][1], scene: "group" }) }); }
      S.preview = out; renderPreview();
    } catch (e) { banner("persona", "预览失败：" + e.message, true); }
  }
  async function loadHistory() {
    try { var d = await api("/api/bots/" + encodeURIComponent(S.personaBot) + "/persona/history"); S.history = d.items || []; renderPersona(); } catch (e) { banner("persona", "加载历史失败：" + e.message, true); }
  }
  async function loadPersona() {
    if (!S.personaBot) { S.persona = null; S.history = []; renderPersona(); return; }
    try { var d = await api("/api/bots/" + encodeURIComponent(S.personaBot) + "/persona"); S.persona = d; S.history = []; await loadHistory(); renderPersona(); await refreshPreview(); }
    catch (e) { S.persona = null; S.history = []; renderPersona(); banner("persona", "加载人设失败：" + e.message, true); }
  }
  function syncPersona() {
    if (!S.persona) return;
    var p = S.persona.profile;
    p.display_name = $("#pName").value; p.tone_strength = +$("#pToneStrength").value; p.tone = ($("#pTone").value || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean); p.length_max = +$("#pLengthMax").value; p.step_length_max = +$("#pStepMax").value; p.fallback_line = $("#pFallback").value; p.forbidden_phrases = ($("#pForbidden").value || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean); p.delay_min_ms = +$("#pDelayMin").value; p.delay_max_ms = +$("#pDelayMax").value; p.delay_by_length = $("#pDelayByLength").checked; p.humanize_enabled = $("#pHumanize").checked;
    renderPreview();
  }
  async function publishPersona() {
    if (S.demo) { toast("演示模式不写后端", true); return; }
    if (!S.persona) return;
    syncPersona();
    try {
      await api("/api/bots/" + encodeURIComponent(S.personaBot) + "/persona", { method: "PUT", body: JSON.stringify({ persona: S.persona.persona || $("#pFallback").value, profile: S.persona.profile, base_revision: S.persona.revision }) });
      await loadPersona(); toast("已发布，revision " + S.persona.revision);
    } catch (e) { banner("persona", "发布失败：" + e.message, true); toast("发布失败：" + e.message, true); }
  }
  function openConfigEditWithTarget() { openConfigEdit(); }
  document.addEventListener("click", function (ev) {
    var t = ev.target.closest("[data-act],[data-tab],[data-self]"); if (!t) return;
    if (t.hasAttribute("data-tab")) { setTab(t.getAttribute("data-tab")); return; }
    if (t.hasAttribute("data-self")) { if (!S.persona || !S.persona.profile.humanize_enabled) return; S.persona.profile.self_disclosure = t.getAttribute("data-self"); renderPersona(); refreshPreview(); return; }
    var act = t.getAttribute("data-act"), key = t.getAttribute("data-key");
    if (act === "add-group") openGroupModal(null);
    else if (act === "edit-group") openGroupModal(groupByKey(key));
    else if (act === "approval") openApproval(key);
    else if (act === "save-group") saveGroup(key);
    else if (act === "open-rebind") openRebind(key);
    else if (act === "do-rebind") doRebind(key);
    else if (act === "evt") eventAction(key, t.getAttribute("data-evt"));
    else if (act === "close") closeOverlay();
    else if (act === "edit-config") openConfigEdit();
    else if (act === "save-config") saveConfig();
    else if (act === "toggle-versions") { S.showVersions = !S.showVersions; if (S.showVersions) loadVersions(); else renderConfig(); }
    else if (act === "show-diff") showDiff();
    else if (act === "simulate-409") simulate409();
    else if (act === "open-rollback") openRollback();
    else if (act === "do-rollback") doRollback();
    else if (act === "copy-template") { if (!S.persona) return; S.persona.source = "班次模板 → 机器人自定义"; S.persona.profile.display_name = $("#pName").value || "值班小舟"; renderPersona(); toast("已从班次模板复制；发布后写入 bots.persona"); }
    else if (act === "publish-persona") publishPersona();
  });
  document.addEventListener("input", function (ev) { if (ev.target.closest("#personaFields")) syncPersona(); });
  document.addEventListener("change", function (ev) {
    if (ev.target.id === "pHumanize") { if (S.persona) { S.persona.profile.humanize_enabled = ev.target.checked; renderPersona(); } return; }
    if (ev.target.closest("#personaFields")) syncPersona();
    if (ev.target.id === "fStatus" || ev.target.id === "fBot") renderGroups();
    if (ev.target.id === "cfgBot") { S.cfgBot = ev.target.value; loadConfig(); }
    if (ev.target.id === "personaBot") { S.personaBot = ev.target.value; loadPersona(); }
  });
  $("#fSearch").addEventListener("input", renderGroups);
  $("#fStatus").addEventListener("change", renderGroups); $("#fBot").addEventListener("change", renderGroups);
  (async function boot() {
    setTab("groups");
    if (DEMO) { useDemo(); renderGroups(); renderConfig(); renderPersona(); return; }
    var ok = await loadBots();
    if (!ok) return;
    await Promise.all([loadGroups(), loadConfig(), loadPersona()]);
  })();
})();
