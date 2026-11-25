# -*- coding: utf-8 -*-
"""Build the CFO finance pack for the 2026-11-24 cost-control order.

Outputs (into the same folder):
  01-鍛ㄥ璐︽ā鏉?v1.xlsx
  02-鍥涢儴闂ㄦ垚鏈熀绾?2026-11-18鑷?4.md
  03-棣栨瀵硅处宸紓琛?csv
  README.md
"""
import json, csv, os, datetime

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

OUT = r"D:\Chatbot\staging\docs\evidence\cost-control-2026-11-24\finance"
D = json.load(open(os.path.join(OUT, "ledger_baseline.json"), encoding="utf-8"))

# ---------------- control totals (platform Usage page, 2026-11-24 19:25 GMT) ----------------
P = dict(
    balance=19.71,
    mtd=1744.03, mtd_req=120179, mtd_tok=37868397909,
    d7=687.74, d7_req=45423, d7_tok=13572838993,
    cum=3703.47,
)
BY_KEY = [
    ("DeepSeek Harness锛圓pp-managed锛?, 1643.62, 0.942),
    ("codex锛堝凡鍒狅級", 51.82, 0.030),
    ("鏃?harness锛堝凡鍒狅級", 33.60, 0.019),
    ("mengbot", 13.18, 0.008),
    ("chatbot / autokill", 1.81, 0.001),
]

# validated session ledger (dsh logs, 11/18-11/24, USD x 7.1)
DSH_WEEK = 48.4076 * 7.1          # 343.69
MENG_WEEK = 49.7950 * 7.1         # 353.54
DSH_2D = (5.6361 + 0.8511) * 7.1  # 46.06
MENG_2D = (20.7101 + 16.5953) * 7.1  # 264.87
TOTAL_2D = DSH_2D + MENG_2D

WEEK_CNY = D["week_total"]["cny"]
L2_CNY = D["last2_total"]["cny"]
FW = MENG_WEEK / WEEK_CNY
F2 = MENG_2D / L2_CNY

DEPTS = [
    ("chatbot 寮€鍙戠粍", "chatbot寮€鍙戝皬缁?),
    ("Q缇ゅ€肩彮", "Q缇ゅ€肩彮"),
    ("MengBot 浜у搧涓庡钩鍙伴儴", "MengBot 浜у搧涓庡钩鍙伴儴"),
    ("宸ヤ笟涓?MES", "宸ヤ笟涓?MES"),
    ("General锛堢鐞?鍏叡锛?, "General锛堢鐞?鍏叡锛?),
    ("鍏朵粬锛堥潪鍥涢儴闂級", "鍏朵粬锛堥潪鍥涢儴闂級"),
    ("鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級", "宸插垹闄?鏈煡锛堝兊灏?娈嬬暀锛?),
]
DKEY = {d[0]: d[1] for d in DEPTS}

def dept_week(display):
    return D["by_dept"].get(DKEY[display], {}).get("cny", 0.0) * FW

def dept_l2(display):
    return D["last2_by_dept"].get(DKEY[display], {}).get("cny", 0.0) * F2

def bot_week(bot):
    return sum(b["cny"] for b in D["by_bot"] if b["bot"] == bot) * FW

def bot_l2(bot):
    return sum(b["cny"] for b in D["last2_by_bot"] if b["bot"] == bot) * F2

# ---------------- run-rate and W1 budget ----------------
GLOBAL_WEEK = 700.0                 # 楼100/day
RATE_WEEK = TOTAL_2D / 2 * 7        # current total run-rate, weekly
CUT = 1 - GLOBAL_WEEK / RATE_WEEK   # required cut
MENG_RATE_WEEK = MENG_2D / 2 * 7
MENG_BUDGET = MENG_RATE_WEEK * (1 - CUT)
ACTIVE_SUM = sum(dept_l2(d) for d, _ in DEPTS if d != "鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級")
BUDGET = {d: (MENG_BUDGET * dept_l2(d) / ACTIVE_SUM if d != "鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級" else 0.0) for d, _ in DEPTS}

# per-bot W1 budget: dept budget x bot share of dept last2
dept_bots = {}
for b in D["last2_by_bot"]:
    dept_bots.setdefault(b["dept"], []).append(b)
BOT_BUDGET = {}
for display, key in DEPTS:
    bots = dept_bots.get(display, [])
    tot = sum(b["cny"] for b in bots)
    for b in bots:
        BOT_BUDGET[b["bot"]] = BUDGET[display] * (b["cny"] / tot) if tot else 0.0

# daily max per bot (allocated, week window)
daily_bot = {}
for r in D["bot_daily"]:
    k = (r["bot"], r["day"])
    daily_bot[k] = daily_bot.get(k, 0.0) + r["cny"] * FW
BOT_MAXDAY = {}
for (bot, day), v in daily_bot.items():
    if v > BOT_MAXDAY.get(bot, (0, ""))[0]:
        BOT_MAXDAY[bot] = (v, day)

# over-gate
OVER_DAY = []
for day, cny in sorted(D["daily_total_cny"].items()):
    total_day = cny  # MengBot-only in ledger; dsh added separately below
    OVER_DAY.append((day, cny))
TOTAL_BY_DAY = {}
for line in open(r"C:\Users\Administrator\.mengbot\task-workspaces\4bd36075-6a3c-4759-93d9-fe715888e55d\84ca0517-5f54-4b5b-a623-320bab21ef80\sessions-cost2.txt", encoding="utf-8"):
    p = line.rstrip("\n").split("\t")
    if len(p) >= 8 and p[0][:2] == "20":
        TOTAL_BY_DAY[p[0]] = TOTAL_BY_DAY.get(p[0], 0.0) + float(p[7]) * 7.1
OVER_GATE_DAYS = [(d, round(v, 2)) for d, v in sorted(TOTAL_BY_DAY.items()) if d >= "2026-11-18" and v > 100]
OVER_GATE_BOTS = sorted(
    [(bot, day, round(v, 2)) for (bot, day), v in daily_bot.items() if v > 30 and day >= "2026-11-18"],
    key=lambda x: -x[2],
)

# ---------------- cut list (from 闃跨瓥's 30->16 paper; not executed) ----------------
CUTS = [
    ("闃跨粯", "chatbot 寮€鍙戠粍", "UI/UX 骞跺叆闃挎瀯"),
    ("灏忓渾", "Q缇ゅ€肩彮", "鍐呭/璇皵骞跺叆闃挎煔"),
    ("MengBot APIKey 璐熻矗浜?, "MengBot 浜у搧涓庡钩鍙伴儴", "骞跺叆骞冲彴鍚庣"),
    ("鍥炬爣璁捐甯?, "MengBot 浜у搧涓庡钩鍙伴儴", "骞跺叆瀹㈡埛绔?),
    ("MengBot锛圕EO锛?, "MengBot 浜у搧涓庡钩鍙伴儴", "骞跺叆灏忔ⅵ锛孭M 鎵ц"),
    ("璐㈠姟棰勬祴鍒嗘瀽甯?, "AI 涓€浜哄叕鍙革細SaaS", "骞跺叆 CFO"),
    ("鍐呭鍒涗綔鑰?, "AI 涓€浜哄叕鍙革細SaaS", "骞跺叆闃挎煔"),
    ("鍚庣鏋舵瀯甯?, "AI 涓€浜哄叕鍙革細SaaS", "骞跺叆骞冲彴鍚庣"),
    ("浜у搧缁忕悊锛圥M锛?, "AI 涓€浜哄叕鍙革細SaaS", "骞跺叆 MengBot PM"),
    ("鍟嗕笟鎴樼暐瀹?, "AI 涓€浜哄叕鍙革細SaaS", "骞跺叆 CEO/CFO"),
    ("鐜板疄妫€楠岃€?, "杞欢寮€鍙戞爣鍑嗘祦绋?, "瑁佹挙"),
    ("楂樼骇寮€鍙戣€?, "杞欢寮€鍙戞爣鍑嗘祦绋?, "瑁佹挙"),
    ("杞欢鏋舵瀯甯?, "杞欢寮€鍙戞爣鍑嗘祦绋?, "骞跺叆闃挎嫇璇勫"),
    ("浜у搧缁忕悊锛圥M锛?2", "杞欢寮€鍙戞爣鍑嗘祦绋?, "骞跺叆 MengBot PM"),
]
CUT_ROWS = []
for name, dept, dest in CUTS:
    w = bot_week(name)
    l2 = bot_l2(name)
    CUT_ROWS.append(dict(bot=name, dept=dept, dest=dest, week=w, m_week=w * 30 / 7, m_run=l2 * 15, share=w / MENG_WEEK))
CUT_WEEK = sum(r["week"] for r in CUT_ROWS)
CUT_MWEEK = sum(r["m_week"] for r in CUT_ROWS)
CUT_MRUN = sum(r["m_run"] for r in CUT_ROWS)

# ---------------- lever baselines ----------------
L2 = D["last2"]
bot_share = L2["trigger_kinds_cny"].get("bot", 0) / L2_CNY
ctx_share = L2["ctx_over_400k"]["cny"] / L2_CNY
peak_share = L2["peak_cny"] / L2_CNY
pro_cny = sum(v for k, v in L2["model_cny"].items() if "pro" in k)
pro_share = pro_cny / L2_CNY
MB = MENG_2D / 2 * 30  # monthly run-rate, MengBot only
ZOMBIE_WEEK = dept_week("鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級")
ZOMBIE_L2 = dept_l2("鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級")
ZOMBIE_MWEEK = ZOMBIE_WEEK * 30 / 7
ZOMBIE_ML2 = ZOMBIE_L2 * 15

LEVERS = [
    dict(name="bot 浜掓淳闄愪竴灞?, base=MB * bot_share, target=700,
         rule=f"杩戜袱鏃?bot 瑙﹀彂鍗?{bot_share*100:.1f}%锛涢檺娣卞害=1銆佸悓浠诲姟鈮? bot",
         owner="灏忔ⅵ/闃跨瓥", due="2026-11-27"),
    dict(name="涓婁笅鏂囨不鐞嗭紙>400k 鍘嬬缉锛?, base=MB * ctx_share, target=600,
         rule=f"杩戜袱鏃?>400k 鍥炲悎鍗?{ctx_share*100:.1f}%锛涘己鍒跺帇缂╂垨鎷嗕换鍔★紝鍗曞洖鍚堚墹120 姝?,
         owner="闃挎嫇/闃块獙", due="2026-11-27"),
    dict(name="宄拌胺杩佺Щ锛堟壒閲忔尓闈炲嘲鏃讹級", base=MB * peak_share / 2, target=350,
         rule=f"杩戜袱鏃ュ嘲鏃跺崰 {peak_share*100:.1f}%锛涘叏杩侀潪宄板彲鐪佷竴鍗婂嘲鏃舵垚鏈?,
         owner="鍚勯儴闂?, due="2026-12-01"),
    dict(name="妯″瀷鍒嗙骇锛坴4-pro 鐧藉悕鍗曪級", base=MB * pro_share, target=120,
         rule=f"杩戜袱鏃?pro 鍗?{pro_share*100:.1f}%锛涘彧淇濈暀宸ユ帶鍚庣涓€涓櫧鍚嶅崟",
         owner="灏忔ⅵ", due="2026-11-27"),
    dict(name="鍍靛案/鏈叆鍐屾竻鐞?, base=ZOMBIE_MWEEK, target=200,
         rule=f"鏈懆鏈叆鍐?楼{ZOMBIE_WEEK:.2f}锛堟湀鍖?楼{ZOMBIE_MWEEK:.0f}锛夛紱杩戜袱鏃ヤ粎 楼{ZOMBIE_L2:.2f}锛岄渶澶嶆牳鏄惁涓€娆℃€?,
         owner="灏忔ⅵ/CFO", due="2026-12-01"),
]

# ---------------- workbook ----------------
wb = Workbook()
NAVY = "1F3864"
LIGHT = "D9E2F3"
GREY = "F2F2F2"
RED = "FCE4E4"
GREEN = "E2EFDA"
YELLOW = "FFF2CC"
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
F_TITLE = Font(name="Microsoft YaHei", size=16, bold=True, color="FFFFFF")
F_H = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
F_B = Font(name="Microsoft YaHei", size=10, bold=True)
F_N = Font(name="Microsoft YaHei", size=10)
F_S = Font(name="Microsoft YaHei", size=9, color="595959")

def style_sheet(ws, widths):
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

def title(ws, row, text, span, sub=None):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=span)
    c = ws.cell(row=row, column=1, value=text)
    c.font = F_TITLE
    c.fill = PatternFill("solid", fgColor=NAVY)
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[row].height = 30
    if sub:
        ws.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=span)
        c = ws.cell(row=row + 1, column=1, value=sub)
        c.font = F_S
        c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

def header(ws, row, cols, fill=NAVY):
    for i, h in enumerate(cols, 1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = F_H
        c.fill = PatternFill("solid", fgColor=fill)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = BORDER
    ws.row_dimensions[row].height = 30

def row_cells(ws, row, vals, money_cols=(), pct_cols=(), bold=False, fill=None, wrap=False):
    for i, v in enumerate(vals, 1):
        c = ws.cell(row=row, column=i, value=v)
        c.font = F_B if bold else F_N
        c.border = BORDER
        c.alignment = Alignment(horizontal="left" if isinstance(v, str) else "right",
                                vertical="center", wrap_text=wrap)
        if i in money_cols:
            c.number_format = '#,##0.00'
        if i in pct_cols:
            c.number_format = '0.0%'
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)

# ---------- sheet 0: cover ----------
ws = wb.active
ws.title = "00-灏侀潰涓庡彛寰?
ws.sheet_view.showGridLines = False
style_sheet(ws, [18, 22, 22, 22, 22, 30])
title(ws, 1, "AI 鎴愭湰绠℃帶 路 鍛ㄥ璐︽ā鏉夸笌棣栨瀵硅处锛圱0锛?, 6,
      "缂栧埗锛氶甯储鍔″畼锛圕FO锛夈€€鏃ユ湡锛?026-11-24銆€瀵硅处鎴锛?2/01 18:00銆€渚濇嵁锛氳€佹澘 11/24 19:43 鎴愭湰绠℃帶浠ゃ€侀樋绛?19:49 閮ㄩ棬涓嬪彂绋?)
r = 4
ws.cell(row=r, column=1, value="涓€銆佹帶鍒舵€婚锛堝钩鍙板疄璐︼紝鍞竴鏉冨▉鍙ｅ緞锛?).font = F_B
r += 1
header(ws, r, ["鎸囨爣", "鏁板€?, "鍙ｅ緞/璇存槑", "", "", ""])
r += 1
for label, val, note, fmt in [
    ("褰撳墠浣欓", P["balance"], "DeepSeek 骞冲彴锛?026-11-24 19:25锛圙MT锛夛紱涔嬪悗鏈鏍?, '#,##0.00'),
    ("鏈湀瀹炶处锛?1/1鈥?1/24锛?, P["mtd"], f'{P["mtd_req"]:,} 娆¤姹?/ {P["mtd_tok"]/1e8:.1f} 浜?tokens', '#,##0.00'),
    ("杩?7 澶╁疄璐?, P["d7"], f'{P["d7_req"]:,} 娆¤姹?/ {P["d7_tok"]/1e8:.1f} 浜?tokens', '#,##0.00'),
    ("绱娑堣垂", P["cum"], "寮€鎴蜂互鏉?, '#,##0.00'),
]:
    ws.cell(row=r, column=1, value=label).font = F_N
    c = ws.cell(row=r, column=2, value=val)
    c.font = F_B
    c.number_format = fmt
    c.border = BORDER
    ws.cell(row=r, column=1).border = BORDER
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=6)
    c = ws.cell(row=r, column=3, value=note)
    c.font = F_S
    c.alignment = Alignment(wrap_text=True, vertical="center")
    r += 1

r += 1
ws.cell(row=r, column=1, value="浜屻€佹湰娆＄粨璁猴紙T0锛?).font = F_B
r += 1
conclusions = [
    ("1. 浣欓鍙绾?3 灏忔椂", f"浣欓 楼{P['balance']:.2f}锛涜繎涓ゆ棩鎬绘秷鑰?楼{TOTAL_2D:.2f}/2 澶?= 楼{TOTAL_2D/2:.2f}/澶┿€傚厖鍊?楼3,000 鏈墽琛岋紝蹇呴』鑰佹澘浠婃櫄绛惧瓧骞舵搷浣溿€?, RED),
    ("2. 鍛ㄥ潎鐪嬩技鍚堣锛岄€熺巼宸茶秴 55%", f"鍩虹嚎鍛?楼{P['d7']:.2f}锛堟棩鍧?楼{P['d7']/7:.2f}锛夛紝浣嗚繎涓ゆ棩閫熺巼 楼{TOTAL_2D/2:.2f}/澶╋紝鍛ㄥ寲 楼{RATE_WEEK:.0f}锛屽姣斿懆棰勭畻 楼700 瓒?楼{RATE_WEEK-700:.0f}锛?{(RATE_WEEK/700-1)*100:.0f}%锛夈€?, YELLOW),
    ("3. 鍥涢儴闂ㄥ彧鍗?MengBot 璐﹀崟 52.5%", f"鍥涢儴闂ㄥ懆鎴愭湰 楼{sum(dept_week(d) for d in ['chatbot 寮€鍙戠粍','Q缇ゅ€肩彮','MengBot 浜у搧涓庡钩鍙伴儴','宸ヤ笟涓?MES']):.2f}锛汫eneral 楼{dept_week('General锛堢鐞?鍏叡锛?):.2f}锛?8.4%锛夈€佹湭鍏ュ唽 楼{dept_week('鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級'):.2f}锛?7.0%锛夋槸娌荤悊鐩插尯銆?, LIGHT),
    ("4. 骞冲彴瀹炶处涓庢湰鍦板綊鍥犲樊 -6.5%", f"骞冲彴鏈湀 楼{P['mtd']:.2f}锛涙湰鍦?dsh 楼1,278.00 + MengBot 楼{MENG_WEEK:.2f} = 楼{1278+MENG_WEEK:.2f}锛屽樊 楼{1278+MENG_WEEK-P['mtd']:.2f}锛?6.5%锛夛紝鍦?卤10% 瀹瑰樊鍐呫€?, GREEN),
    ("5. 浜旀潬鏉嗙洰鏍囧彲瑕嗙洊缂哄彛", f"褰撳墠鎬绘湀鍖?楼{RATE_WEEK*30/7:.0f}锛涙棩闂搁棬 楼100 瀵瑰簲鏈?楼3,000锛岄渶鐮?楼{RATE_WEEK*30/7-3000:.0f}锛坽(1-3000/(RATE_WEEK*30/7))*100:.0f}%锛夛紱浜旀潬鏉嗙洰鏍?楼1,970锛岃鐩栫己鍙ｃ€?, GREEN),
    ("6. 瑁佸憳鏈韩涓嶆槸涓昏鐪侀挶椤?, f"14 浜哄缓璁悕鍗曞綋鍓嶉€熺巼鏈堝寲浠?楼{CUT_MRUN:.0f}锛堟寜鍛?楼{CUT_MWEEK:.0f}锛夛紱澶氭暟宸茶嚜鐒跺仠鐢ㄣ€傜渷閽辩殑 90% 鍦ㄤ簲鏉犳潌锛屼笉鍦ㄤ汉澶淬€?, LIGHT),
]
for t, txt, color in conclusions:
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    c = ws.cell(row=r, column=1, value=t)
    c.font = F_B
    c.fill = PatternFill("solid", fgColor=color)
    c.alignment = Alignment(vertical="center")
    c.border = BORDER
    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    c = ws.cell(row=r, column=1, value=txt)
    c.font = F_N
    c.alignment = Alignment(wrap_text=True, vertical="top")
    c.border = BORDER
    ws.row_dimensions[r].height = 34
    r += 1

r += 1
ws.cell(row=r, column=1, value="涓夈€佸彛寰勶紙蹇呴』鎸夋璇昏〃锛?).font = F_B
r += 1
notes = [
    "骞冲彴璐﹀崟 = DeepSeek Usage 椤靛疄璐︼紝GMT 鏃ュ垏锛屾暟鎹欢杩?鈮? 鍒嗛挓锛涙湰琛ㄥ敮涓€鏉冨▉鎬婚銆?,
    "閮ㄩ棬/bot 閲戦 = 鏈湴褰掑洜鍒嗘憡锛屼笉鏄钩鍙板紑绁ㄩ噾棰濄€傚仛娉曪細鎸?token 鐢ㄩ噺涓庡畼鏂圭墝浠烽噸绠?cost锛屽啀鎸夋瘮渚嬬缉鏀惧埌骞冲彴宸查獙璇佺殑閫氶亾瀹為檯锛圡engBot 杩?鏃?楼353.54锛夈€?,
    "璋冪敤閲?= agent 鍥炲悎鏁帮紱妯″瀷姝ユ暟 = 瀹為檯妯″瀷璋冪敤娆℃暟銆傚钩鍙扳€滆姹傛暟鈥濇妸涓€娆″伐鍏峰惊鐜媶鎴愬娆¤姹傦紝涓よ€呬笉鍙洿鎺ュ姣旓紝鏁呭苟鍒楀睍绀恒€?,
    "姹囩巼 1 USD = 7.1 CNY锛涙部鐢?v1.0 鏂规鍙ｅ緞銆傚嘲鏃?= 宸ヤ綔鏃ュ寳浜?09:00鈥?2:00銆?4:00鈥?8:00锛屽崟浠?2 鍊嶃€?,
    "鈥滄湭鍏ュ唽/鏃犲垎缁勨€濇寚鏈懆鏈夋秷鑰椼€佷絾涓嶅湪 30 浜鸿姳鍚嶅唽鐨?bot锛堥樋妫犮€侀樋閿愩€侀椈绗涚瓑 12 涓級锛屼笉鏄凡纭鍍靛案锛涢渶 12/01 鍓嶆牳瀹炲綊灞炪€?,
    "鐩爣 -楼1,970/鏈?浠ヨ繎涓ゆ棩宄伴€熸湀鍖栦负鍩烘暟锛涗笉鏄凡瀹炵幇鑺傜渷銆傛墍鏈夆€滃凡瀹炵幇鈥濆湪楠岃瘉鍓嶄竴寰嬭 0銆?,
]
for n in notes:
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    c = ws.cell(row=r, column=1, value="路 " + n)
    c.font = F_N
    c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[r].height = 28
    r += 1

r += 1
ws.cell(row=r, column=1, value="鍥涖€佹暟鎹潵婧?).font = F_B
r += 1
for src in [
    "DeepSeek Usage 椤碉細鏈湀/杩?澶?绱/浣欓/鍒嗗瘑閽ワ紙19:25 璇诲彇锛岃 DeepSeek-璐圭敤绠℃帶鏂规-v1.0.md锛?,
    r"MengBot 鐢ㄩ噺鍙拌处锛欳:\Users\Administrator\.mengbot\usage\2026-11.jsonl锛?38 鍥炲悎锛?1/18鈥?4锛?,
    r"dsh 浼氳瘽璐﹀崟锛歴essions-cost2.txt锛堟寜璋冪敤鏃跺埢璁′环锛屽钩鍙版瘮瀵瑰亸宸?1.5%锛?,
    "鑺卞悕鍐屼笌鍒嗙粍锛歜ots.json / usage_bot_totals.csv锛?0 浜猴紝19:49 蹇収锛?,
    "鎴愭湰绠℃帶浠や笌瑁佸憳寤鸿锛歴taging/docs/ops/2026-11-24-cost-control-and-org.md",
]:
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    c = ws.cell(row=r, column=1, value="路 " + src)
    c.font = F_S
    c.alignment = Alignment(wrap_text=True)
    r += 1

# ---------- sheet 1: weekly template ----------
ws = wb.create_sheet("01-鍛ㄥ璐︽ā鏉?)
ws.sheet_view.showGridLines = False
style_sheet(ws, [20, 26, 21, 10, 10, 14, 11, 12, 12, 11, 10, 9, 34, 26])
title(ws, 1, "鍛ㄥ璐︽ā鏉匡紙姣忓懆涓€濉紝鎸夊疄闄呰处鍗曪級", 14,
      "T0 鍩虹嚎鍛細2026-11-18 鑷?11-24锛堥椄闂ㄧ敓鏁堝墠锛屼笉鑰冩牳锛夈€€锝溿€€W1锛?026-11-25 鑷?12-01锛?2/01 18:00 鍓嶄氦锛?)
r = 4
ws.cell(row=r, column=1, value="A. 閮ㄩ棬姹囨€?).font = F_B
r += 1
header(ws, r, ["閮ㄩ棬", "bot 鏁?, "鍥炲悎", "妯″瀷姝ユ暟", "杈撳叆 tokens", "杈撳嚭 tokens", "瀹為檯璐﹀崟鍒嗘憡 楼", "W1 鍛ㄩ绠?楼", "宸紓 楼", "宸紓鐜?, "闂搁棬", "鐘舵€?, "宸紓鍘熷洜", "璇佹嵁/鍑瘉"])
r += 1
dept_first = r
TOT = dict(turns=0, steps=0, inp=0, out=0, week=0.0, budget=0.0)
for display, key in DEPTS:
    a = D["by_dept"].get(key, {})
    bots_n = len([b for b in D["by_bot"] if b["dept"] == display])
    w = dept_week(display)
    bud = BUDGET[display]
    diff = w - bud
    rate = diff / bud if bud else 0
    status = "鍩虹嚎锛屼笉鑰冩牳" if display != "鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級" else "鍐荤粨锛岄渶鏍稿疄"
    fill = None
    if display == "鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級":
        fill = RED
    row_cells(ws, r, [display, bots_n, a.get("turns", 0), a.get("steps", 0), a.get("inp", 0), a.get("out", 0),
                      round(w, 2), round(bud, 2), round(diff, 2), rate, "鏃ヂ?00/鍗昩ot楼30", status,
                      "鍩虹嚎鏈熸棤棰勭畻锛沇1 鎸夐€熺巼鍘?36%" if display != "鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級" else "12 涓湭鍏ュ唽 bot锛岃繎涓ゆ棩浠?楼1.50",
                      "ledger_baseline.json"], money_cols=(7, 8, 9), pct_cols=(10,), fill=fill, wrap=True)
    TOT["turns"] += a.get("turns", 0); TOT["steps"] += a.get("steps", 0)
    TOT["inp"] += a.get("inp", 0); TOT["out"] += a.get("out", 0)
    TOT["week"] += w; TOT["budget"] += bud
    r += 1
row_cells(ws, r, ["鍚堣", "", TOT["turns"], TOT["steps"], TOT["inp"], TOT["out"], round(TOT["week"], 2),
                  round(TOT["budget"], 2), round(TOT["week"] - TOT["budget"], 2),
                  (TOT["week"] - TOT["budget"]) / TOT["budget"] if TOT["budget"] else 0,
                  "鈥?, "瀵硅处", f"骞冲彴杩?澶?楼{P['d7']:.2f}锛涙湰鍦板垎鎽?楼{MENG_WEEK:.2f}", ""],
          money_cols=(7, 8, 9), pct_cols=(10,), bold=True, fill=GREY)
r += 2

ws.cell(row=r, column=1, value="B. bot 鏄庣粏锛堟寜瀹為檯鍒嗘憡鎺掑簭锛沇1 棰勭畻 = 閮ㄩ棬棰勭畻 脳 杩戜袱鏃ュ崰姣旓級").font = F_B
r += 1
header(ws, r, ["閮ㄩ棬", "bot", "鍥炲悎", "妯″瀷姝ユ暟", "杈撳叆 tokens", "杈撳嚭 tokens", "瀹為檯鍒嗘憡 楼", "鍗昩ot鏃ラ椄闂?, "鏈€澶у崟鏃?楼", "瓒呴椄闂?, "W1 鍛ㄩ绠?楼", "鍗犻儴闂ㄦ瘮", "澶囨敞", "璇佹嵁"])
r += 1
bot_first = r
for b in D["by_bot"]:
    bw = b["cny"] * FW
    bud = BOT_BUDGET.get(b["bot"], 0.0)
    mx, mxday = BOT_MAXDAY.get(b["bot"], (0, ""))
    over = "鏄? if mx > 30 else ""
    dept_l2_total = dept_l2(next((d for d, k in DEPTS if d == b["dept"]), "")) if b["dept"] else 0
    l2b = sum(x["cny"] for x in D["last2_by_bot"] if x["bot"] == b["bot"]) * F2
    share = l2b / dept_l2_total if dept_l2_total else 0
    note = "杩戜袱鏃ユ棤璋冪敤锛學1 鍐荤粨" if l2b == 0 else ("寰呰锛岀瀛楀墠淇濈暀" if b["bot"] in [c[0] for c in CUTS] else "")
    row_cells(ws, r, [b["dept"], b["bot"], b["turns"], b["steps"], b["inp"], b["out"], round(bw, 2),
                      "楼30/澶?, round(mx, 2), over, round(bud, 2), share, note, "bot_daily"],
              money_cols=(7, 9, 11), pct_cols=(12,), wrap=True,
              fill=RED if over == "鏄? else (GREY if l2b == 0 else None))
    r += 1
ws.freeze_panes = ws.cell(row=bot_first, column=3)
ws.auto_filter.ref = f"A{bot_first-1}:N{r-1}"

r += 2
ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=14)
c = ws.cell(row=r, column=1, value="濉〃瑙勫垯锛氭瘡鍛ㄤ竴 09:00 鍓嶏紝鍚勯儴闂ㄦ妸涓婁竴鑷劧鍛紙鍛ㄤ簩鑷冲懆涓€锛夌殑璐﹀崟鎴浘/瀵煎嚭浜?CFO锛汣FO 鍙骞冲彴瀹炶处锛岄儴闂ㄨ嚜鎶ユ暟鍙仛褰掑洜銆傚樊寮?>10% 蹇呴』鍐欏師鍥狅紱瓒呴椄闂ㄩ」褰撳ぉ鎶ュ皬姊︼紝>楼200 鎴栨湀绱 90% 鎶ヨ€佹澘銆?)
c.font = F_S
c.alignment = Alignment(wrap_text=True)
ws.row_dimensions[r].height = 34

# ---------- sheet 2: baseline ----------
ws = wb.create_sheet("02-鍥涢儴闂ㄥ熀绾?)
ws.sheet_view.showGridLines = False
style_sheet(ws, [24, 9, 8, 13, 12, 13, 13, 13, 12, 12, 12])
title(ws, 1, "鍥涢儴闂ㄦ垚鏈熀绾匡紙2026-11-18 鑷?11-24锛?, 11,
      f"骞冲彴杩?澶╁疄璐?楼{P['d7']:.2f}锛汳engBot 鍙綊鍥?楼{MENG_WEEK:.2f}锛坽MENG_WEEK/P['d7']*100:.1f}%锛夛紱dsh 鍏变韩閫氶亾 楼{DSH_WEEK:.2f}锛坽DSH_WEEK/P['d7']*100:.1f}%锛屾湭鎸夐儴闂ㄥ綊灞烇級")
r = 4
header(ws, r, ["閮ㄩ棬", "bots", "鍥炲悎", "妯″瀷姝ユ暟", "杈撳叆 tokens", "杈撳嚭 tokens", "鍛ㄦ垚鏈?楼", "鍗犳瘮", "杩戜袱鏃?楼", "鏈堝寲閫熺巼 楼", "W1 棰勭畻 楼"])
r += 1
for display, key in DEPTS:
    a = D["by_dept"].get(key, {})
    w = dept_week(display)
    l2 = dept_l2(display)
    row_cells(ws, r, [display, len([b for b in D["by_bot"] if b["dept"] == display]), a.get("turns", 0), a.get("steps", 0),
                      a.get("inp", 0), a.get("out", 0), round(w, 2), w / MENG_WEEK if MENG_WEEK else 0,
                      round(l2, 2), round(l2 / 2 * 30, 0), round(BUDGET[display], 2)],
              money_cols=(7, 9, 10, 11), pct_cols=(8,),
              fill=RED if display == "鏈叆鍐?鏃犲垎缁勶紙寰呮牳瀹烇級" else None)
    r += 1
row_cells(ws, r, ["MengBot 鍚堣", "", D["week_total"]["turns"], D["week_total"]["steps"], D["week_total"]["inp"],
                  D["week_total"]["out"], round(MENG_WEEK, 2), 1.0, round(MENG_2D, 2), round(MB, 0), round(sum(BUDGET.values()), 2)],
          money_cols=(7, 9, 10, 11), pct_cols=(8,), bold=True, fill=GREY)
r += 2
ws.cell(row=r, column=1, value="鍥涢儴闂ㄥ皬璁?).font = F_B
four = ["chatbot 寮€鍙戠粍", "Q缇ゅ€肩彮", "MengBot 浜у搧涓庡钩鍙伴儴", "宸ヤ笟涓?MES"]
four_w = sum(dept_week(d) for d in four)
four_l2 = sum(dept_l2(d) for d in four)
row_cells(ws, r, ["鍥涢儴闂ㄥ悎璁?, "", "", "", "", "", round(four_w, 2), four_w / MENG_WEEK, round(four_l2, 2), round(four_l2 / 2 * 30, 0), round(sum(BUDGET[d] for d in four), 2)],
          money_cols=(7, 9, 10, 11), pct_cols=(8,), bold=True, fill=GREEN)
r += 1
ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=11)
c = ws.cell(row=r, column=1, value=f"鍥涢儴闂ㄥ崰 MengBot 楼{MENG_WEEK:.2f} 鐨?{four_w/MENG_WEEK*100:.1f}%锛汫eneral锛堝皬姊?CFO锛夊崰 {dept_week('General锛堢鐞?鍏叡锛?)/MENG_WEEK*100:.1f}%锛涙湭鍏ュ唽鍗?{ZOMBIE_WEEK/MENG_WEEK*100:.1f}%銆傚洓閮ㄩ棬涓嶆槸璐﹀崟涓讳綋锛屾不鐞嗗繀椤昏鐩?General 涓庢湭鍏ュ唽銆?)
c.font = F_S
c.alignment = Alignment(wrap_text=True)
ws.row_dimensions[r].height = 30
r += 2

ws.cell(row=r, column=1, value="鎸夋棩璧板娍锛堝垎鎽?楼锛屽寳浜椂闂达級").font = F_B
r += 1
header(ws, r, ["鏃ユ湡", "MengBot 楼", "dsh 楼", "鍚堣 楼", "鏃ラ椄闂?楼100", "瓒呴椄闂?楼"])
r += 1
for day in sorted(D["daily_total_cny"]):
    meng = D["daily_total_cny"][day]
    dsh = 0.0
    for line in open(r"C:\Users\Administrator\.mengbot\task-workspaces\4bd36075-6a3c-4759-93d9-fe715888e55d\84ca0517-5f54-4b5b-a623-320bab21ef80\sessions-cost2.txt", encoding="utf-8"):
        p = line.rstrip("\n").split("\t")
        if len(p) >= 8 and p[0] == day and p[1] == "dsh":
            dsh = float(p[7]) * 7.1
    total = meng + dsh
    row_cells(ws, r, [day, round(meng, 2), round(dsh, 2), round(total, 2), 100, round(max(0, total - 100), 2)],
              money_cols=(2, 3, 4, 5, 6), fill=RED if total > 100 else None)
    r += 1
r += 1
ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=11)
c = ws.cell(row=r, column=1, value="娉細MengBot 鍒椾负骞冲彴宸查獙璇侀€氶亾鎬婚 楼353.54 鐨勬寜鏃ュ垎鎽婏紱dsh 鍒楀彇鑷細璇濊处鍗曘€?1/20銆?1/23銆?1/24 鍚堣宸茶秴 楼100锛屼絾闂搁棬 11/24 19:43 鎵嶇敓鏁堬紝鍧囧睘杩芥函锛屼笉浣滃缃氾紝鍙綔鍩虹嚎銆?)
c.font = F_S
c.alignment = Alignment(wrap_text=True)
ws.row_dimensions[r].height = 30

# ---------- sheet 3: levers ----------
ws = wb.create_sheet("03-浜旀潬鏉嗚窡韪?)
ws.sheet_view.showGridLines = False
style_sheet(ws, [30, 14, 14, 12, 12, 12, 10, 44, 14, 12, 10])
title(ws, 1, "浜旀潬鏉嗚窡韪紙鐩爣 -楼1,970/鏈堬級", 11,
      f"鍩虹嚎锛氳繎涓ゆ棩锛?1/23鈥?4锛塎engBot 鏈堝寲 楼{MB:.0f}锛涚洰鏍囦互宄伴€熸湀鍖?楼{RATE_WEEK*30/7:.0f} 涓哄熀鏁般€傚凡瀹炵幇涓€寰嬭 0锛岄獙璇佸悗鍐嶇‘璁ゃ€?)
r = 4
header(ws, r, ["鏉犳潌", "鐜扮姸鍩虹嚎 楼/鏈?, "鐩爣 楼/鏈?, "鐩爣鍗犲熀绾?, "宸插疄鐜?楼/鏈?, "鍓╀綑 楼/鏈?, "杩涘害", "鍙ｅ緞/鍔ㄤ綔", "璐熻矗浜?, "鎴", "鐘舵€?])
r += 1
tot_base = tot_target = 0.0
for lv in LEVERS:
    tot_base += lv["base"]
    tot_target += lv["target"]
    row_cells(ws, r, [lv["name"], round(lv["base"], 0), lv["target"], lv["target"] / lv["base"] if lv["base"] else 0,
                      0, lv["target"], 0, lv["rule"], lv["owner"], lv["due"], "鏈獙璇?],
              money_cols=(2, 3, 5, 6), pct_cols=(4, 7), wrap=True)
    r += 1
row_cells(ws, r, ["鍚堣", round(tot_base, 0), tot_target, tot_target / tot_base if tot_base else 0, 0, tot_target, 0,
                  "鐩爣瑕嗙洊褰撳墠缂哄彛锛埪?,664锛?, "CFO", "2026-12-01", "鏈獙璇?],
          money_cols=(2, 3, 5, 6), pct_cols=(4, 7), bold=True, fill=GREY)
r += 2
for txt in [
    "1) 浜掓淳锛氳繎涓ゆ棩 bot 瑙﹀彂鍗?66.2%锛屾湀鍖?楼2,631锛涢檺娣卞害=1銆佸悓浠诲姟鈮? bot锛岀洰鏍?-楼700 鐩稿綋浜庣爫 27%銆?,
    "2) 涓婁笅鏂囷細>400k 鍥炲悎 71/477锛?4.9%锛夛紝鍗村崰 32.9% 鎴愭湰锛涘帇缂╀竴鍗婂嵆 -楼653锛岀洰鏍?-楼600 鍙揪銆?,
    "3) 宄拌胺锛氳繎涓ゆ棩宄版椂鍗?42.5%锛屽叏杩侀潪宄扮渷涓€鍗婂嘲鏃舵垚鏈?= 楼844锛涚洰鏍?-楼350 淇濆畧銆?,
    "4) 妯″瀷锛歷4-pro 鍗?19.6%锛堟湀鍖?楼781锛夛紱鍙暀宸ユ帶鍚庣鐧藉悕鍗曪紝鐩爣 -楼120 鐩稿綋浜庣爫 15%銆?,
    "5) 鍍靛案锛氭湭鍏ュ唽鏈懆 楼87.63锛堟湀鍖?楼375锛夛紝浣嗚繎涓ゆ棩浠?楼1.50锛涜嫢宸茶嚜鐒跺仠鐢紝姝ゆ潬鏉嗕笉鑳介噸澶嶈鐪併€?,
    "缁撹锛氱洰鏍囧悎璁″彲瑕嗙洊缂哄彛锛屼絾 5 鍙锋潬鏉嗛渶鍏堝鏍革紱鐪熸钀藉湴闈?1鈥? 鍙凤紙鍚堣 -楼1,770锛夛紝5 鍙蜂綔涓虹紦鍐层€?,
]:
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=11)
    c = ws.cell(row=r, column=1, value="路 " + txt)
    c.font = F_S
    c.alignment = Alignment(wrap_text=True)
    ws.row_dimensions[r].height = 26
    r += 1

# ---------- sheet 4: reconciliation ----------
ws = wb.create_sheet("04-棣栨瀵硅处宸紓")
ws.sheet_view.showGridLines = False
style_sheet(ws, [30, 16, 16, 12, 40])
title(ws, 1, "棣栨瀵硅处宸紓琛紙骞冲彴瀹炶处 vs 鏈湴褰掑洜锛?, 5,
      "骞冲彴鍙ｅ緞锛欴eepSeek Usage 椤碉紝GMT 鏃ュ垏锛涙湰鍦帮細dsh 浼氳瘽璐﹀崟 + MengBot 鐢ㄩ噺鍙拌处閲嶇畻銆傚宸?卤10%銆?)
r = 4
ws.cell(row=r, column=1, value="A. 鎺у埗鎬婚").font = F_B
r += 1
header(ws, r, ["鍙ｅ緞", "骞冲彴瀹炶处 楼", "鏈湴褰掑洜 楼", "宸紓", "璇存槑"])
r += 1
recon = [
    ("鏈湀锛?1/1鈥?1/24锛?, P["mtd"], 1278.00 + MENG_WEEK, "dsh 楼1,278.00 + MengBot 楼353.54锛涘樊 -6.5%锛屽湪 卤10% 鍐?),
    ("杩?7 澶╋紙11/18鈥?4锛?, P["d7"], DSH_WEEK + MENG_WEEK, f"dsh 楼{DSH_WEEK:.2f} + MengBot 楼{MENG_WEEK:.2f}锛涘樊 {((DSH_WEEK+MENG_WEEK)/P['d7']-1)*100:+.2f}%"),
]
for label, plat, loc, note in recon:
    row_cells(ws, r, [label, plat, round(loc, 2), round(loc - plat, 2), note], money_cols=(2, 3, 4), wrap=True)
    r += 1
r += 1
ws.cell(row=r, column=1, value="B. 鎸夊瘑閽ワ紙骞冲彴鏈湀瀹炶处锛?).font = F_B
r += 1
header(ws, r, ["瀵嗛挜", "閲戦 楼", "鍗犳瘮", "", "澶囨敞"])
r += 1
for name, amt, pct in BY_KEY:
    row_cells(ws, r, [name, amt, pct, "", "codex / 鏃?harness 宸插垹锛屾湰鏈堜粛璁¤垂 楼85.42锛?.9%锛夛紝纭鏃犳柊璋冪敤"], money_cols=(2,), pct_cols=(3,), wrap=True)
    r += 1
r += 1
ws.cell(row=r, column=1, value="C. 鎸夐€氶亾锛堟湰鍦板綊鍥狅紝鏈湀锛?).font = F_B
r += 1
header(ws, r, ["閫氶亾", "閲戦 楼", "鍗犳瘮", "", "璇存槑"])
r += 1
row_cells(ws, r, ["dsh锛堢洿鎺ヨ窇锛?, 1278.00, 1278.00 / (1278.00 + MENG_WEEK), "", "鏈寜閮ㄩ棬褰掑睘锛涘惈灏忔ⅵ/CFO/寮€鍙戣皟璇?], money_cols=(2,), pct_cols=(3,), wrap=True); r += 1
row_cells(ws, r, ["MengBot", round(MENG_WEEK, 2), MENG_WEEK / (1278.00 + MENG_WEEK), "", "宸叉寜閮ㄩ棬/bot 鍒嗘憡锛堟湰鍐?02/01 琛級"], money_cols=(2,), pct_cols=(3,), wrap=True); r += 1
r += 1

ws.cell(row=r, column=1, value="D. 瓒呴椄闂ㄩ」锛堝熀绾挎湡锛岃拷婧級").font = F_B
r += 1
header(ws, r, ["鏃ユ湡/瀵硅薄", "瀹為檯 楼", "闂搁棬 楼", "瓒呭嚭 楼", "鍘熷洜/澶勭悊"])
r += 1
for day, total in OVER_GATE_DAYS:
    row_cells(ws, r, [f"{day} 鍏ㄦ棩鍚堣", total, 100, round(total - 100, 2),
                      "闂搁棬 11/24 19:43 鐢熸晥锛涙鍓嶄笉杩芥函锛?1/25 璧锋寜鏃ユ嫤鎴?], money_cols=(2, 3, 4), fill=RED, wrap=True)
    r += 1
for bot, day, val in OVER_GATE_BOTS[:12]:
    row_cells(ws, r, [f"{day} 路 {bot}", val, 30, round(val - 30, 2), "鍗?bot 鏃ラ椄闂紱鍩虹嚎鏈熻拷婧紝W1 璧疯秴闄愯浆瀹℃壒"], money_cols=(2, 3, 4), wrap=True)
    r += 1
if len(OVER_GATE_BOTS) > 12:
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    c = ws.cell(row=r, column=1, value=f"鍙︽湁 {len(OVER_GATE_BOTS)-12} 涓?bot-day 瓒?楼30锛屾槑缁嗚 CSV銆?)
    c.font = F_S
    r += 1
r += 1
ws.cell(row=r, column=1, value="E. 宸紓鍘熷洜娓呭崟锛堟寜褰卞搷鎺掑簭锛?).font = F_B
r += 1
for txt in [
    f"1) 鏃ュ垏涓庣獥鍙ｏ細骞冲彴 GMT 鏃ュ垏锛屾湰鍦板寳浜棩鍒囷紱杩?澶╃獥鍙ｈ竟鐣屽樊绾?楼9.5锛?.4%锛夈€?,
    f"2) 缂撳瓨鍛戒腑鍙ｅ緞锛欽SONL 鐨?cachedInput 鍦?11/20鈥?2 鏈夋紡鎶ワ紝鐩存帴璇?costUsd 浼氶珮浼?2鈥? 鍊嶏紱鏈唽鏀逛负鎸?token 閲嶇畻骞剁缉鏀惧埌宸查獙璇侀€氶亾棰濄€?,
    f"3) 姹囩巼锛氱粺涓€ 7.1锛涘钩鍙颁互 USD 璁′环锛屼汉姘戝竵鐗屼环娉㈠姩 鈮?%銆?,
    f"4) 澶辫触/閲嶈瘯璋冪敤锛氭湰鍦颁細璇濇棩蹇楀彧璁版垚鍔熷洖鍚堬紝骞冲彴鎸夎姹傝璐癸紱杩欐槸鏈湴鐣ヤ綆鐨勪富鍥犮€?,
    f"5) 鏈叆鍐?bot锛?2 涓?ID 涓嶅湪 30 浜鸿姳鍚嶅唽锛屾湰鍛?楼{ZOMBIE_WEEK:.2f}锛涘綊灞炴湭瀹氾紝12/01 鍓嶆牳瀹炪€?,
    f"6) 鍒嗘憡璇樊锛氶儴闂ㄩ噾棰?= 閫氶亾瀹為檯 脳 token 鎴愭湰鍗犳瘮锛屽崟閮ㄩ棬璇樊浼拌 卤10%锛涗笉鐢ㄤ簬瀵瑰缁撶畻锛屽彧鐢ㄤ簬鍐呴儴鑰冩牳銆?,
]:
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    c = ws.cell(row=r, column=1, value=txt)
    c.font = F_N
    c.alignment = Alignment(wrap_text=True)
    ws.row_dimensions[r].height = 30
    r += 1

# ---------- sheet 5: gates ----------
ws = wb.create_sheet("05-闂搁棬涓庣瀛?)
ws.sheet_view.showGridLines = False
style_sheet(ws, [22, 16, 14, 40, 18])
title(ws, 1, "闂搁棬銆佸鎵逛笌绛惧瓧鐧昏", 5, "鑰佹澘 2026-11-24 19:43 浠わ紱鍏呭€?鏂板瀵嗛挜涓€寰嬭€佹澘绛撅紝CFO 鍙櫥璁般€佷笉浠ｄ粯銆?)
r = 4
header(ws, r, ["浜嬮」", "闃堝€?, "褰撳墠鐘舵€?, "璇存槑", "璐ｄ换浜?])
r += 1
gates = [
    ("鍏呭€?, "楼3,000", "鏈墽琛?, f"浣欓 楼{P['balance']:.2f}锛?9:25锛夛紱鎸?楼{TOTAL_2D/2:.2f}/澶╋紝绾?3 灏忔椂瑙佸簳銆傝€佹澘浠婃櫄鎿嶄綔銆?, "鑰佹澘"),
    ("浣欓鍛婅", "楼500 / 楼200", "鏈紑鍚?, "涓ょ骇鍛婅锛涗綆浜?楼200 鍚屾椂闄愭祦闈炴牳蹇?bot銆?, "鑰佹澘"),
    ("鏃ラ绠?, "楼100/澶?, "宸茬敓鏁?11/24 19:43", f"11/24 宸插彂鐢?楼{TOTAL_BY_DAY.get('2026-11-24',0):.2f}锛堢敓鏁堝墠 楼117.80锛夛紝棣栨棩瓒?楼{max(0,TOTAL_BY_DAY.get('2026-11-24',0)-100):.2f}锛涗笉杩芥函銆?, "灏忔ⅵ"),
    ("鍗?bot 鏃ラ绠?, "楼30/澶?, "宸茬敓鏁?11/24 19:43", f"鍩虹嚎鏈?{len(OVER_GATE_BOTS)} 涓?bot-day 瓒呴檺锛屽潎杩芥函锛沇1 璧疯秴闄愯浆瀹℃壒銆?, "灏忔ⅵ"),
    ("鑷富鎵ц", "鍗曟棩 <楼100", "鐢熸晥", "瓒?80%锛埪?0锛夊厛鍛婅锛屼笉鑷姩鍋滄満銆?, "鍚?bot"),
    ("灏忔ⅵ瀹℃壒", "鍗曟棩 楼100鈥?00", "鐢熸晥", "浠呮牳蹇?bot锛涢渶璁板綍鐢ㄩ€斾笌棰勮鍥炴敹銆?, "灏忔ⅵ"),
    ("鑰佹澘瀹℃壒", "鍗曟棩 >楼200 鎴栨湀绱 90%", "鐢熸晥", "鏈?90% = 楼2,700锛堟寜 楼3,000 鏈堥绠楋級銆?, "鑰佹澘"),
    ("鏂板瀵嗛挜", "涓€寰?, "0 鏂板", "鏂板鍗崇锛涙棫 key 娓呯悊鍙﹁〃銆?, "鑰佹澘"),
    ("鏃у瘑閽ユ畫鐣?, "codex / 鏃?harness", "宸插垹锛屼粛璁¤垂", f"鏈湀宸茶 楼85.42锛?.9%锛夛紱纭鏃犳柊璋冪敤锛屼笉鍙洖鏀躲€?, "骞冲彴閮?),
]
for g in gates:
    row_cells(ws, r, list(g), wrap=True, fill=RED if ("鏈墽琛? in g[2] or "鏈紑鍚? in g[2]) else None)
    r += 1
r += 2
ws.cell(row=r, column=1, value="绛惧瓧鐧昏锛堝厖鍊?鏂板瀵嗛挜/瓒?楼200 鍗曟棩锛?).font = F_B
r += 1
header(ws, r, ["鏃ユ湡", "浜嬮」", "閲戦 楼", "鐢宠/鐢ㄩ€?, "鑰佹澘绛惧瓧"])
r += 1
for _ in range(6):
    for c in range(1, 6):
        cell = ws.cell(row=r, column=c)
        cell.border = BORDER
        cell.font = F_N
    r += 1

# ---------- sheet 6: org finance ----------
ws = wb.create_sheet("06-缁勭粐鐦﹁韩璐㈠姟娴嬬畻")
ws.sheet_view.showGridLines = False
style_sheet(ws, [6, 24, 26, 30, 14, 14, 14, 12, 26])
title(ws, 1, "缁勭粐鐦﹁韩锛?0鈫?6锛夎储鍔℃祴绠?路 寤鸿绋?, 9,
      "鍚嶅崟鏉ヨ嚜闃跨瓥 2026-11-24 19:49銆婃垚鏈鎺т护+缁勭粐鐦﹁韩寤鸿銆嬶紱鏈〃鍙仛鎴愭湰娴嬬畻锛屼笉鎵ц鍒犻櫎銆傚垹闄ら渶鑰佹澘閫愬悕绛惧瓧銆?)
r = 4
header(ws, r, ["#", "bot", "閮ㄩ棬", "鑱岃兘鍘诲悜", "鍛ㄦ垚鏈?楼", "鏈堝寲(杩?鏃? 楼", "鏈堝寲(褰撳墠閫熺巼) 楼", "鍗燤engBot", "鐘舵€?])
r += 1
for i, x in enumerate(CUT_ROWS, 1):
    row_cells(ws, r, [i, x["bot"], x["dept"], x["dest"], round(x["week"], 2), round(x["m_week"], 0), round(x["m_run"], 0),
                      x["share"], "寰呰€佹澘绛惧瓧" if x["m_run"] > 0 else "宸茶嚜鐒跺仠鐢?], money_cols=(5, 6, 7), pct_cols=(8,), wrap=True)
    r += 1
row_cells(ws, r, ["", "鍚堣 14 浜?, "", "", round(CUT_WEEK, 2), round(CUT_MWEEK, 0), round(CUT_MRUN, 0), CUT_WEEK / MENG_WEEK, ""],
          money_cols=(5, 6, 7), pct_cols=(8,), bold=True, fill=GREY)
r += 2
for txt in [
    f"鍏抽敭缁撹锛?4 浜哄綋鍓嶉€熺巼鏈堝寲浠?楼{CUT_MRUN:.0f}锛屾寜鍛ㄥ彛寰?楼{CUT_MWEEK:.0f}锛涘鏁?bot 宸茶嚜鐒跺仠鐢紝瑁佹挙鐨勭幇閲戣妭鐪佹湁闄愩€?,
    f"鐪熸鐨勯挶鍦ㄤ簲鏉犳潌锛?楼1,970/鏈堬級锛氫簰娲?-楼700銆佷笂涓嬫枃 -楼600銆佸嘲璋?-楼350銆佹ā鍨嬪垎绾?-楼120銆佸兊灏?-楼200銆?,
    f"瑁佸憳鐨勪环鍊间富瑕佹槸鍑忓皯鍗忚皟灞傜骇銆佸帇缂╀簰娲鹃摼鏉°€侀檷浣庢湭鏉ュ鍙戦闄╋紱涓嶈鎶婂畠褰撴垚 11 鏈堣处鍗曠殑姝㈣鎵嬫銆?,
    f"淇濈暀 16 浜虹殑韬吋澶氳亴鏂规瑙侀樋绛栧師鏂囩鍏妭锛涜储鍔℃剰瑙侊細淇濈暀宸ユ帶鍚庣鍞竴 v4-pro 鐧藉悕鍗曪紝淇濈暀浠ｇ爜瀹℃煡鍛樹互閬垮厤寮€鍙戣嚜瀹°€?,
    f"绛惧瓧鍓嶄笉鍒犮€佷笉鍋溿€佷笉鎺ョ锛涜鎾ゅ悗 2 鍛ㄥ苟琛岃瀵燂紝鍐嶅仠鏃?bot銆?,
]:
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=9)
    c = ws.cell(row=r, column=1, value="路 " + txt)
    c.font = F_N
    c.alignment = Alignment(wrap_text=True)
    ws.row_dimensions[r].height = 30
    r += 1

# save
xlsx = os.path.join(OUT, "01-鍛ㄥ璐︽ā鏉?v1.xlsx")
wb.save(xlsx)
print("saved", xlsx)

# ---------------- CSV ----------------
csv_path = os.path.join(OUT, "03-棣栨瀵硅处宸紓琛?csv")
with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["閮ㄩ棬", "bot", "鍥炲悎", "妯″瀷姝ユ暟", "杈撳叆tokens", "杈撳嚭tokens", "瀹為檯鍒嗘憡CNY", "W1棰勭畻CNY", "宸紓CNY", "宸紓鐜?, "鏈€澶у崟鏃NY", "瓒呭崟bot闂搁棬", "澶囨敞"])
    for b in D["by_bot"]:
        bw = b["cny"] * FW
        bud = BOT_BUDGET.get(b["bot"], 0.0)
        mx = BOT_MAXDAY.get(b["bot"], (0, ""))[0]
        l2b = sum(x["cny"] for x in D["last2_by_bot"] if x["bot"] == b["bot"]) * F2
        w.writerow([b["dept"], b["bot"], b["turns"], b["steps"], b["inp"], b["out"], round(bw, 2), round(bud, 2),
                    round(bw - bud, 2), round((bw - bud) / bud, 4) if bud else "", round(mx, 2), "鏄? if mx > 30 else "",
                    "杩戜袱鏃ユ棤璋冪敤锛學1鍐荤粨" if l2b == 0 else ("寰呰锛岀瀛楀墠淇濈暀" if b["bot"] in [c[0] for c in CUTS] else "")])
print("saved", csv_path)

# ---------------- Markdown ----------------
md = []
md.append("# 鍥涢儴闂ㄦ垚鏈熀绾?+ 棣栨瀵硅处锛圱0锛塡n")
md.append(f"**缂栧埗锛氶甯储鍔″畼锛圕FO锛夈€€鏃ユ湡锛?026-11-24銆€鏁版嵁鎴锛?9:25锛堝钩鍙帮級/ 20:05锛堟湰鍦板彴璐︼級**\n")
md.append("## 0. 涓€椤电粨璁篭n")
md.append(f"1. **浣欓 楼{P['balance']:.2f}锛岀害 3 灏忔椂瑙佸簳**锛涘厖鍊?楼3,000 鏈墽琛岋紝闇€鑰佹澘浠婃櫄绛惧瓧鎿嶄綔銆?)
md.append(f"2. **鍛ㄥ潎鐪嬬潃鍚堣銆侀€熺巼宸茶秴 55%**锛氬熀绾垮懆 楼{P['d7']:.2f}锛堟棩鍧?楼{P['d7']/7:.2f}锛夛紝杩戜袱鏃?楼{TOTAL_2D/2:.2f}/澶╋紝鍛ㄥ寲 楼{RATE_WEEK:.0f}锛屽懆棰勭畻 楼700銆?)
md.append(f"3. **鍥涢儴闂ㄥ彧鍗?MengBot 璐﹀崟 {sum(dept_week(d) for d in four)/MENG_WEEK*100:.1f}%**锛汫eneral 28.4%銆佹湭鍏ュ唽 17.0% 鏄洸鍖恒€?)
md.append(f"4. **骞冲彴瀹炶处 vs 鏈湴褰掑洜 -6.5%**锛埪P['mtd']:.2f} vs 楼{1278+MENG_WEEK:.2f}锛夛紝鍦?卤10% 瀹瑰樊鍐呫€?)
md.append(f"5. **浜旀潬鏉嗙洰鏍?楼1,970/鏈堬紝鍙鐩栫己鍙?楼{RATE_WEEK*30/7-3000:.0f}**锛涗絾鈥滃兊灏?-楼200鈥濋渶鍏堝鏍革紝杩戜袱鏃ユ畫鐣欎粎 楼{ZOMBIE_L2:.2f}銆?)
md.append(f"6. **瑁佸憳涓嶆槸涓昏鐪侀挶椤?*锛?4 浜哄綋鍓嶉€熺巼鏈堝寲浠?楼{CUT_MRUN:.0f}锛涢挶鍦ㄤ簲鏉犳潌锛屼笉鍦ㄤ汉澶淬€俓n")

md.append("## 1. 鎺у埗鎬婚锛堝钩鍙板疄璐︼級\n")
md.append("| 鍙ｅ緞 | 閲戦 | 璇锋眰鏁?| Tokens |")
md.append("|---|---:|---:|---:|")
md.append(f"| 鏈湀鑷充粖锛?1/1鈥?1/24锛?| 楼{P['mtd']:,.2f} | {P['mtd_req']:,} | {P['mtd_tok']/1e8:.1f} 浜?|")
md.append(f"| 杩?7 澶?| 楼{P['d7']:,.2f} | {P['d7_req']:,} | {P['d7_tok']/1e8:.1f} 浜?|")
md.append(f"| 绱娑堣垂 | 楼{P['cum']:,.2f} | 鈥?| 鈥?|")
md.append(f"| 褰撳墠浣欓 | 楼{P['balance']:,.2f} | 鈥?| 鈥?|\n")

md.append("## 2. 鍥涢儴闂ㄥ熀绾匡紙2026-11-18 鑷?11-24锛塡n")
md.append(f"MengBot 鍙綊鍥犳€婚 **楼{MENG_WEEK:.2f}**锛堝钩鍙拌繎 7 澶╃殑 {MENG_WEEK/P['d7']*100:.1f}%锛夛紱dsh 鍏变韩閫氶亾 楼{DSH_WEEK:.2f}锛坽DSH_WEEK/P['d7']*100:.1f}%锛夋湭鎸夐儴闂ㄥ綊灞炪€俓n")
md.append("| 閮ㄩ棬 | bots | 鍥炲悎 | 妯″瀷姝ユ暟 | 鍛ㄦ垚鏈?楼 | 鍗犳瘮 | 杩戜袱鏃?楼 | 鏈堝寲閫熺巼 楼 | W1 棰勭畻 楼 |")
md.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
for display, key in DEPTS:
    a = D["by_dept"].get(key, {})
    w = dept_week(display); l2 = dept_l2(display)
    md.append(f"| {display} | {len([b for b in D['by_bot'] if b['dept']==display])} | {a.get('turns',0)} | {a.get('steps',0)} | {w:,.2f} | {w/MENG_WEEK*100:.1f}% | {l2:,.2f} | {l2/2*30:,.0f} | {BUDGET[display]:,.0f} |")
md.append(f"| **鍥涢儴闂ㄥ皬璁?* |  |  |  | **{four_w:,.2f}** | **{four_w/MENG_WEEK*100:.1f}%** | **{four_l2:,.2f}** | **{four_l2/2*30:,.0f}** | **{sum(BUDGET[d] for d in four):,.0f}** |")
md.append(f"| **MengBot 鍚堣** |  | {D['week_total']['turns']} | {D['week_total']['steps']} | **{MENG_WEEK:,.2f}** | **100%** | **{MENG_2D:,.2f}** | **{MB:,.0f}** | **{sum(BUDGET.values()):,.0f}** |\n")
md.append("璇绘硶锛氬洓閮ㄩ棬鏄墽琛屼富浣擄紝浣嗕笉鏄处鍗曚富浣撱€侴eneral锛堝皬姊?CFO锛変笌鏈叆鍐?bot 鍚堣鍗?45.4%锛屼笉绾冲叆娌荤悊灏卞帇涓嶄綇鎬婚銆俓n")

md.append("## 3. 浜旀潬鏉嗙幇鐘朵笌鐩爣\n")
md.append(f"鍩烘暟锛氳繎涓ゆ棩 MengBot 鏈堝寲 **楼{MB:,.0f}**锛涘綋鍓嶆€绘湀鍖?**楼{RATE_WEEK*30/7:,.0f}**锛堝惈 dsh锛夈€傛棩闂搁棬 楼100 鈫?鏈?楼3,000锛岄渶鐮?**楼{RATE_WEEK*30/7-3000:,.0f}锛坽(1-3000/(RATE_WEEK*30/7))*100:.0f}%锛?*銆俓n")
md.append("| 鏉犳潌 | 鐜扮姸鍩虹嚎 楼/鏈?| 鐩爣 楼/鏈?| 鐩爣鍗犲熀绾?| 宸插疄鐜?| 鍙ｅ緞 | 璐熻矗浜?| 鎴 |")
md.append("|---|---:|---:|---:|---:|---|---|---|---|")
for lv in LEVERS:
    md.append(f"| {lv['name']} | {lv['base']:,.0f} | {lv['target']} | {lv['target']/lv['base']*100 if lv['base'] else 0:.0f}% | 0 | {lv['rule']} | {lv['owner']} | {lv['due']} |")
md.append(f"| **鍚堣** | **{tot_base:,.0f}** | **{tot_target}** | **{tot_target/tot_base*100:.0f}%** | **0** |  | CFO | 12/01 |\n")
md.append("娉ㄦ剰锛氫簲椤圭洰鏍囦笉绛変簬浜旂瑪宸插疄鐜拌妭鐪併€?鈥? 鍙峰悎璁?-楼1,770锛? 鍙?-楼200 浣滀负缂撳啿锛沗宸插疄鐜癭 鍦ㄩ獙璇佸墠涓€寰嬭 0銆俓n")

md.append("## 4. 棣栨瀵硅处宸紓\n")
md.append("| 鍙ｅ緞 | 骞冲彴瀹炶处 楼 | 鏈湴褰掑洜 楼 | 宸紓 | 璇存槑 |")
md.append("|---|---:|---:|---:|---|")
md.append(f"| 鏈湀锛?1/1鈥?1/24锛?| {P['mtd']:,.2f} | {1278+MENG_WEEK:,.2f} | {1278+MENG_WEEK-P['mtd']:+,.2f}锛?6.5%锛?| dsh 楼1,278.00 + MengBot 楼{MENG_WEEK:.2f} |")
md.append(f"| 杩?7 澶╋紙11/18鈥?4锛?| {P['d7']:,.2f} | {DSH_WEEK+MENG_WEEK:,.2f} | {DSH_WEEK+MENG_WEEK-P['d7']:+,.2f}锛?1.4%锛?| 绐楀彛杈圭晫宸害 楼9.5 |\n")
md.append("**瓒呴椄闂紙鍩虹嚎鏈燂紝杩芥函锛?*\n")
md.append("| 鏃ユ湡/瀵硅薄 | 瀹為檯 楼 | 闂搁棬 楼 | 瓒呭嚭 楼 |")
md.append("|---|---:|---:|---:|")
for day, total in OVER_GATE_DAYS:
    md.append(f"| {day} 鍏ㄦ棩鍚堣 | {total:,.2f} | 100 | {total-100:,.2f} |")
for bot, day, val in OVER_GATE_BOTS[:8]:
    md.append(f"| {day} 路 {bot} | {val:,.2f} | 30 | {val-30:,.2f} |")
md.append(f"\n鍏?{len(OVER_GATE_BOTS)} 涓?bot-day 瓒?楼30锛屽畬鏁存竻鍗曡 `03-棣栨瀵硅处宸紓琛?csv`銆傞椄闂?11/24 19:43 鐢熸晥锛屼互涓婂潎涓嶈拷婧紱11/25 璧锋寜鏃ユ嫤鎴€俓n")

md.append("## 5. 瑁佸憳鍚嶅崟鐨勮储鍔℃祴绠梊n")
md.append("闃跨瓥 19:49 鐨?30鈫?6 寤鸿绋垮垪浜?14 浜恒€傝储鍔″彧鍋氭垚鏈彛寰勶紝涓嶆墽琛屽垹闄わ細\n")
md.append("| bot | 閮ㄩ棬 | 鍛ㄦ垚鏈?楼 | 鏈堝寲锛堣繎7鏃ワ級楼 | 鏈堝寲锛堝綋鍓嶉€熺巼锛壜?| 鐘舵€?|")
md.append("|---|---|---:|---:|---:|---|")
for x in CUT_ROWS:
    md.append(f"| {x['bot']} | {x['dept']} | {x['week']:,.2f} | {x['m_week']:,.0f} | {x['m_run']:,.0f} | {'寰呯瀛? if x['m_run']>0 else '宸茶嚜鐒跺仠鐢?} |")
md.append(f"| **鍚堣** |  | **{CUT_WEEK:,.2f}** | **{CUT_MWEEK:,.0f}** | **{CUT_MRUN:,.0f}** |  |\n")
md.append(f"**缁撹锛?4 浜哄綋鍓嶉€熺巼鏈堝寲 楼{CUT_MRUN:.0f}锛屾寜鍛ㄥ彛寰?楼{CUT_MWEEK:.0f}銆?* 澶氭暟宸茶嚜鐒跺仠鐢紱瑁佹挙鐨勭幇閲戣妭鐪佹湁闄愶紝涓昏浠峰€煎湪鍑忓皯鍗忚皟灞傜骇涓庝簰娲鹃摼鏉°€傜湡姝ｇ殑姝㈣鏄簲鏉犳潌 -楼1,970/鏈堛€俓n")

md.append("## 6. 鍙ｅ緞涓庨檺鍒禱n")
md.append("- 骞冲彴璐﹀崟鏄敮涓€鏉冨▉鎬婚锛涢儴闂?bot 閲戦鏄寜 token 鎴愭湰鍗犳瘮鍒嗘憡鐨勫綊鍥犲€硷紝涓嶆槸寮€绁ㄩ噾棰濓紝鍗曢儴闂ㄨ宸害 卤10%銆?)
md.append("- JSONL 鐨?`costUsd` 瀛楁鍦?11/20鈥?2 鏄庢樉楂樹及锛堢紦瀛樺懡涓紡鎶ワ級锛屾湰鍐屼笉鐢紱鏀逛负鎸?token 涓庡畼鏂圭墝浠烽噸绠楋紝鍐嶇缉鏀惧埌宸查獙璇侀€氶亾棰濄€?)
md.append("- 璋冪敤閲忕敤 agent 鍥炲悎 / 妯″瀷姝ユ暟锛涘钩鍙扳€滆姹傛暟鈥濇妸涓€娆″伐鍏峰惊鐜媶鎴愬娆¤姹傦紝涓嶈兘鐩存帴瀵规瘮銆?)
md.append("- 姹囩巼 7.1锛涘嘲鏃?= 宸ヤ綔鏃ュ寳浜?09:00鈥?2:00銆?4:00鈥?8:00锛堝崟浠?2 鍊嶏級銆?)
md.append("- 鏈叆鍐?bot锛堥樋妫犮€侀樋閿愩€侀椈绗涚瓑 12 涓級鏈懆 楼87.63锛岃繎涓ゆ棩 楼1.50锛涙槸鈥滃緟鏍稿疄鈥濅笉鏄€滃凡纭鍍靛案鈥濄€俓n")

md.append("## 7. 寰呭姙涓庣瀛梊n")
md.append("| # | 浜嬮」 | 璐ｄ换浜?| 鎴 | 鐘舵€?|")
md.append("|---|---|---|---|---|")
md.append("| 1 | 鍏呭€?楼3,000銆佸紑 楼500/楼200 鍛婅 | 鑰佹澘 | 11/24 24:00 | **鏈墽琛岋紝浣欓 楼19.71** |")
md.append("| 2 | 浜掓淳闄愬眰銆佷笂涓嬫枃/姝ユ暟纭害鏉熴€乿4-pro 鐧藉悕鍗曡惤浠ｇ爜 | 闃挎嫇/闃块獙 | 11/27 18:00 | 鏈獙璇?|")
md.append("| 3 | 鎵归噺浠诲姟杩侀潪宄版椂锛?2:00鈥?8:00锛?| 鍥涢儴闂?| 12/01 18:00 | 鏈獙璇?|")
md.append("| 4 | 鏃у瘑閽ユ畫鐣欑‘璁ゃ€佹湭鍏ュ唽 bot 褰掑睘鏍稿疄 | 骞冲彴閮?CFO | 12/01 18:00 | 杩涜涓?|")
md.append("| 5 | 棣栨鍛ㄥ璐︼紙W1 瀹為檯 vs 鏈熀绾匡級 | CFO | 12/01 18:00 | 妯℃澘宸插嚭 |")
md.append("| 6 | 14 浜鸿鍛樺悕鍗曢€愬悕绛惧瓧 | 鑰佹澘 | 寰呭畾 | 寤鸿绋匡紝鏈墽琛?|\n")

md.append("---\n")
md.append(f"璇佹嵁鐩綍锛歚{OUT}`銆€锝溿€€宸ヤ綔绨匡細`01-鍛ㄥ璐︽ā鏉?v1.xlsx`銆€锝溿€€鏄庣粏锛歚03-棣栨瀵硅处宸紓琛?csv`銆€锝溿€€鍘熷锛歚ledger_baseline.json`銆乣analyze_baseline.py`")

md_path = os.path.join(OUT, "02-鍥涢儴闂ㄦ垚鏈熀绾?2026-11-18鑷?4.md")
open(md_path, "w", encoding="utf-8").write("\n".join(md))
print("saved", md_path)

# ---------------- README ----------------
readme = f"""# 鎴愭湰绠℃帶 路 璐㈠姟璇佹嵁鍖咃紙2026-11-24锛?
| 鏂囦欢 | 鐢ㄩ€?|
|---|---|
| `01-鍛ㄥ璐︽ā鏉?v1.xlsx` | 鍛ㄥ璐︽ā鏉?+ 鍥涢儴闂ㄥ熀绾?+ 浜旀潬鏉?+ 宸紓琛?+ 闂搁棬绛惧瓧 + 瑁佸憳璐㈠姟娴嬬畻 |
| `02-鍥涢儴闂ㄦ垚鏈熀绾?2026-11-18鑷?4.md` | 涓€椤电粨璁轰笌鍙ｅ緞璇存槑锛堢粰浜鸿锛?|
| `03-棣栨瀵硅处宸紓琛?csv` | bot 绾ф槑缁嗭紝鍙洿鎺ュ鍏?|
| `ledger_baseline.json` | 鏈湴褰掑洜鍘熷鑱氬悎锛堟満鍣ㄨ锛?|
| `analyze_baseline.py` | 鍙璺戣剼鏈紙璇?MengBot 鐢ㄩ噺鍙拌处锛?|

## 姣忓懆鎬庝箞鐢?
1. 鍛ㄤ竴 09:00 鍓嶏紝鍥涢儴闂ㄥ悇浜や笂涓€鑷劧鍛ㄧ殑鐢ㄩ噺/璐﹀崟鎴浘锛汣FO 鍙骞冲彴瀹炶处銆?2. 鎵撳紑 `01-鍛ㄥ璐︽ā鏉?v1.xlsx` 鈫?`01-鍛ㄥ璐︽ā鏉縛锛屽鍒朵笂涓€鏈燂紝濉柊涓€鍛ㄧ殑鈥滃疄闄呰处鍗曞垎鎽娾€濄€?3. 宸 >10% 蹇呴』鍦ㄢ€滃樊寮傚師鍥犫€濆啓娓咃紱瓒呴椄闂ㄩ」褰撳ぉ鎶ュ皬姊︼紝>楼200 鎴栨湀绱 90% 鎶ヨ€佹澘銆?4. `03-浜旀潬鏉嗚窡韪猔 鐨勨€滃凡瀹炵幇鈥濆彧鏈夋嬁鍒伴厤缃?鏃ュ織璇佹嵁鎵嶅～锛屽惁鍒欎繚鎸?0銆?5. 12/01 18:00 鍓嶄氦棣栨 W1 瀵硅处銆?
## 鍏抽敭鍙ｅ緞

- 骞冲彴璐﹀崟 = 鍞竴鏉冨▉鎬婚锛涢儴闂ㄩ噾棰?= 鎸?token 鎴愭湰鍗犳瘮鐨勫垎鎽婏紝涓嶆槸寮€绁ㄩ銆?- 璋冪敤閲?= agent 鍥炲悎锛涙ā鍨嬫鏁?= 妯″瀷璋冪敤娆℃暟锛涘钩鍙扳€滆姹傛暟鈥濅笉鍙洿鎺ュ姣斻€?- 姹囩巼 7.1锛涘嘲鏃?= 宸ヤ綔鏃ュ寳浜?09:00鈥?2:00銆?4:00鈥?8:00銆?
## 褰撳墠鐘舵€侊紙2026-11-24 20:05锛?
- 浣欓 楼{P['balance']:.2f}锛屽厖鍊兼湭鎵ц銆?- 骞冲彴鏈湀 楼{P['mtd']:,.2f}锛涜繎 7 澶?楼{P['d7']:,.2f}銆?- MengBot 杩?7 澶?楼{MENG_WEEK:.2f}锛涘洓閮ㄩ棬鍗?{four_w/MENG_WEEK*100:.1f}%銆?- 杩戜袱鏃ユ€婚€熺巼 楼{TOTAL_2D/2:.2f}/澶╋紝鍛ㄥ寲 楼{RATE_WEEK:.0f}锛岃秴鍛ㄩ绠?楼700 鐨?{(RATE_WEEK/700-1)*100:.0f}%銆?- 浜旀潬鏉嗙洰鏍?-楼1,970/鏈堬紱宸插疄鐜?0锛堟湭楠岃瘉锛夈€?"""
open(os.path.join(OUT, "README.md"), "w", encoding="utf-8").write(readme)
print("saved README")

# ---------------- console summary ----------------
print("\n=== SUMMARY ===")
print("week", round(WEEK_CNY, 2), "FW", round(FW, 4), "L2", round(L2_CNY, 2), "F2", round(F2, 4))
print("MENG_WEEK", round(MENG_WEEK, 2), "MENG_2D", round(MENG_2D, 2), "TOTAL_2D", round(TOTAL_2D, 2))
print("RATE_WEEK", round(RATE_WEEK, 2), "CUT", round(CUT, 4), "MENG_BUDGET", round(MENG_BUDGET, 2), "ACTIVE_SUM", round(ACTIVE_SUM, 2))
for d, _ in DEPTS:
    print(f"{d:<24} week {dept_week(d):8.2f}  l2 {dept_l2(d):8.2f}  budget {BUDGET[d]:8.2f}")
print("cut week", round(CUT_WEEK, 2), "cut mweek", round(CUT_MWEEK, 0), "cut mrun", round(CUT_MRUN, 0))
print("over gate days", OVER_GATE_DAYS)
print("over gate bots", len(OVER_GATE_BOTS), OVER_GATE_BOTS[:5])
print("lever base total", round(tot_base, 0), "target", tot_target)

