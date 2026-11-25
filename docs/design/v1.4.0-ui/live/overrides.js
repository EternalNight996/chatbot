export const overrides = {

overviewHTML: function overviewHTML() {
  var M = liveMeta() || {};
  var online = BOTS.filter(function (b) { return b.status === 'online'; }).length;
  var bot0 = BOTS[0] || { id: '', name: '—', memory: 0 };
  var groups = WHITELIST.length;
  var pct = 0;
  var win = String(M.roleWindow || '').split('–');
  function mins(s) { var p = String(s || '').split(':'); return (Number(p[0]) || 0) * 60 + (Number(p[1]) || 0); }
  if (win.length === 2 && win[1] !== '24:00') {
    var a = mins(win[0]), b = mins(win[1]), n = new Date().getHours() * 60 + new Date().getMinutes();
    if (b > a) pct = Math.max(0, Math.min(100, Math.round((n - a) / (b - a) * 100)));
  } else if (win.length === 2) {
    var a2 = mins(win[0]), n2 = new Date().getHours() * 60 + new Date().getMinutes();
    pct = Math.max(0, Math.min(100, Math.round((n2 - a2) / (1440 - a2) * 100)));
  }
  var fleetRows = BOTS.map(function (b) {
    return '<tr data-href="/bot/' + b.id + '/chat" data-act="nav" style="cursor:pointer"><td><div class="bot-cell">' + avatar(b, 'm') + '<div><b>' + esc(b.name) + '</b><span>' + esc(b.role) + '</span></div></div></td>' +
      '<td>' + statusChip(b) + '</td><td class="duty-cell"><b>' + esc(b.duty) + '</b>' + esc(b.window) + '</td>' +
      '<td class="num">' + b.sessions + ' <span class="faint">/ ' + b.unread + ' 未读</span></td><td class="num">' + b.memory + '</td>' +
      '<td><span class="badge mono">' + esc(b.version) + '</span></td><td class="num"><span class="link">进入 ' + icon('right', 'sm') + '</span></td></tr>';
  }).join('');
  var risks = [];
  risks.push({ tone: M.gatewayReady ? 'ok' : 'bad', icon: 'server', title: M.gatewayReady ? '网关就绪' : '网关未确认', sub: M.gatewayReady ? ('OneBot ' + (M.driverUrl || '—') + ' · ' + (M.gatewayPid ? ('pid ' + M.gatewayPid) : '外部进程')) : '控制面与 OneBot 通道未确认，消息可能不触发', href: '/bot/' + bot0.id + '/bindings' });
  risks.push({ tone: 'info', icon: 'git', title: '当前生产 ' + (M.tag || '—'), sub: (M.version || '—') + ' · ' + String(M.commit || '').slice(0, 7), href: '/ops' });
  risks.push({ tone: 'warn', icon: 'users', title: '群白名单 ' + groups + ' 个', sub: '主动回复策略以绑定页为准 · 发消息前确认班次', href: '/bot/' + bot0.id + '/bindings' });
  return '<div class="page">' +
    pageHead('L1 · 全局层', '总览', '当前班次、在线状态、群白名单与版本一屏看完。所有数字来自控制面 ' + esc(location.host) + ' 的实时快照。', '<button class="btn sm" data-act="modal" data-kind="newbot">' + icon('plus', 'sm') + '新建机器人</button><button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button>') +
    '<section class="hero"><div class="hero-main"><div class="hero-top"><span class="eyebrow" style="margin:0"><span class="layer">L1</span><span>当前班次</span></span><span class="badge warn">交接倒计时 ' + esc(liveCountdown()) + '</span></div>' +
    '<h2>' + esc(M.roleName || '—') + '值守中 <span class="live"></span></h2><div class="hero-sub"><b>' + esc(M.roleLabel || '') + ' ' + esc(M.roleWindow || '') + '</b> · 覆盖 ' + groups + ' 个白名单群 · ' + esc(M.nextName || '—') + ' ' + (M.nextAt ? new Date(M.nextAt).toTimeString().slice(0, 5) : '—') + ' 接班</div>' +
    '<div class="shift-track">' + SHIFTS.map(function (s) {
      return '<div class="shift-seg ' + (s.state === 'active' ? 'active' : s.state === 'done' ? 'done' : '') + '"><span class="seg-name">' + esc(s.name) + ' ' + esc(String(s.window).replace(':00', '')) + '</span>' + (s.state === 'active' ? '<span class="seg-bar" style="width:' + pct + '%"></span>' : '') + '</div>';
    }).join('') + '</div>' +
    '<div class="hero-actions"><button class="btn primary sm" data-href="/duty" data-act="nav">' + icon('clock', 'sm') + '查看值班台</button><button class="btn sm" data-href="/bots" data-act="nav">' + icon('bot', 'sm') + '机器人矩阵</button><button class="btn sm ghost" data-href="/ops" data-act="nav">发版与回滚</button></div></div>' +
    '<div class="hero-kpis">' +
    '<div class="kpi"><div class="kpi-label">在线机器人</div><div class="kpi-val">' + online + '<small>/ ' + BOTS.length + '</small></div><div class="kpi-delta">' + (BOTS.length - online) + ' 个离线</div></div>' +
    '<div class="kpi"><div class="kpi-label">群白名单</div><div class="kpi-val">' + groups + '<small>个</small></div><div class="kpi-delta">主动回复按群策略</div></div>' +
    '<div class="kpi"><div class="kpi-label">记忆条目</div><div class="kpi-val">' + (M.facts || 0) + '<small>条</small></div><div class="kpi-delta">人物 + 群记忆</div></div>' +
    '<div class="kpi"><div class="kpi-label">网关</div><div class="kpi-val" style="font-size:20px">' + (M.gatewayReady ? '就绪' : '未就绪') + '</div><div class="kpi-delta ' + (M.gatewayReady ? '' : 'warn') + '">' + esc(M.driverUrl || '—') + '</div></div>' +
    '</div></section>' +
    '<div class="split" style="margin-bottom:12px"><section class="card"><div class="card-head"><h3>机器人矩阵</h3><span class="sub">按 L1 → L2 → L3 进入</span><span class="right"><span class="badge mono">' + BOTS.length + ' bots</span><a class="link" href="' + href('/bots') + '" data-href="/bots">全部 ' + icon('right', 'sm') + '</a></span></div><div class="table-wrap"><table class="table fleet-table"><thead><tr><th>机器人 / 角色</th><th>状态</th><th>班次</th><th class="num">会话 / 未读</th><th class="num">记忆</th><th>版本</th><th></th></tr></thead><tbody>' + (fleetRows || '<tr><td colspan="7"><div class="empty-line">还没有机器人。</div></td></tr>') + '</tbody></table></div></section>' +
    '<section class="card"><div class="card-head"><h3>运行检查</h3><span class="sub">按影响面排序</span></div><div class="risk-list">' + risks.map(function (x) { return '<div class="risk-item" data-href="' + x.href + '" data-act="nav" style="cursor:pointer"><div class="risk-ico ' + x.tone + '">' + icon(x.icon, 'sm') + '</div><div class="risk-main"><b>' + esc(x.title) + '</b><span>' + esc(x.sub) + '</span></div><div class="risk-time">' + icon('right', 'sm') + '</div></div>'; }).join('') + '</div></section></div>' +
    '<div class="split"><section class="card"><div class="card-head"><h3>实时动态</h3><span class="sub">最近 ' + ACTIVITY.length + ' 条事件</span><span class="right"><span class="badge ok"><span style="width:5px;height:5px;border-radius:50%;background:var(--ok)"></span>live</span></div><div class="feed">' + (ACTIVITY.slice(0, 8).map(function (e) { return '<div class="feed-row"><span class="feed-dot ' + e.dot + '"></span><div class="feed-main"><b>' + esc(e.type) + '</b> · ' + esc(e.text) + '</div><time class="feed-time">' + esc(e.time) + '</time></div>'; }).join('') || '<div class="empty-line" style="padding:20px">暂无事件。</div>') + '</div></section>' +
    '<section class="card"><div class="card-head"><h3>发版与回滚点</h3><span class="sub">' + esc(M.tag || '—') + '</span></div><div class="card-body"><div class="row" style="justify-content:space-between"><div><div class="faint" style="font-size:10px">当前</div><b class="mono" style="font-size:18px">' + esc(M.version || '—') + '</b></div><span class="badge ok">运行中</span></div><div class="hr"></div><div class="kv"><dt>生产 tag</dt><dd><span class="mono">' + esc(M.tag || '—') + '</span></dd><dt>提交</dt><dd><span class="mono">' + esc(String(M.commit || '').slice(0, 7)) + '</span></dd><dt>回滚点</dt><dd><span class="mono">' + esc((RELEASES[1] && RELEASES[1].tag) || '—') + '</span></dd><dt>备份</dt><dd>' + BACKUPS.length + ' 份可用</dd></div><div class="hr"></div><div class="row"><button class="btn sm" data-href="/ops" data-act="nav">全局运维</button></div></div></section></div></div>';
},

dutyHTML: function dutyHTML() {
  var M = liveMeta() || {};
  var bot0 = BOTS[0] || { id: '' };
  var idx = 0;
  SHIFTS.forEach(function (s, i) { if (s.state === 'active') idx = i; });
  var coverage = BOTS.map(function (b) {
    var segs = SHIFTS.map(function (s) {
      var cls = s.state === 'done' ? 'done' : (s.state === 'active' && b.status !== 'offline' ? 'active' : '');
      return '<div class="shift-seg ' + cls + '" style="height:18px" title="' + esc(s.name + ' ' + s.window) + '"></div>';
    }).join('');
    return '<tr><td><div class="bot-cell">' + avatar(b, 's') + '<div><b>' + esc(b.name) + '</b><span>' + esc(b.role) + '</span></div></div></td><td>' + statusChip(b) + '</td><td>' + esc(b.duty) + ' <span class="faint">' + esc(b.window) + '</span></td><td><div class="shift-track" style="margin:0;max-width:260px">' + segs + '</div></td><td class="num">' + (b.status === 'online' ? '在岗' : '离岗') + '</td><td><a class="link" href="' + href('/bot/' + b.id + '/shifts') + '" data-href="/bot/' + b.id + '/shifts">班次 ' + icon('right', 'sm') + '</a></td></tr>';
  }).join('');
  return '<div class="page">' + pageHead('L1 · 全局层', '值班台', '两班轮值、覆盖矩阵与最近切班。切班会发上线招呼并切换人设，属于需要二次确认的操作。', '<button class="btn sm" data-act="modal" data-kind="shift">' + icon('clock', 'sm') + '发起切班</button><button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button>') +
    '<div class="stats-strip"><div class="stat-cell"><span>当前班次</span><b>' + esc(M.roleLabel || '—') + '</b><small>' + esc(M.roleName || '') + '</small></div><div class="stat-cell"><span>在岗 / 应到</span><b>' + BOTS.filter(function (b) { return b.status === 'online'; }).length + ' <small>/ ' + BOTS.length + '</small></b></div><div class="stat-cell"><span>交接倒计时</span><b>' + esc(liveCountdown()) + '</b><small>' + esc(M.nextName || '') + ' 接班</small></div><div class="stat-cell"><span>最近切班</span><b style="font-size:14px">' + esc((SHIFT_LOG[0] && SHIFT_LOG[0].time) || '—') + '</b><small>' + esc((SHIFT_LOG[0] && SHIFT_LOG[0].text) || '') + '</small></div></div>' +
    '<section class="card" style="margin-bottom:12px"><div class="card-head"><h3>覆盖矩阵</h3><span class="sub">两班 × 机器人 · 当前 ' + esc(new Date().toTimeString().slice(0, 5)) + '</span><span class="right"><span class="badge ' + (M.gatewayReady ? 'ok' : 'bad') + '">' + (M.gatewayReady ? '网关就绪' : '网关未就绪') + '</span></span></div><div class="table-wrap"><table class="table"><thead><tr><th>机器人</th><th>状态</th><th>班次 / 窗口</th><th>覆盖（00–24）</th><th class="num">在岗</th><th></th></tr></thead><tbody>' + coverage + '</tbody></table></div></section>' +
    '<div class="split"><section class="card"><div class="card-head"><h3>交接队列</h3><span class="sub">' + esc(M.nextName || '下一班') + ' ' + (M.nextAt ? new Date(M.nextAt).toTimeString().slice(0, 5) : '—') + '</span></div><div class="card-body"><div class="timeline">' +
    [{ on: true, t: new Date().toTimeString().slice(0, 5), b: '当前 ' + (M.roleLabel || '') + ' · ' + (M.roleName || ''), d: '覆盖 ' + WHITELIST.length + ' 个白名单群' }, { on: false, t: M.nextAt ? new Date(M.nextAt).toTimeString().slice(0, 5) : '—', b: '切班：' + (M.roleName || '') + ' → ' + (M.nextName || ''), d: '发送上线招呼并切换人设' }, { on: false, t: '—', b: '白名单策略核对', d: '主动回复按群配置执行' }].map(function (x) { return '<div class="tl-row"><span class="tl-dot ' + (x.on ? 'on' : '') + '"></span><div class="tl-main"><b>' + esc(x.b) + '</b><div class="tl-time">' + esc(x.t) + ' · ' + esc(x.d) + '</div></div></div>'; }).join('') + '</div></div></section>' +
    '<section class="card"><div class="card-head"><h3>缺口与风险</h3><span class="sub">按影响排序</span></div><div class="risk-list"><div class="risk-item"><div class="risk-ico ' + (M.gatewayReady ? 'ok' : 'bad') + '">' + icon('server', 'sm') + '</div><div class="risk-main"><b>网关 ' + (M.gatewayReady ? '就绪' : '未确认') + '</b><span>OneBot ' + esc(M.driverUrl || '—') + ' · ' + (M.gatewayPid ? 'pid ' + M.gatewayPid : '进程待确认') + '</span></div><div class="risk-time">' + (M.gatewayReady ? 'OK' : 'P0') + '</div></div><div class="risk-item"><div class="risk-ico warn">' + icon('users', 'sm') + '</div><div class="risk-main"><b>白名单 ' + WHITELIST.length + ' 个群</b><span>移出后立即停止该群自动回复</span></div><div class="risk-time">L2</div></div><div class="risk-item"><div class="risk-ico info">' + icon('brain', 'sm') + '</div><div class="risk-main"><b>记忆 ' + (M.facts || 0) + ' 条</b><span>按会话实时抽取，冲突 ' + (M.conflicts || 0) + ' 条</span></div><div class="risk-time">OK</div></div></div></section></div></div>';
},

globalMemoryHTML: function globalMemoryHTML() {
  var M = liveMeta() || {};
  return '<div class="page">' + pageHead('L1 · 全局层', '记忆库', '跨角色看记忆覆盖、抽取运行与来源。单条记忆可以回到原始会话。', '<button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button>') +
    '<div class="stats-strip"><div class="stat-cell"><span>记忆条目</span><b>' + (M.facts || 0) + '</b><small>人物 + 群记忆</small></div><div class="stat-cell"><span>覆盖角色</span><b>' + PERSONAS.length + ' <small>/ ' + SHIFTS.length + '</small></b></div><div class="stat-cell"><span>待裁决冲突</span><b>' + (M.conflicts || 0) + '</b><small>' + ((M.conflicts || 0) ? '需处理' : '无') + '</small></div><div class="stat-cell"><span>最近抽取</span><b style="font-size:14px">' + esc((RUNS[0] && RUNS[0].time) || '—') + '</b><small>' + esc((RUNS[0] && RUNS[0].cost) || '') + '</small></div></div>' +
    '<div class="split"><section class="card"><div class="card-head"><h3>按机器人覆盖</h3><span class="sub">L2 入口</span></div><div class="table-wrap"><table class="table"><thead><tr><th>机器人</th><th class="num">条目</th><th>状态</th><th>最近抽取</th><th></th></tr></thead><tbody>' + BOTS.map(function (b) { return '<tr><td><b>' + esc(b.name) + '</b></td><td class="num">' + b.memory + '</td><td>' + statusChip(b) + '</td><td class="mono faint">' + esc((RUNS[0] && RUNS[0].time) || '—') + '</td><td><a class="link" href="' + href('/bot/' + b.id + '/memory') + '" data-href="/bot/' + b.id + '/memory">进入 ' + icon('right', 'sm') + '</a></td></tr>'; }).join('') + '</tbody></table></div></section>' +
    '<section class="card"><div class="card-head"><h3>冲突队列</h3><span class="sub">需要人工裁决</span><span class="right"><span class="badge ' + ((M.conflicts || 0) ? 'bad' : 'ok') + '">' + (M.conflicts || 0) + '</span></span></div><div class="card-body">' + ((M.conflicts || 0) ? '<div class="drawer-card"><b>存在待裁决冲突</b><div class="faint" style="margin-top:4px">进入单机器人记忆页处理。</div></div>' : '<div class="empty-line" style="padding:24px 6px">当前没有冲突。<br>新记忆写入后会在这里出现。</div>') + '<div class="hr"></div><div class="faint" style="font-size:10.5px">抽取失败不会写入；来源与置信度随条目保存。</div></div></section></div>' +
    '<section class="card" style="margin-top:12px"><div class="card-head"><h3>最近抽取运行</h3><span class="sub">memory_extract_runs · ' + RUNS.length + ' 条</span></div><div class="table-wrap"><table class="table"><thead><tr><th>Run</th><th>时间</th><th>范围</th><th class="num">新增</th><th class="num">冲突</th><th class="num">状态</th></tr></thead><tbody>' + (RUNS.map(function (r) { return '<tr><td class="mono">' + esc(r.id) + '</td><td class="mono">' + esc(r.time) + '</td><td>' + esc(r.scope) + '</td><td class="num">+' + r.add + '</td><td class="num">' + (r.conflict ? '<span class="badge bad">' + r.conflict + '</span>' : '0') + '</td><td class="num">' + esc(r.cost) + '</td></tr>'; }).join('') || '<tr><td colspan="6"><div class="empty-line">还没有抽取运行。</div></td></tr>') + '</tbody></table></div></section></div>';
},

globalOpsHTML: function globalOpsHTML() {
  var M = liveMeta() || {};
  return '<div class="page">' + pageHead('L1 · 全局层', '运维台', '版本、回滚点、备份与发版记录。发版 / 回滚必须先在弹层里预览影响面、输入确认词。', '<button class="btn sm danger" data-act="modal" data-kind="release">' + icon('git', 'sm') + '发版 / 回滚</button><button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button>') +
    '<div class="stats-strip"><div class="stat-cell"><span>当前稳定版</span><b>' + esc(M.version || '—') + '</b><small>' + esc(M.tag || '') + '</small></div><div class="stat-cell"><span>备份</span><b>' + BACKUPS.length + '</b><small>份可用</small></div><div class="stat-cell"><span>回滚点</span><b style="font-size:13px">' + esc((RELEASES[1] && RELEASES[1].tag) || '—') + '</b><small>' + esc((RELEASES[1] && RELEASES[1].at) || '') + '</small></div><div class="stat-cell"><span>网关</span><b style="font-size:14px">' + (M.gatewayReady ? '就绪' : '未就绪') + '</b><small>' + esc(M.driverUrl || '—') + '</small></div></div>' +
    '<div class="split"><section class="card"><div class="card-head"><h3>机器人版本分布</h3><span class="sub">' + BOTS.length + ' 个机器人</span></div><div class="table-wrap"><table class="table"><thead><tr><th>机器人</th><th>版本</th><th>状态</th><th>班次</th><th></th></tr></thead><tbody>' + BOTS.map(function (b) { return '<tr><td><b>' + esc(b.name) + '</b></td><td><span class="badge mono">' + esc(b.version) + '</span></td><td>' + statusChip(b) + '</td><td>' + esc(b.duty) + '</td><td><a class="link" href="' + href('/bot/' + b.id + '/ops') + '" data-href="/bot/' + b.id + '/ops">运维 ' + icon('right', 'sm') + '</a></td></tr>'; }).join('') + '</tbody></table></div></section>' +
    '<section class="card"><div class="card-head"><h3>发版</h3><span class="sub">tag + 确认词</span></div><div class="card-body"><div class="kv"><dt>生产 tag</dt><dd class="mono">' + esc(M.tag || '—') + '</dd><dt>提交</dt><dd class="mono">' + esc(String(M.commit || '').slice(0, 7)) + '</dd><dt>备份</dt><dd>' + BACKUPS.length + ' 份</dd><dt>窗口</dt><dd>02:00–04:00（窗口外需勾选强制）</dd></div><div class="hr"></div><button class="btn primary block" data-act="modal" data-kind="release">' + icon('play', 'sm') + '预览并确认发版</button><div class="faint" style="font-size:10px;margin-top:6px;text-align:center">预览不等于执行；确认词为 RELEASE &lt;tag&gt;</div></div></section></div>' +
    '<div class="split-even" style="margin-top:12px"><section class="card"><div class="card-head"><h3>备份</h3><span class="sub">最近 ' + Math.min(BACKUPS.length, 6) + ' 次</span><span class="right"><button class="btn sm" data-act="modal" data-kind="backup">立即备份</button></span></div><div class="table-wrap"><table class="table"><thead><tr><th>ID</th><th>时间</th><th>大小</th><th>类型</th></tr></thead><tbody>' + (BACKUPS.map(function (b) { return '<tr><td class="mono">' + esc(b.id) + '</td><td class="mono">' + esc(b.time) + '</td><td class="num">' + esc(b.size) + '</td><td>' + esc(b.note) + '</td></tr>'; }).join('') || '<tr><td colspan="4"><div class="empty-line">暂无备份。</div></td></tr>') + '</tbody></table></div></section><section class="card"><div class="card-head"><h3>最近部署</h3><span class="sub">promote-*-report.json</span></div><div class="table-wrap"><table class="table"><thead><tr><th>版本</th><th>时间</th><th>结果</th></tr></thead><tbody>' + (DEPLOYMENTS.map(function (d) { return '<tr><td class="mono">' + esc(d.tag) + '</td><td class="mono">' + esc(d.at) + '</td><td><span class="badge ' + (d.state === '成功' ? 'ok' : 'warn') + '">' + esc(d.state) + '</span></td></tr>'; }).join('') || '<tr><td colspan="3"><div class="empty-line">暂无部署记录。</div></td></tr>') + '</tbody></table></div></section></div></div>';
},

systemHTML: function systemHTML() {
  var M = liveMeta() || {};
  var ports = (L.summary && L.summary.ports) || [];
  return '<div class="page">' + pageHead('L1 · 全局层', '系统与日志', '控制面、网关、端口与运行日志。这里是只读观测面，不提供发版操作。', '<button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button>') +
    '<div class="stats-strip"><div class="stat-cell"><span>控制面</span><b style="font-size:14px">' + esc(location.host) + '</b><small>在线</small></div><div class="stat-cell"><span>网关</span><b style="font-size:14px">' + (M.gatewayReady ? '就绪' : '未就绪') + '</b><small>' + esc(M.driverUrl || '—') + '</small></div><div class="stat-cell"><span>数据库</span><b style="font-size:14px">' + esc(String(M.dbMb || 0)) + ' MB</b><small>SQLite</small></div><div class="stat-cell"><span>版本</span><b style="font-size:14px">' + esc(M.version || '—') + '</b><small>' + esc(M.tag || '') + '</small></div></div>' +
    '<section class="card" style="margin-bottom:12px"><div class="card-head"><h3>运行日志</h3><span class="sub">最近 ' + LOGS.length + ' 行</span><span class="right"><div class="filterbar" style="margin:0"><button class="chip ' + (state.logLevel === 'all' ? 'on' : '') + '" data-act="log-level" data-v="all">全部</button><button class="chip ' + (state.logLevel === 'info' ? 'on' : '') + '" data-act="log-level" data-v="info">info</button><button class="chip ' + (state.logLevel === 'warn' ? 'on' : '') + '" data-act="log-level" data-v="warn">warn</button><button class="chip ' + (state.logLevel === 'error' ? 'on' : '') + '" data-act="log-level" data-v="error">error</button></div></span></div><div id="logsWrap">' + logsTable() + '</div></section>' +
    '<div class="split-even"><section class="card"><div class="card-head"><h3>端口</h3><span class="sub">本机回环</span></div><div class="card-body"><div class="port-grid">' + (ports.length ? ports.map(function (p) { return '<div class="port"><b>' + esc(String(p.port)) + '</b><span>' + esc(p.name) + (p.open ? '' : ' · 关') + '</span></div>'; }).join('') : '<div class="port"><b>' + esc(location.port || '—') + '</b><span>控制面</span></div>') + '</div><div class="hr"></div><div class="kv"><dt>桌面壳</dt><dd>Tauri · 127.0.0.1</dd><dt>网关 pid</dt><dd class="mono">' + esc(String(M.gatewayPid || '—')) + '</dd><dt>防撤回档案</dt><dd>' + (M.antirevoke || 0) + ' 条</dd></div></div></section>' +
    '<section class="card"><div class="card-head"><h3>最近错误</h3><span class="sub">level=error</span></div><div class="table-wrap"><table class="table"><thead><tr><th>时间</th><th>来源</th><th>消息</th></tr></thead><tbody>' + (LOGS.filter(function (l) { return l.level === 'error'; }).slice(0, 8).map(function (l) { return '<tr><td class="mono faint">' + esc(l.time) + '</td><td class="mono faint">' + esc(l.src) + '</td><td><div class="log-msg">' + esc(l.msg) + '</div></td></tr>'; }).join('') || '<tr><td colspan="3"><div class="empty-line">最近没有 error 日志。</div></td></tr>') + '</tbody></table></div></section></div></div>';
},

shiftsHTML: function shiftsHTML(bot) {
  var M = liveMeta() || {};
  return '<div class="page">' + pageHead('L3 · 内容层', '班次与交接', esc(bot.name) + ' 的两班时间线、值班职责与最近切班。切班会通知白名单群并切换人设。', '<button class="btn sm" data-act="modal" data-kind="shift">' + icon('clock', 'sm') + '发起切班</button><button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button>') +
    '<section class="card duty-hero"><div class="duty-now"><div class="eyebrow" style="margin-bottom:2px"><span class="layer">L3 · 内容层</span><span>' + esc(bot.name) + '</span></div><div class="duty-kicker">当前班次 · ' + esc(M.roleLabel || '—') + '</div><h2>' + esc(M.roleName || '—') + '值守中 <span class="badge warn">剩 ' + esc(liveCountdown()) + '</span></h2><p>' + esc(M.roleWindow || '—') + ' · ' + esc(M.nextName || '') + ' 接班 · 覆盖 ' + WHITELIST.length + ' 个白名单群</p><div class="duty-grid"><div class="duty-cell2"><span>下一班</span><b>' + esc(M.nextName || '—') + ' · ' + (M.nextAt ? new Date(M.nextAt).toTimeString().slice(0, 5) : '—') + '</b></div><div class="duty-cell2"><span>交接方式</span><b>上线招呼 + 人设切换</b></div><div class="duty-cell2"><span>网关</span><b>' + (M.gatewayReady ? '就绪' : '未就绪') + '</b></div><div class="duty-cell2"><span>最近切换</span><b>' + esc((SHIFT_LOG[0] && SHIFT_LOG[0].time) || '—') + ' ' + esc((SHIFT_LOG[0] && SHIFT_LOG[0].text) || '') + '</b></div></div></div>' +
    '<div><div class="shift-line">' + SHIFTS.map(function (s) { return '<div class="shift-card ' + (s.state === 'active' ? 'active' : s.state === 'next' ? 'next' : '') + '"><span class="sc-state">' + esc(s.stateLabel) + '</span><div class="sc-time">' + esc(s.window) + '</div><b>' + esc(s.name) + '</b><span>' + esc(s.duty) + '</span><span class="faint">' + esc(s.persona) + '</span></div>'; }).join('') + '</div><div class="card-body" style="border-top:1px solid var(--line)"><div class="row"><span class="badge ok">' + icon('shield', 'sm') + '值班保护开启</span><span class="badge">上线招呼 · ' + WHITELIST.length + ' 个白名单群</span><span class="badge">切班需二次确认</span><span class="spacer"></span><span class="faint" style="font-size:10px">时区 Asia/Shanghai</span></div></div></div></section>' +
    '<div class="split"><section class="card"><div class="card-head"><h3>两班职责</h3><span class="sub">时间 · 职责 · 人设</span></div><div class="table-wrap"><table class="table"><thead><tr><th>班次</th><th>时间</th><th>职责</th><th>人设</th><th>状态</th></tr></thead><tbody>' + SHIFTS.map(function (s) { return '<tr><td><b>' + esc(s.name) + '</b></td><td class="mono">' + esc(s.window) + '</td><td>' + esc(s.duty) + '</td><td>' + esc(s.persona) + '</td><td><span class="badge ' + (s.state === 'active' ? 'ok' : s.state === 'next' ? 'warn' : '') + '">' + esc(s.stateLabel) + '</span></td></tr>'; }).join('') + '</tbody></table></div></section>' +
    '<section class="card"><div class="card-head"><h3>群公告（只读）</h3><span class="sub">' + WHITELIST.length + ' 个白名单群</span></div><div class="card-body"><div class="notice">' + (M.notice ? esc(M.notice).replace(/\n/g, '<br>') : '控制面暂未读回群公告。') + '</div><div class="faint" style="font-size:10px;margin-top:8px">只读展示；修改公告需要群管理权限。</div></div></section></div>' +
    '<div class="split-even" style="margin-top:12px"><section class="card"><div class="card-head"><h3>最近切班</h3><span class="sub">role.switch</span></div><div class="card-body"><div class="timeline">' + (SHIFT_LOG.map(function (l, i) { return '<div class="tl-row"><span class="tl-dot ' + (i === 0 ? 'on' : '') + '"></span><div class="tl-main"><b>' + esc(l.text) + '</b><div class="tl-time">' + esc(l.time) + ' · ' + esc(l.by) + '</div></div></div>'; }).join('') || '<div class="empty-line">暂无切班记录。</div>') + '</div></div></section><section class="card"><div class="card-head"><h3>人设字数</h3><span class="sub">按班次</span></div><div class="card-body"><div class="kv">' + SHIFTS.map(function (s) { var p = PERSONAS.filter(function (x) { return x.name.indexOf(s.name) === 0; })[0]; return '<dt>' + esc(s.name) + '</dt><dd>' + (p ? p.chars + ' 字符' : '—') + '</dd>'; }).join('') + '</div></div></section></div></div>';
},

memoryHTML: function memoryHTML(bot) {
  var M = liveMeta() || {};
  return '<div class="page">' + pageHead('L3 · 内容层', '记忆库', esc(bot.name) + ' 的事实、来源与抽取运行。每条记忆都能回到原始消息。', '<button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button>') +
    '<div class="stats-strip"><div class="stat-cell"><span>记忆条目</span><b>' + (M.facts || 0) + '</b><small>人物 + 群记忆</small></div><div class="stat-cell"><span>覆盖人物</span><b>' + MEMBERS.length + '</b><small>有记忆的人</small></div><div class="stat-cell"><span>待裁决冲突</span><b>' + (M.conflicts || 0) + '</b><small>' + ((M.conflicts || 0) ? '需处理' : '无') + '</small></div><div class="stat-cell"><span>最近抽取</span><b style="font-size:14px">' + esc((RUNS[0] && RUNS[0].time) || '—') + '</b><small>' + esc((RUNS[0] && RUNS[0].cost) || '') + '</small></div></div>' +
    '<div class="toolbar"><div class="searchline" style="width:240px">' + icon('search', 'sm') + '<input id="factSearch" data-filter="facts" placeholder="搜索人物 / 谓词 / 事实" value="' + esc(state.factQuery) + '" aria-label="搜索记忆"></div><button class="chip ' + (state.factKind === 'all' ? 'on' : '') + '" data-act="fact-filter" data-v="all">全部</button><button class="chip ' + (state.factKind === '人物' ? 'on' : '') + '" data-act="fact-filter" data-v="人物">人物</button><button class="chip ' + (state.factKind === '群记忆' ? 'on' : '') + '" data-act="fact-filter" data-v="群记忆">群记忆</button><span class="spacer"></span><span class="faint" style="font-size:10px">点击任意条目打开 L4 来源抽屉</span></div>' +
    '<div class="split"><section class="card"><div class="card-head"><h3>事实条目</h3><span class="sub">按最近更新</span><span class="right"><span class="badge mono" id="factCount">' + factFiltered().length + ' / ' + FACTS.length + '</span></span></div><div id="factList">' + factsListHTML() + '</div></section>' +
    '<div class="stack"><section class="card"><div class="card-head"><h3>冲突队列</h3><span class="sub">需要裁决</span></div><div class="card-body">' + ((M.conflicts || 0) ? '<div class="drawer-card"><b>存在待裁决冲突</b><div class="faint" style="margin-top:4px">在来源抽屉里核对后处理。</div></div>' : '<div class="empty-line" style="padding:22px 6px">暂无冲突。<br>新记忆写入后会在这里出现。</div>') + '</div></section>' +
    '<section class="card"><div class="card-head"><h3>最近抽取</h3><span class="sub">' + RUNS.length + ' runs</span></div><div class="card-body" style="padding-top:6px;padding-bottom:6px">' + (RUNS.slice(0, 4).map(function (r) { return '<div class="version-row"><span class="mono faint" style="width:56px">' + esc(r.id) + '</span><div style="flex:1;min-width:0"><b style="font-size:11px;font-weight:550">' + esc(r.scope) + '</b><div class="faint" style="font-size:9.5px">+' + r.add + ' 新增 · ' + esc(r.cost) + '</div></div></div>'; }).join('') || '<div class="empty-line" style="padding:18px">还没有抽取运行。</div>') + '</div></section></div></div></div>';
},

personaHTML: function personaHTML(bot) {
  var p = PERSONAS.filter(function (x) { return x.state === 'active'; })[0] || PERSONAS[0] || { id: '—', name: '—', text: '', chars: 0, at: '—', by: '—', note: '' };
  return '<div class="page">' + pageHead('L3 · 内容层', '人设', '人设决定语气、边界与升级路径。发布前显示字符数；发布动作需要二次确认。', '<button class="btn sm primary" data-act="modal" data-kind="persona">' + icon('play', 'sm') + '发布人设</button>') +
    '<div class="persona-layout"><section class="card persona-editor"><div class="card-head"><h3>当前人设 · ' + esc(p.id) + '</h3><span class="sub">' + esc(bot.name) + ' / ' + esc(p.name) + '</span><span class="right"><span class="badge ok">生效中</span></span></div><div class="card-body" style="flex:1;display:flex;flex-direction:column;gap:10px">' +
    '<div class="grid g2"><label><span class="faint" style="font-size:10px">人设名称</span><input class="input" id="personaName" value="' + esc(p.name) + '" style="width:100%;margin-top:4px"></label><label><span class="faint" style="font-size:10px">角色</span><input class="input mono" value="' + esc(p.id) + '" readonly style="width:100%;margin-top:4px"></label></div>' +
    '<div style="flex:1"><div class="row" style="margin-bottom:4px"><span class="faint" style="font-size:10px">人设正文</span><span class="spacer"></span><span class="faint mono" id="personaCount">' + fmtNum(p.chars) + ' 字符</span></div><textarea class="input" id="personaText" data-persona data-role="' + esc(p.id) + '" style="width:100%;min-height:300px">' + esc(p.text || '') + '</textarea></div>' +
    '<div class="row"><span class="badge">' + esc(p.note || '') + '</span><span class="badge">最近更新 ' + esc(p.at) + '</span><span class="spacer"></span><button class="btn sm primary" data-act="modal" data-kind="persona">发布</button></div></div></section>' +
    '<div class="stack"><section class="card"><div class="card-head"><h3>两班人设</h3><span class="sub">当前班次高亮</span></div><div class="card-body" style="padding-top:5px;padding-bottom:5px">' + PERSONAS.map(function (p2) { return '<div class="version-row"><span class="vtag ' + (p2.state === 'active' ? 'active' : '') + '">' + esc(p2.id) + '</span><div style="flex:1;min-width:0"><b style="font-size:11.5px;display:block">' + esc(p2.name) + '</b><span class="faint" style="font-size:9.5px">' + esc(p2.at) + ' · ' + esc(p2.by) + ' · ' + fmtNum(p2.chars) + ' 字符</span></div>' + (p2.state === 'active' ? '<span class="badge ok">生效</span>' : '') + '</div>'; }).join('') + '</div></section>' +
    '<section class="card"><div class="card-head"><h3>硬约束</h3><span class="sub">发布前检查</span></div><div class="card-body"><div class="pf-row"><span class="ok">' + icon('check', 'sm') + '</span><span>不超过 4,000 字符</span><span class="spacer"></span><span class="badge mono">' + fmtNum(p.chars) + '</span></div><div class="pf-row"><span class="ok">' + icon('check', 'sm') + '</span><span>当前班次唯一生效</span><span class="spacer"></span><span class="badge ok">已校验</span></div><div class="hr"></div><div class="faint" style="font-size:10.5px;line-height:1.7">发布后写入 personas 表，下一轮回复立即生效。<br>改动会保留原有换行与标点，不做二次改写。</div></div></section>' +
    '<section class="card"><div class="card-head"><h3>使用位置</h3><span class="sub">L3 会话</span></div><div class="card-body"><div class="kv"><dt>值班班次</dt><dd>' + esc(liveMeta().roleLabel || '—') + ' · ' + esc(liveMeta().roleName || '') + '</dd><dt>绑定机器人</dt><dd>' + esc(bot.name) + '</dd></div><a class="link" style="margin-top:8px" href="' + href('/bot/' + bot.id + '/chat') + '" data-href="/bot/' + bot.id + '/chat">打开会话验证 ' + icon('right', 'sm') + '</a></div></section></div></div></div>';
},

bindingsHTML: function bindingsHTML(bot) {
  var M = liveMeta() || {};
  return '<div class="page">' + pageHead('L3 · 配置层', '绑定与网关', '账号、模型与群白名单。白名单直接决定哪些群会触发自动回复。', '<button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button>') +
    '<div class="bind-grid"><section class="card bind-card"><div class="bind-head"><div class="bind-ico">' + icon('server', 'sm') + '</div><div style="flex:1"><b>网关连接</b><span>Gateway · QQ</span></div><span class="badge ' + (M.gatewayReady ? 'ok' : 'bad') + '">' + (M.gatewayReady ? '已连接' : '未就绪') + '</span></div><div class="kv"><dt>地址</dt><dd class="mono">' + esc(M.driverUrl || '—') + '</dd><dt>运行</dt><dd>' + (M.gatewayRunning ? '是' : '否') + '</dd><dt>进程</dt><dd class="mono">' + esc(String(M.gatewayPid || '—')) + '</dd><dt>控制面</dt><dd class="mono">' + esc(location.host) + '</dd></div></section>' +
    '<section class="card bind-card"><div class="bind-head"><div class="bind-ico">' + icon('user', 'sm') + '</div><div style="flex:1"><b>账号绑定</b><span>QQ 机器人</span></div><span class="badge ' + (bot.bound ? 'ok' : 'warn') + '">' + (bot.bound ? '已绑定' : '未绑定') + '</span></div><div class="kv"><dt>账号</dt><dd class="mono">' + esc(bot.account) + '</dd><dt>昵称</dt><dd>' + esc(bot.name) + '</dd><dt>协议</dt><dd>' + esc(bot.protocol || '—') + '</dd>' + (bot.mode === 'official' ? ('<dt>AppID</dt><dd class="mono">' + esc(bot.appId || '—') + '</dd><dt>AppSecret</dt><dd>' + (bot.hasSecret ? '已保存' : '未配置') + '</dd>') : ('<dt>端点</dt><dd class="mono">' + esc(bot.endpoint || M.driverUrl || '—') + '</dd><dt>QQ 号</dt><dd class="mono">' + esc(bot.selfId || bot.account) + '</dd>')) + '<dt>班次</dt><dd>' + esc(bot.duty) + ' ' + esc(bot.window) + '</dd><dt>人设版本</dt><dd class="mono">' + esc(bot.personaV) + '</dd></div></section>' +
    '<section class="card bind-card"><div class="bind-head"><div class="bind-ico">' + icon('command', 'sm') + '</div><div style="flex:1"><b>模型路由</b><span>按会话</span></div><span class="badge accent">' + esc(bot.model) + '</span></div><div class="kv"><dt>默认模型</dt><dd class="mono">' + esc(bot.model) + '</dd><dt>知识记忆</dt><dd>' + bot.memory + ' 条</dd><dt>会话</dt><dd>' + bot.sessions + ' 个</dd><dt>版本</dt><dd class="mono">' + esc(bot.version) + '</dd></div></section>' +
    '<section class="card bind-card"><div class="bind-head"><div class="bind-ico">' + icon('shield', 'sm') + '</div><div style="flex:1"><b>群白名单</b><span>自动回复只在这些群生效</span></div><span class="badge warn">' + WHITELIST.length + ' 个</span></div><div class="kv"><dt>默认策略</dt><dd>被 @ 才回复</dd><dt>主动回复</dt><dd>按群配置</dd><dt>越权保护</dt><dd>开启</dd><dt>移出生效</dt><dd>立即</dd></div></section></div>' +
    '<section class="card" style="margin-top:12px"><div class="card-head"><h3>白名单群</h3><span class="sub">配置来自 bot.config.groups</span></div><div class="table-wrap"><table class="table"><thead><tr><th>群</th><th>群号</th><th>策略</th><th>状态</th></tr></thead><tbody>' + (WHITELIST.map(function (g) { return '<tr><td><div class="bot-cell"><span class="wl-avatar">群</span><div><b>' + esc(g.name) + '</b><span>自动回复白名单</span></div></div></td><td class="mono">' + esc(g.account) + '</td><td><span class="badge">' + esc(g.policy) + '</span></td><td><span class="badge ok">' + esc(g.state) + '</span></td></tr>'; }).join('') || '<tr><td colspan="4"><div class="empty-line">还没有白名单群。</div></td></tr>') + '</tbody></table></div></section>' +
    '<div class="split-even" style="margin-top:12px"><section class="card"><div class="card-head"><h3>连接检查</h3><span class="sub">实时</span></div><div class="card-body"><div class="pf-row"><span class="ok">' + icon('check', 'sm') + '</span><span>控制面 ' + esc(location.host) + ' 可达</span><span class="spacer"></span><span class="mono faint">本页正在使用</span></div><div class="pf-row"><span class="' + (M.gatewayReady ? 'ok' : 'warn') + '">' + icon(M.gatewayReady ? 'check' : 'alert', 'sm') + '</span><span>OneBot ' + esc(M.driverUrl || '—') + ' ' + (M.gatewayReady ? '就绪' : '未确认') + '</span><span class="spacer"></span><span class="mono faint">' + (M.gatewayReady ? 'ok' : 'probe') + '</span></div><div class="pf-row"><span class="ok">' + icon('check', 'sm') + '</span><span>账号 ' + esc(bot.account) + '</span><span class="spacer"></span><span class="badge ' + (bot.bound ? 'ok' : 'warn') + '">' + (bot.bound ? '已绑定' : '未绑定') + '</span></div></div></section>' +
    '<section class="card"><div class="card-head"><h3>接入要求</h3><span class="sub">只读</span></div><div class="card-body" style="font-size:11.5px;line-height:1.9;color:var(--text-2)"><div>1. 控制面只监听 <span class="mono">' + esc(location.host) + '</span>，不对外暴露。</div><div>2. 网关使用本机回环，不需要额外放行端口。</div><div>3. 群白名单变更写入审计；移出立即生效。</div><div>4. 机器人不会主动私聊非白名单用户。</div></div></section></div></div>';
},

opsHTML: function opsHTML(bot) {
  var M = liveMeta() || {};
  return '<div class="page">' + pageHead('L3 · 运维层', '发版与回滚', esc(bot.name) + ' 的版本、运行状态与备份。发版和回滚会短暂中断会话，必须先看影响面再输入确认词。', '<button class="btn sm danger" data-act="modal" data-kind="release">' + icon('git', 'sm') + '发版 / 回滚</button>') +
    '<section class="card release-hero"><div class="release-main"><div class="eyebrow" style="margin-bottom:2px"><span class="layer">L3 · 运维层</span><span>' + esc(bot.name) + '</span></div><div class="faint" style="font-size:10.5px">当前生产</div><div class="release-ver"><b>v' + esc(M.version || '—') + '</b><span class="badge ok">运行中</span></div><div class="release-meta"><span class="mono">' + esc(M.tag || '—') + '</span><span>·</span><span class="mono">' + esc(String(M.commit || '').slice(0, 7)) + '</span><span>·</span><span>网关 ' + (M.gatewayReady ? '就绪' : '未就绪') + '</span></div><div class="release-actions"><button class="btn primary sm" data-act="modal" data-kind="release">' + icon('play', 'sm') + '发版 / 回滚</button><button class="btn sm" data-act="retry">' + icon('refresh', 'sm') + '刷新</button></div><div class="warn-box" style="margin-top:12px">' + icon('alert', 'sm') + '<span>发版会备份 DB/config、替换生产并跑 smoke；失败自动回滚。</span></div></div>' +
    '<div class="release-side"><div class="rside-row"><span>生产 tag</span><b class="mono">' + esc(M.tag || '—') + '</b></div><div class="rside-row"><span>版本</span><b class="mono">' + esc(M.version || '—') + '</b></div><div class="rside-row"><span>回滚点</span><b class="mono">' + esc((RELEASES[1] && RELEASES[1].tag) || '—') + '</b></div><div class="rside-row"><span>备份</span><b>' + BACKUPS.length + ' 份</b></div><div class="rside-row"><span>会话</span><b>' + bot.sessions + ' 个</b></div><div class="rside-row"><span>白名单群</span><b>' + WHITELIST.length + ' 个</b></div></div></section>' +
    '<div class="split"><section class="card"><div class="card-head"><h3>运行状态</h3><span class="sub">版本 / 网关 / DB</span></div><div class="card-body"><div class="kv"><dt>控制面</dt><dd><span class="badge ok">200 OK</span> · ' + esc(location.host) + '</dd><dt>网关</dt><dd><span class="badge ' + (M.gatewayReady ? 'ok' : 'bad') + '">' + (M.gatewayReady ? '就绪' : '未就绪') + '</span> · pid ' + esc(String(M.gatewayPid || '—')) + '</dd><dt>数据库</dt><dd>SQLite · ' + esc(String(M.dbMb || 0)) + ' MB</dd><dt>记忆</dt><dd>' + (M.facts || 0) + ' 条</dd><dt>防撤回</dt><dd>' + (M.antirevoke || 0) + ' 条</dd></div><div class="hr"></div><div class="port-grid">' + ((L.summary && L.summary.ports && L.summary.ports.length) ? L.summary.ports.map(function (p) { return '<div class="port"><b>' + esc(String(p.port)) + '</b><span>' + esc(p.name) + '</span></div>'; }).join('') : '<div class="port"><b>' + esc(location.port || '—') + '</b><span>控制面</span></div>') + '<div class="port"><b>' + esc(String(M.gatewayPid || '—')) + '</b><span>网关 pid</span></div></div></div></section>' +
    '<section class="card"><div class="card-head"><h3>备份</h3><span class="sub">最近 ' + Math.min(BACKUPS.length, 4) + ' 份</span></div><div class="table-wrap"><table class="table"><thead><tr><th>ID</th><th>时间</th><th>大小</th></tr></thead><tbody>' + (BACKUPS.slice(0, 4).map(function (b) { return '<tr><td class="mono">' + esc(b.id) + '</td><td class="mono">' + esc(b.time) + '</td><td class="num">' + esc(b.size) + '</td></tr>'; }).join('') || '<tr><td colspan="3"><div class="empty-line">暂无备份。</div></td></tr>') + '</tbody></table></div></section></div></div>';
},

botCardHTML: function botCardHTML(b) {
  var s = statusOf(b);
  return '<article class="card bot-card" data-href="/bot/' + b.id + '/chat" data-act="nav" tabindex="0" role="link" aria-label="进入 ' + esc(b.name) + '">' +
    '<div class="bc-head">' + avatar(b, 'l') + '<div style="flex:1;min-width:0"><div class="bc-name">' + esc(b.name) + statusChip(b) + '</div><div class="bc-role">' + esc(b.role) + ' · ' + esc(b.platform) + '</div></div><span class="badge mono">' + esc(b.version) + '</span></div>' +
    '<div class="bc-body"><div class="bc-stat"><b>' + b.groups + '</b><span>白名单群</span></div><div class="bc-stat"><b>' + b.sessions + '</b><span>会话</span></div><div class="bc-stat"><b>' + b.memory + '</b><span>记忆</span></div><div class="bc-stat"><b>' + esc(b.personaV) + '</b><span>人设</span></div></div>' +
    '<div class="bc-foot"><span>' + esc(b.duty) + ' · ' + esc(b.window) + '</span><span class="faint">·</span><span>网关 ' + esc(b.latency ? '在线' : '未确认') + '</span><span class="link">进入 ' + icon('right', 'sm') + '</span></div></article>';
},

botScopeHTML: function botScopeHTML(bot, r) {
  return '<div class="botscope">' +
    '<div class="bot-head">' + avatar(bot, 'l') +
    '<div class="bot-head-main"><div class="bot-title"><h2>' + esc(bot.name) + '</h2>' + statusChip(bot) + '<span class="badge mono">' + esc(bot.version) + '</span></div>' +
    '<div class="bot-sub"><span>' + esc(bot.role) + '</span><span class="dot-sep"></span><span>' + esc(bot.platform) + ' · ' + esc(bot.account) + '</span><span class="dot-sep"></span><span>' + esc(bot.duty) + ' ' + esc(bot.window) + '</span><span class="dot-sep"></span><span>' + esc(bot.note) + '</span></div></div>' +
    '<div class="bot-head-actions"><button class="btn sm" data-act="toggle-work">' + icon('pause', 'sm') + (bot.status === 'online' ? '暂停接待' : '恢复接待') + '</button><button class="btn sm primary" data-href="/bot/' + bot.id + '/chat" data-act="nav">' + icon('chat', 'sm') + '打开会话</button><button class="icon-btn" data-act="drawer" data-kind="audit" title="审计" aria-label="审计">' + icon('history', 'sm') + '</button></div></div>' +
    '<nav class="subnav" aria-label="机器人内导航（L2）">' + BOT_NAV.map(function (n) {
      var active = (r.name === n.id);
      var cnt = n.id === 'chat' ? sessionsOf(bot.id).length : null;
      return '<a class="subtab' + (active ? ' active' : '') + '" href="' + href('/bot/' + bot.id + '/' + n.id) + '" data-href="/bot/' + bot.id + '/' + n.id + '"' + (active ? ' aria-current="page"' : '') + '>' + icon(n.icon, 'sm') + esc(n.label) + (cnt != null ? '<span class="cnt">' + cnt + '</span>' : '') + '</a>';
    }).join('') + '<span class="subnav-right"><span class="badge mono">' + PAGE_LAYERS[r.name] + '</span></span></nav></div>';
},

chatHTML: function chatHTML(bot, conv) {
  var sessions = sessionsOf(bot.id);
  var M = liveMeta() || {};
  if (!bot.bound || !sessions.length) {
    return '<div class="chat-page"><div class="session-pane"><div class="session-head"><div class="session-title"><b>会话</b><span class="n">0</span></div></div><div class="session-list"></div></div><div class="thread"><div class="thread-head"><div class="thread-head-main"><div class="thread-name">还没有会话</div><div class="thread-sub">绑定网关并产生消息后出现</div></div></div><div class="chat-empty">' + statePanel({ tone: 'accent', icon: 'chat', title: '这个机器人还没有会话', desc: '确认 QQ 已登录、网关就绪，并且群在白名单里。', actions: '<button class="btn primary" data-href="/bot/' + bot.id + '/bindings" data-act="nav">检查绑定</button><button class="btn" data-act="retry">刷新</button>' }) + '</div></div></div>';
  }
  if (!conv) conv = sessions[0];
  return '<div class="chat-page"><aside class="session-pane" aria-label="会话列表（L3）"><div class="session-head"><div class="session-title"><b>会话</b><span class="n">' + sessions.length + '</span><span class="spacer"></span><span class="badge mono">' + esc(bot.name) + '</span></div><div class="searchline">' + icon('search', 'sm') + '<input id="sessionSearch" data-filter="sessions" placeholder="搜索会话 / 群号" value="' + esc(state.sessionQuery) + '" aria-label="搜索会话"></div><div class="session-filters"><button class="chip ' + (state.sessionFilter === 'all' ? 'on' : '') + '" data-act="session-filter" data-v="all">全部</button><button class="chip ' + (state.sessionFilter === 'group' ? 'on' : '') + '" data-act="session-filter" data-v="group">群</button><button class="chip ' + (state.sessionFilter === 'dm' ? 'on' : '') + '" data-act="session-filter" data-v="dm">私聊</button></div></div><div class="session-list" id="sessionListInner">' + sessionListInner(bot, conv) + '</div></aside>' +
    '<section class="thread" aria-label="消息流（L3）"><header class="thread-head"><div class="thread-head-main"><div class="thread-name">' + esc(conv.name) + '<span class="badge">' + esc(conv.platform) + '</span><span class="badge mono">' + conv.events + ' events</span></div><div class="thread-sub"><span>' + (conv.kind === 'group' ? '群号' : '账号') + ' ' + esc(conv.account) + '</span><span class="dot-sep">·</span><span>最近 ' + esc(conv.time) + '</span></div></div><div class="thread-actions"><button class="btn sm" data-act="drawer" data-kind="activity">' + icon('pulse', 'sm') + '动态</button><button class="btn sm" data-act="drawer" data-kind="member">' + icon('info', 'sm') + '详情</button><button class="icon-btn" data-act="retry" aria-label="刷新消息">' + icon('refresh', 'sm') + '</button></div></header>' +
    '<div class="context-strip"><span class="ctx">' + icon('shield', 'sm') + '白名单 <b>' + WHITELIST.length + '</b></span><span class="ctx">' + icon('clock', 'sm') + '值班 <b>' + esc(M.roleName || '—') + ' · ' + esc(M.roleLabel || '') + '</b></span><span class="ctx">' + icon('command', 'sm') + '模型 <b>' + esc(bot.model) + '</b></span><span class="ctx">' + icon('server', 'sm') + '网关 <b>' + (M.gatewayReady ? '就绪' : '未确认') + '</b></span><span class="ctx">' + icon('brain', 'sm') + '记忆 <b>' + (M.facts || 0) + ' 条</b></span></div>' +
    '<div class="messages" id="msgScroll">' + messagesHTML(bot, conv) + '</div>' + composerHTML(bot, conv) + '</section></div>';
},

sendMessage: function sendMessage() {
  var ta = $('#composerInput'); if (!ta) return;
  var text = ta.value.trim(); if (!text) return;
  var r = state.route, bot = currentBot(r), conv = routeConv(bot, r);
  if (!bot || !conv) return;
  var key = bot.id + ':' + conv.id;
  state.draft[key] = '';
  apiCall('/api/chat/send', 'POST', { session_id: conv.id, text: text, bot_id: bot.id })
    .then(function () { showToast('已发送'); state.forceBottom = true; liveRefresh(true); })
    .catch(function (e) { state.draft[key] = text; showToast('发送失败：' + e.message, true); renderApp(); });
},

commitModal: function commitModal(kind) {
  if (kind === 'release' || kind === 'rollback') {
    var tagEl = $('#releaseTag');
    var tag = tagEl ? tagEl.value.trim() : '';
    var input = $('#releaseConfirm');
    var word = (kind === 'release' ? 'RELEASE ' : 'ROLLBACK ') + tag;
    if (!tag) { showToast('请输入 tag', true); return; }
    if (!input || input.value.trim() !== word) { showToast('确认词必须是 ' + word, true); return; }
    var force = $('#relForce') && $('#relForce').checked;
    var fn = kind === 'release'
      ? apiCall('/api/ops/releases', 'POST', { tag: tag, confirm: word, dry_run: false, force_window: !!force })
      : apiCall('/api/ops/releases/rollback', 'POST', { tag: tag, confirm: word });
    fn.then(function (res) {
      closeModal();
      showToast((kind === 'release' ? '已提交发版：' : '已提交回滚：') + (res.id || tag));
      setTimeout(function () { liveRefresh(true); }, 1500);
    }).catch(function (e) { showToast('提交失败：' + e.message, true); });
    return;
  }
  if (kind === 'newbot') {
    var proto = (($('#nbProtocol') || {}).value) || 'personal';
    if (proto === 'personal') {
      var nbName = (($('#nbName') || {}).value || '').trim();
      var nbUin = (($('#nbUin') || {}).value || '').trim();
      var nbEndpoint = (($('#nbEndpoint') || {}).value || '').trim();
      var nbToken = (($('#nbToken') || {}).value || '').trim();
      var nbAuto = !!($('#nbAuto') && $('#nbAuto').checked);
      if (!nbName) { showToast('请填名称', true); return; }
      if (!nbEndpoint) { showToast('请填驱动地址', true); return; }
      var nbCfg = { driver_auto: nbAuto, onebot_url: nbEndpoint };
      if (nbUin) { nbCfg.self_id = nbUin; nbCfg.uin = nbUin; }
      if (nbToken) nbCfg.onebot_token = nbToken;
      apiCall('/api/bots', 'POST', { platform: 'qq', name: nbName, transport: 'onebot', mode: 'dream', endpoint: nbEndpoint, config: nbCfg })
        .then(function (bot) {
          closeModal();
          showToast('已创建：' + bot.name);
          liveRefresh({ heavy: true, toast: false });
          setTimeout(function () { go('/bot/' + bot.id + '/bindings'); }, 800);
        })
        .catch(function (e) { showToast('创建失败：' + e.message, true); });
      return;
    }
    var nbOffName = (($('#nbOffName') || {}).value || '').trim();
    var nbAppId = (($('#nbAppId') || {}).value || '').trim();
    var nbSecret = (($('#nbSecret') || {}).value || '').trim();
    var nbSandbox = !!($('#nbSandbox') && $('#nbSandbox').checked);
    if (!nbOffName || !nbAppId || !nbSecret) { showToast('官方机器人需要名称、AppID、AppSecret', true); return; }
    function appIdBoundMsg(appId, msg) {
      var name = '';
      var hit = /（已绑定：(.+?)）/.exec(String(msg || ''));
      if (hit) name = hit[1];
      if (!name) {
        var other = BOTS.filter(function (b) { return String(b.appId || '') === String(appId || ''); })[0];
        name = other ? other.name : '';
      }
      return 'AppID 已被 ' + (name || '已有机器人') + ' 绑定';
    }
    apiCall('/api/bots', 'POST', { platform: 'qq', name: nbOffName, transport: 'official', mode: 'official', config: { app_id: nbAppId } })
      .then(function (bot) {
        return apiCall('/api/official/config', 'PUT', { app_id: nbAppId, secret: nbSecret, sandbox: nbSandbox, bot_id: bot.id }).then(function () { return bot; });
      })
      .then(function (bot) {
        closeModal();
        showToast('已创建并配置官方机器人：' + bot.name);
        liveRefresh({ heavy: true, toast: false });
        setTimeout(function () { go('/bot/' + bot.id + '/bindings'); }, 800);
      })
      .catch(function (e) {
        var msg = String((e && e.message) || e);
        if (msg.indexOf('app_id_already_bound') >= 0 || msg.indexOf('AppID 已被') >= 0) msg = appIdBoundMsg(nbAppId, msg);
        showToast('创建失败：' + msg, true);
      });
    return;
  }
  if (kind === 'shift') {
    var sel = $('#shiftRole');
    var rid = sel ? sel.value : '';
    if (!rid) { showToast('没有可切换的班次', true); return; }
    apiCall('/api/roles/switch', 'POST', { role_id: rid, notify: true })
      .then(function () { closeModal(); showToast('已切换班次'); liveRefresh(true); })
      .catch(function (e) { showToast('切班失败：' + e.message, true); });
    return;
  }
  if (kind === 'persona') {
    var txt = $('#personaText'), nm = $('#personaName');
    if (!txt) { showToast('没有可发布的人设', true); return; }
    var roleId = txt.getAttribute('data-role') || (PERSONAS[0] && PERSONAS[0].id) || '';
    apiCall('/api/personas', 'PUT', { role_id: roleId, name: (nm && nm.value.trim()) || roleId, persona: txt.value })
      .then(function () { closeModal(); showToast('人设已发布'); liveRefresh(true); })
      .catch(function (e) { showToast('发布失败：' + e.message, true); });
    return;
  }
  if (kind === 'backup') {
    apiCall('/api/ops/backup', 'POST', { confirm: true })
      .then(function () { closeModal(); showToast('备份已创建'); liveRefresh(true); })
      .catch(function (e) { showToast('备份失败：' + e.message, true); });
    return;
  }
  closeModal();
},

modalHTML: function modalHTML() {
  var kind = state.route.q.get('modal');
  if (!kind) return '';
  var M = liveMeta() || {};
  var body = '', title = '', sub = '', tone = '', foot = '', iconName = 'alert';
  if (kind === 'release' || kind === 'rollback') {
    var tags = RELEASES.map(function (x) { return x.tag; });
    var tag = (tags[0] || M.tag || '').replace(/^/, '');
    var word = (kind === 'release' ? 'RELEASE ' : 'ROLLBACK ') + tag;
    title = kind === 'release' ? '确认发版' : '确认回滚';
    sub = kind === 'release' ? '发版会重启控制面，会话短暂中断。' : '回滚会恢复旧 tag，当前版本保留为回滚点。';
    tone = 'danger'; iconName = kind === 'release' ? 'git' : 'history';
    body = '<div class="danger-box">' + icon('alert', 'sm') + '<span>' + (kind === 'release' ? '窗口外发版必须勾选强制，并输入 RELEASE 确认词。' : '回滚不可撤销；执行器会把当前 tag 当 previous。') + '</span></div>' +
      '<div class="drawer-sec" style="margin-top:10px"><h3>影响面</h3><div class="drawer-card"><div class="row"><span>当前</span><span class="spacer"></span><span class="mono">' + esc(M.version || '—') + ' · ' + esc(M.tag || '—') + '</span></div><div class="row" style="margin-top:5px"><span>会话</span><span class="spacer"></span><span>' + (M.sessions || 0) + ' 个</span></div><div class="row" style="margin-top:5px"><span>白名单群</span><span class="spacer"></span><span>' + WHITELIST.length + ' 个</span></div><div class="row" style="margin-top:5px"><span>预计中断</span><span class="spacer"></span><span>约 40–90s</span></div></div></div>' +
      '<div class="drawer-sec"><h3>目标 tag</h3><input class="input mono" id="releaseTag" list="tagList" value="' + esc(tag) + '" style="width:100%" placeholder="prod-stable-vX.Y.Z"><datalist id="tagList">' + tags.map(function (t) { return '<option value="' + esc(t) + '">'; }).join('') + '</datalist></div>' +
      '<div class="drawer-sec"><h3>确认</h3><label class="checkline"><input type="checkbox" id="relAck"> 我已了解影响面</label><label class="checkline"><input type="checkbox" id="relForce"' + (kind === 'rollback' ? ' checked' : '') + '> 窗口外强制（force_window）</label><div style="margin-top:6px"><div class="faint" style="font-size:10px;margin-bottom:3px">输入 <span class="mono" id="relWord">' + esc(word) + '</span></div><input class="input confirm-input mono" id="releaseConfirm" data-tag="' + esc(tag) + '" data-kind="' + kind + '" placeholder="输入确认词" autocomplete="off"></div></div>';
    foot = '<button class="btn" data-act="close-modal">取消</button><button class="btn danger" id="releaseGo" data-act="do-confirm" data-kind="' + kind + '" disabled>' + icon(kind === 'release' ? 'play' : 'history', 'sm') + (kind === 'release' ? '确认发版' : '确认回滚') + '</button>';
    } else if (kind === 'newbot') {
      title = '新建机器人'; sub = '选择接入协议；个人 QQ 与官方 QQ 使用不同连接。'; iconName = 'plus';
      var pProto = M.protocolPersonal || 'SnowLuma · OneBot v11';
      body = '<div class="drawer-sec"><h3>接入协议</h3><select class="input" id="nbProtocol" aria-label="接入协议" style="width:100%">'
        + '<option value="personal">个人 QQ（梦神版） · ' + esc(pProto) + '</option>'
        + '<option value="official">官方 QQ 机器人 · QQ 官方 API v2</option></select>'
        + '<div class="faint" style="font-size:10px;margin-top:6px">个人 QQ 走本机协议端；官方 QQ 用 AppID/AppSecret 建连。</div></div>'
        + '<div id="nbPersonal"><div class="drawer-sec"><h3>个人 QQ</h3>'
        + '<label><span class="faint" style="font-size:10px">名称</span><input class="input" id="nbName" value="小梦" style="width:100%;margin-top:4px"></label>'
        + '<label><span class="faint" style="font-size:10px">QQ 号</span><input class="input mono" id="nbUin" placeholder="例如 2147314156" style="width:100%;margin-top:4px"></label>'
        + '<label><span class="faint" style="font-size:10px">驱动地址</span><input class="input mono" id="nbEndpoint" value="' + esc(M.driverUrl || '') + '" style="width:100%;margin-top:4px"></label>'
        + '<label><span class="faint" style="font-size:10px">驱动令牌（可留空，沿用全局）</span><input class="input" id="nbToken" type="password" style="width:100%;margin-top:4px"></label>'
        + '<label class="checkline"><input type="checkbox" id="nbAuto"> 创建后自动启动驱动（本机首个 QQ 用）</label>'
        + '<div class="faint" style="font-size:10px;margin-top:6px;line-height:1.7">多开个人 QQ：每个 QQ 需独立驱动端口（如 3000/3010）；webhook 统一指向 /api/event；同一 QQ 号只能绑定一个 bot。</div></div></div>'
        + '<div id="nbOfficial" hidden><div class="drawer-sec"><h3>官方 QQ 机器人</h3>'
        + '<label><span class="faint" style="font-size:10px">名称</span><input class="input" id="nbOffName" value="小梦" style="width:100%;margin-top:4px"></label>'
        + '<label><span class="faint" style="font-size:10px">AppID</span><input class="input mono" id="nbAppId" placeholder="QQ 开放平台 AppID" style="width:100%;margin-top:4px"></label>'
        + '<label><span class="faint" style="font-size:10px">AppSecret</span><input class="input" id="nbSecret" type="password" style="width:100%;margin-top:4px"></label>'
        + '<label class="checkline"><input type="checkbox" id="nbSandbox"> 沙箱环境</label>'
        + '<div class="warn-box">' + icon('alert', 'sm') + '<span>每个 AppID 一条独立连接；同一 AppID 只能绑定一个机器人；可添加多个官方机器人。</span></div>'
        + '</div></div>';
      foot = '<button class="btn" data-act="close-modal">取消</button><button class="btn primary" data-act="do-confirm" data-kind="newbot">' + icon('plus', 'sm') + '创建机器人</button>';
  } else if (kind === 'shift') {
    var cur = M.roleId || '';
    title = '确认切换班次'; sub = '切班后立即切换人设，并在群里发一句上线招呼。'; tone = 'danger'; iconName = 'clock';
    body = '<div class="warn-box">' + icon('alert', 'sm') + '<span>当前 ' + esc(M.roleName || '—') + '（' + esc(M.roleLabel || '') + '）→ 目标班次；' + WHITELIST.length + ' 个白名单群会收到切班提示。</span></div>' +
      '<div class="drawer-sec" style="margin-top:10px"><h3>目标班次</h3><select class="input" id="shiftRole" style="width:100%">' + SHIFTS.filter(function (s) { return s.id !== cur; }).map(function (s) { return '<option value="' + esc(s.id) + '">' + esc(s.name + ' · ' + s.window + ' · ' + s.duty) + '</option>'; }).join('') + '</select></div>' +
      '<label class="checkline"><input type="checkbox" checked disabled> 同时发送上线招呼</label>';
    foot = '<button class="btn" data-act="close-modal">取消</button><button class="btn danger" data-act="do-confirm" data-kind="shift">' + icon('clock', 'sm') + '确认切班</button>';
  } else if (kind === 'persona') {
    var p = PERSONAS.filter(function (x) { return x.state === 'active'; })[0] || PERSONAS[0] || {};
    title = '确认发布人设'; sub = '发布后下一轮回复立即生效。'; tone = 'danger'; iconName = 'mask';
    body = '<div class="warn-box">' + icon('alert', 'sm') + '<span>将写入 ' + esc(p.id || '') + ' 的人设正文，覆盖当前版本。</span></div><div class="drawer-sec" style="margin-top:10px"><h3>影响面</h3><div class="impact-strip"><div><b>' + (M.sessions || 0) + '</b><span>会话</span></div><div><b>' + WHITELIST.length + '</b><span>白名单群</span></div><div><b id="personaModalChars">' + (p.chars || 0) + '</b><span>字符</span></div></div><div class="drawer-card"><div class="row"><span>角色</span><span class="spacer"></span><span class="mono">' + esc(p.id || '') + '</span></div><div class="row" style="margin-top:5px"><span>当前</span><span class="spacer"></span><span>' + esc(p.at || '—') + '</span></div></div></div>';
    foot = '<button class="btn" data-act="close-modal">取消</button><button class="btn danger" data-act="do-confirm" data-kind="persona">' + icon('play', 'sm') + '确认发布</button>';
  } else if (kind === 'backup') {
    title = '立即备份'; sub = '备份写入本地磁盘，不中断会话。'; iconName = 'download';
    body = '<div class="drawer-sec"><h3>范围</h3><div class="drawer-card"><div>· SQLite 数据库</div><div>· 人设、白名单、班次配置</div><div>· 不导出消息原文到外部</div></div></div><div class="drawer-sec"><h3>目录</h3><div class="mono faint" style="font-size:10.5px">D:\\Chatbot\\backup\\</div></div>';
    foot = '<button class="btn" data-act="close-modal">取消</button><button class="btn primary" data-act="do-confirm" data-kind="backup">' + icon('download', 'sm') + '开始备份</button>';
  } else if (kind === 'shortcuts') {
    title = '键盘快捷键'; sub = '全部操作均可键盘到达。'; iconName = 'command';
    body = '<div class="drawer-sec"><div class="kbd-table"><span>命令面板</span><span><kbd>Ctrl</kbd> <kbd>K</kbd></span><span>关闭抽屉 / 弹层</span><span><kbd>Esc</kbd></span><span>返回上一处</span><span><kbd>Alt</kbd> <kbd>←</kbd></span><span>发送消息</span><span><kbd>Enter</kbd></span><span>换行</span><span><kbd>Shift</kbd> <kbd>Enter</kbd></span></div></div>';
    foot = '<button class="btn primary" data-act="close-modal">知道了</button>';
  }
  return '<div class="modal-wrap" role="dialog" aria-modal="true" aria-label="' + esc(title) + '"><div class="modal"><div class="modal-head"><div class="m-ico ' + tone + '">' + icon(iconName, 'lg') + '</div><div class="m-main"><h2>' + esc(title) + '</h2><p>' + esc(sub) + '</p></div><button class="icon-btn" data-act="close-modal" aria-label="关闭">' + icon('x', 'sm') + '</button></div><div class="modal-body">' + body + '</div><div class="modal-foot">' + foot + '</div></div></div>';
},

updateReleaseGo: function updateReleaseGo() {
  var i = $('#releaseConfirm'), a = $('#relAck'), b = $('#releaseGo');
  if (!i || !b) return;
  var kind = i.getAttribute('data-kind') || 'release';
  var tagEl = $('#releaseTag');
  var tag = tagEl ? tagEl.value.trim() : i.getAttribute('data-tag');
  var word = (kind === 'rollback' ? 'ROLLBACK ' : 'RELEASE ') + tag;
  i.setAttribute('data-tag', tag);
  var w = $('#relWord'); if (w) w.textContent = word;
  b.disabled = !(a && a.checked && i.value.trim() === word);
},

drawerHTML: function drawerHTML(r, bot, conv) {
  var kind = r.q.get('drawer'), did = r.q.get('did');
  var M = liveMeta() || {};
  var title = '详情', kicker = 'L4 · 抽屉', content = '', foot = '<span class="faint">Esc 关闭</span>';
  if (kind === 'message') {
    var m = msgByIndex(bot, conv, Number(did));
    title = '消息详情'; kicker = 'L4 · 消息';
    content = '<div class="drawer-sec"><h3>' + esc(m.sender || '') + '</h3><div class="drawer-card"><div class="faint" style="font-size:10px">' + esc(m.time || '') + '</div><div style="margin-top:6px;line-height:1.7">' + esc(m.text || '') + '</div></div></div>';
  } else if (kind === 'activity') {
    title = '实时动态'; kicker = 'L4 · 只读';
    content = '<div class="drawer-sec"><h3>最近 ' + ACTIVITY.length + ' 条</h3>' + ACTIVITY.map(function (e) { return '<div class="event-row"><span class="ev-ico">' + icon('pulse', 'sm') + '</span><div style="flex:1;min-width:0"><b>' + esc(e.type) + '</b><p>' + esc(e.text) + '</p></div><time>' + esc(e.time) + '</time></div>'; }).join('') + '</div>';
  } else if (kind === 'role') {
    var s = SHIFTS.filter(function (x) { return x.id === did; })[0] || SHIFTS[0] || {};
    title = s.name || '班次'; kicker = 'L4 · 班次';
    content = '<div class="drawer-sec"><h3>职责</h3><div class="drawer-card">' + esc(s.duty || '') + '</div></div><div class="drawer-sec"><h3>窗口</h3><div class="kv"><dt>时间</dt><dd class="mono">' + esc(s.window || '') + '</dd><dt>人设</dt><dd>' + esc(s.persona || '') + '</dd><dt>状态</dt><dd>' + esc(s.stateLabel || '') + '</dd></div></div>';
  } else if (kind === 'source') {
    var f = factById(did);
    title = '记忆来源'; kicker = 'L4 · 只读';
    content = '<div class="drawer-sec"><h3>' + esc(f.subject) + ' · ' + esc(f.pred) + '</h3><div class="drawer-card">' + esc(f.obj) + '</div><div class="kv" style="margin-top:8px"><dt>置信度</dt><dd>' + f.conf + '%</dd><dt>来源</dt><dd>' + f.src + ' 条</dd><dt>更新</dt><dd class="mono">' + esc(f.updated) + '</dd><dt>Run</dt><dd class="mono">' + esc(f.run) + '</dd></div></div><div class="drawer-sec"><h3>原文</h3><div class="drawer-card" style="font-size:11px">' + esc(f.quote || '—') + '</div></div>';
  } else if (kind === 'sessions') {
    title = '会话列表'; kicker = 'L4 · 只读';
    content = '<div class="drawer-sec">' + sessionsOf(bot.id).map(function (s) { return '<div class="event-row"><span class="ev-ico">' + icon('chat', 'sm') + '</span><div style="flex:1;min-width:0"><b>' + esc(s.name) + '</b><p>' + s.events + ' 条 · ' + esc(s.time) + '</p></div></div>'; }).join('') + '</div>';
  } else if (kind === 'member') {
    title = '机器人详情'; kicker = 'L4 · 只读';
    content = '<div class="drawer-sec"><h3>' + esc(bot.name) + '</h3><div class="kv"><dt>账号</dt><dd class="mono">' + esc(bot.account) + '</dd><dt>状态</dt><dd>' + statusChip(bot) + '</dd><dt>班次</dt><dd>' + esc(bot.duty) + ' ' + esc(bot.window) + '</dd><dt>版本</dt><dd class="mono">' + esc(bot.version) + '</dd><dt>网关</dt><dd>' + (M.gatewayReady ? '就绪' : '未确认') + '</dd><dt>白名单</dt><dd>' + WHITELIST.length + ' 个群</dd></div></div>';
  } else if (kind === 'audit') {
    title = '审计与日志'; kicker = 'L4 · 只读';
    content = '<div class="drawer-sec"><h3>最近操作</h3>' + LOGS.slice(0, 8).map(function (l) { return '<div class="event-row"><span class="ev-ico">' + icon(l.level === 'error' ? 'alert' : 'pulse', 'sm') + '</span><div style="flex:1;min-width:0"><b>' + esc(l.time) + ' · ' + esc(l.src) + '</b><p>' + esc(l.msg) + '</p></div><span class="log-level ' + esc(l.level) + '">' + esc(l.level) + '</span></div>'; }).join('') + '</div><div class="drawer-sec"><h3>说明</h3><div class="faint" style="font-size:10.5px;line-height:1.7">审计只读；发版、回滚、切班、白名单变更都会写入。</div></div>';
  } else {
    title = '运行状态'; kicker = 'L4 · 只读';
    content = '<div class="drawer-sec"><h3>控制面</h3><div class="kv"><dt>版本</dt><dd class="mono">' + esc(M.version || '—') + '</dd><dt>tag</dt><dd class="mono">' + esc(M.tag || '—') + '</dd><dt>会话</dt><dd>' + (M.sessions || 0) + '</dd><dt>网关</dt><dd>' + (M.gatewayReady ? '就绪' : '未确认') + '</dd></div></div>';
  }
  return '<div class="drawer" role="dialog" aria-modal="false" aria-label="' + esc(title) + '">' + drawerHead(kicker, title) + '<div class="drawer-body">' + content + '</div><div class="drawer-foot">' + foot + '</div></div>';
}

};
