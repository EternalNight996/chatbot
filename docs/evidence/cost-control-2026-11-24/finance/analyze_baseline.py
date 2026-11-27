# -*- coding: utf-8 -*-
"""CFO first-reconciliation baseline builder (v2).

One record = one agent turn; `steps` = model calls.
Cost is recomputed from token counts at DeepSeek list price with peak/off-peak
(the same formula that matched the platform bill to ~1.5% in the 11/24 review);
the ledger's own `costUsd` field is NOT used because it is inconsistent across days.
Platform bill stays the authoritative control total; this ledger is attribution only.
"""
import json, csv, collections, datetime, os

SRC = r"C:\Users\Administrator\.mengbot\usage\2026-11.jsonl"
OUT = r"D:\Chatbot\staging\docs\evidence\cost-control-2026-11-24\finance"
FX = 7.1
# USD per 1M tokens: [off-peak, peak]
RATES = {
    "flash": {"hit": (0.003, 0.006), "miss": (0.15, 0.30), "out": (0.60, 1.20)},
    "pro":   {"hit": (0.022, 0.044), "miss": (0.66, 1.32), "out": (1.98, 3.96)},
}

DEPT = {
    "chatbot开发小组": "chatbot 开发组",
    "Q群值班": "Q群值班",
    "MengBot 产品与平台部": "MengBot 产品与平台部",
    "工业与 MES 部": "工业与 MES",
    "AI 一人公司：SaaS 产品发布决策": "其他（非四部门）",
    "软件开发标准流程": "其他（非四部门）",
    "未分组": "General（管理/公共）",
}
GENERAL = {"小梦", "首席财务官（CFO）"}

def dept_of(sec, name):
    if sec == "未分组" and name not in GENERAL:
        return "已删除/未知（僵尸/残留）"
    return DEPT.get(sec, "其他（非四部门）")

def bj(ts):
    return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")) + datetime.timedelta(hours=8)

def mkind(m):
    m = m or ""
    if "pro" in m:
        return "pro"
    if "flash" in m:
        return "flash"
    return None

def is_peak(d):
    return d.weekday() < 5 and ((9 <= d.hour < 12) or (14 <= d.hour < 18))

