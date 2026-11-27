import json, collections, datetime
p = r'C:\Users\Administrator\.mengbot\usage\2026-11.jsonl'
rows = [json.loads(l) for l in open(p, encoding='utf-8') if l.strip()]

def day(o):
    dt = datetime.datetime.fromisoformat(o['startedAt'].replace('Z', '+00:00')) + datetime.timedelta(hours=8)
    return dt.strftime('%Y-%m-%d')

d = collections.defaultdict(lambda: [0, 0, 0.0, 0, 0])
for o in rows:
    if not o.get('startedAt'):
        continue
    x = d[day(o)]
    x[0] += 1
    x[1] += o.get('steps') or 0
    x[2] += o.get('costUsd') or 0
    x[3] += o.get('input') or 0
    x[4] += o.get('cachedInput') or 0
print('day turns steps usd input cached')
for k in sorted(d):
    print(k, *[round(v, 4) if isinstance(v, float) else v for v in d[k]])

print('--- 11/23 by model')
m = collections.defaultdict(lambda: [0, 0, 0.0, 0])
for o in rows:
    if day(o) == '2026-11-23':
        x = m[o.get('model')]
        x[0] += 1
        x[1] += o.get('steps') or 0
        x[2] += o.get('costUsd') or 0
        x[3] += o.get('input') or 0
for k, v in sorted(m.items(), key=lambda kv: -kv[1][2]):
    print(k, v[0], v[1], round(v[2], 2), 'input', v[3])