# bot -> section map from the roster export (the usage jsonl has no `section` field)
SECTION = {}
sec_csv = r"C:\Users\Administrator\.mengbot\task-workspaces\4bd36075-6a3c-4759-93d9-fe715888e55d\71fb3219-2cf1-4cd0-98eb-d5b3ac69c26d\data\usage_bot_totals.csv"
if os.path.exists(sec_csv):
    with open(sec_csv, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            SECTION[r["botId"]] = r["section"]

rows = []
with open(SRC, encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        o = json.loads(line)
        if not o.get("startedAt"):
            continue
        k = mkind(o.get("model"))
        if not k:          # non-DeepSeek model: not on the DeepSeek bill
            continue
        d = bj(o["startedAt"])
        hit = int(o.get("cachedInput") or 0)
        inp = int(o.get("input") or 0)
        miss = max(0, inp - hit)
        out = int(o.get("output") or 0)
        peak = is_peak(d)
        r = RATES[k]
        usd = (hit / 1e6) * r["hit"][peak] + (miss / 1e6) * r["miss"][peak] + (out / 1e6) * r["out"][peak]
        name = o.get("botName") or "?"
        section = SECTION.get(o.get("botId") or "", o.get("section") or "未分组")
        rows.append(dict(
            day=d.strftime("%Y-%m-%d"), at=d.isoformat(),
            botId=o.get("botId") or "", bot=name,
            section=section,
            dept=dept_of(section, name),
            steps=int(o.get("steps") or 0),
            inp=inp, out=out, hit=hit, miss=miss,
            ctx=int(o.get("contextTokens") or 0),
            model=o.get("model") or "", kind=(o.get("trigger") or {}).get("kind") or "?",
            peak=peak, usd=usd, cny=usd * FX,
        ))

def agg(sel):
    a = dict(turns=0, steps=0, inp=0, out=0, hit=0, miss=0, usd=0.0, cny=0.0)
    for r in sel:
        for k in ("steps", "inp", "out", "hit", "miss"):
            a[k] += r[k]
        a["turns"] += 1
        a["usd"] += r["usd"]
        a["cny"] += r["cny"]
    return a

def rnd(a):
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items()}

wk = [r for r in rows if "2026-11-18" <= r["day"] <= "2026-11-24"]
prev = [r for r in rows if "2026-11-11" <= r["day"] <= "2026-11-17"]
out = {
    "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    "fx": FX,
    "source": SRC,
    "window": "2026-11-18..2026-11-24 (Asia/Shanghai)",
    "cost_method": "token recompute at DeepSeek list price, peak/off-peak; ledger costUsd not used",
    "total_records": len(rows),
    "week_total": rnd(agg(wk)),
    "prev_week_total": rnd(agg(prev)),
    "by_dept": {d: rnd(agg([r for r in wk if r["dept"] == d])) for d in sorted({r["dept"] for r in rows})},
}

bots = {}
for r in wk:
    b = bots.setdefault((r["dept"], r["bot"], r["botId"]), dict(turns=0, steps=0, inp=0, out=0, usd=0.0, cny=0.0, first="9999", last="0"))
    for k in ("steps", "inp", "out"):
        b[k] += r[k]
    b["turns"] += 1
    b["usd"] += r["usd"]
    b["cny"] += r["cny"]
    b["first"] = min(b["first"], r["day"])
    b["last"] = max(b["last"], r["day"])
out["by_bot"] = [
    dict(dept=k[0], bot=k[1], botId=k[2],
         **{kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in v.items()})
    for k, v in sorted(bots.items(), key=lambda kv: -kv[1]["cny"])
]

daily = collections.defaultdict(lambda: collections.defaultdict(float))
dailytot = collections.defaultdict(float)
for r in wk:
    daily[r["day"]][r["dept"]] += r["cny"]
    dailytot[r["day"]] += r["cny"]
out["daily_by_dept_cny"] = {d: {k: round(v, 2) for k, v in sorted(vv.items())} for d, vv in sorted(daily.items())}
out["daily_total_cny"] = {d: round(v, 2) for d, v in sorted(dailytot.items())}

bd = {}
for r in wk:
    k = (r["day"], r["dept"], r["bot"])
    bd[k] = bd.get(k, 0.0) + r["cny"]
out["bot_daily"] = [
    dict(day=k[0], dept=k[1], bot=k[2], cny=round(v, 2))
    for k, v in sorted(bd.items())
]

cut = "2026-11-24T19:43:00+08:00"
out["today_before_1943"] = rnd(agg([r for r in wk if r["day"] == "2026-11-24" and r["at"] < cut]))
out["today_after_1943"] = rnd(agg([r for r in wk if r["day"] == "2026-11-24" and r["at"] >= cut]))

# current run-rate window: 11/23-11/24 (the two days after the full switch to MengBot)
l2 = [r for r in rows if r["day"] in ("2026-11-23", "2026-11-24")]
out["last2_total"] = rnd(agg(l2))
out["last2_by_dept"] = {d: rnd(agg([r for r in l2 if r["dept"] == d])) for d in sorted({r["dept"] for r in l2})}
out["last2"] = dict(
    trigger_kinds_cny={k: round(sum(r["cny"] for r in l2 if r["kind"] == k), 2) for k in sorted({r["kind"] for r in l2})},
    model_cny={m: round(sum(r["cny"] for r in l2 if r["model"] == m), 2) for m in sorted({r["model"] for r in l2})},
    peak_cny=round(sum(r["cny"] for r in l2 if r["peak"]), 2),
    offpeak_cny=round(sum(r["cny"] for r in l2 if not r["peak"]), 2),
    ctx_over_400k=dict(turns=sum(1 for r in l2 if r["ctx"] > 400000), turns_total=len(l2),
                       cny=round(sum(r["cny"] for r in l2 if r["ctx"] > 400000), 2)),
    steps_gt_120=dict(turns=sum(1 for r in l2 if r["steps"] > 120), max_steps=max((r["steps"] for r in l2), default=0)),
    cache_hit_pct=round(100 * sum(r["hit"] for r in l2) / max(1, sum(r["inp"] for r in l2)), 2),
)
l2bots = {}
for r in l2:
    b = l2bots.setdefault((r["dept"], r["bot"], r["botId"]), dict(turns=0, steps=0, cny=0.0))
    b["turns"] += 1
    b["steps"] += r["steps"]
    b["cny"] += r["cny"]
out["last2_by_bot"] = [
    dict(dept=k[0], bot=k[1], botId=k[2], turns=v["turns"], steps=v["steps"], cny=round(v["cny"], 2))
    for k, v in sorted(l2bots.items(), key=lambda kv: -kv[1]["cny"])
]

out["trigger_kinds_cny"] = {k: round(sum(r["cny"] for r in wk if r["kind"] == k), 2) for k in sorted({r["kind"] for r in wk})}
out["model_cny"] = {m: round(sum(r["cny"] for r in wk if r["model"] == m), 2) for m in sorted({r["model"] for r in wk})}
out["peak_cny"] = round(sum(r["cny"] for r in wk if r["peak"]), 2)
out["offpeak_cny"] = round(sum(r["cny"] for r in wk if not r["peak"]), 2)
out["ctx_over_400k"] = dict(turns=sum(1 for r in wk if r["ctx"] > 400000), turns_total=len(wk),
                            cny=round(sum(r["cny"] for r in wk if r["ctx"] > 400000), 2))
out["steps_gt_120"] = dict(turns=sum(1 for r in wk if r["steps"] > 120), max_steps=max((r["steps"] for r in wk), default=0))
out["cache_hit_pct"] = round(100 * sum(r["hit"] for r in wk) / max(1, sum(r["inp"] for r in wk)), 2)

with open(os.path.join(OUT, "ledger_baseline.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)

with open(os.path.join(OUT, "ledger_by_dept.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["部门", "回合", "模型步数", "输入tokens", "缓存命中tokens", "输出tokens", "归因CNY"])
    for d in sorted(out["by_dept"]):
        a = out["by_dept"][d]
        w.writerow([d, a["turns"], a["steps"], a["inp"], a["hit"], a["out"], round(a["cny"], 2)])

print(json.dumps({k: out[k] for k in (
    "week_total", "by_dept", "trigger_kinds_cny", "model_cny", "peak_cny", "offpeak_cny",
    "ctx_over_400k", "steps_gt_120", "cache_hit_pct", "today_before_1943", "today_after_1943",
    "daily_total_cny")}, ensure_ascii=False, indent=2))
