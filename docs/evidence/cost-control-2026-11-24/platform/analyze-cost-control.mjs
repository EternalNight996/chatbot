// Cost-control evidence collector (read-only).
// Reads the local MengBot usage ledger, bot registry and provider config.
// NEVER prints a secret: key material is reduced to a short prefix + length + SHA-256 prefix.
import { readFileSync, readdirSync, statSync, existsSync } from "node:fs";
import { join } from "node:path";
import { createHash } from "node:crypto";

const HOME = "C:/Users/Administrator/.mengbot";
const CNY = 7.2; // stated planning rate: $42.2 ~= CNY 304

const readJson = (p) => JSON.parse(readFileSync(p, "utf8").replace(/^\uFEFF/, ""));
const readJsonl = (p) => {
  if (!existsSync(p)) return [];
  return readFileSync(p, "utf8").split(/\r?\n/).filter(Boolean).flatMap((line) => {
    try { return [JSON.parse(line)]; } catch { return []; }
  });
};

const sh = (v) => createHash("sha256").update(String(v)).digest("hex").slice(0, 12);
const mask = (v) => {
  const s = String(v);
  if (s.length <= 8) return `*** (len=${s.length})`;
  return `${s.slice(0, 6)}… (len=${s.length}, sha256:${sh(s)})`;
};
const dayCN = (iso) => {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "unknown";
  return new Date(t + 8 * 3600_000).toISOString().slice(0, 10);
};
const cny = (usd) => Math.round(usd * CNY * 100) / 100;
const r2 = (n) => Math.round(n * 10000) / 10000;

const usage = readJsonl(join(HOME, "usage/2026-11.jsonl"));
const bots = readJson(join(HOME, "bots.json"));
const config = readJson(join(HOME, "config.json"));

// ---------- usage aggregation ----------
function agg(rows, keyFn) {
  const m = new Map();
  for (const row of rows) {
    const key = keyFn(row);
    const e = m.get(key) ?? { key, turns: 0, input: 0, output: 0, costUsd: 0, unpriced: 0, models: new Map(), bots: new Set() };
    e.turns += 1;
    e.input += Number(row.input) || 0;
    e.output += Number(row.output) || 0;
    if (typeof row.costUsd === "number") e.costUsd += row.costUsd; else e.unpriced += 1;
    const model = row.model || "unknown";
    e.models.set(model, (e.models.get(model) ?? 0) + (Number(row.costUsd) || 0));
    if (row.botId) e.bots.add(row.botId);
    m.set(key, e);
  }
  return [...m.values()].map((e) => ({
    key: e.key, turns: e.turns, inputTokens: e.input, outputTokens: e.output,
    costUsd: r2(e.costUsd), costCny: cny(e.costUsd), unpricedTurns: e.unpriced,
    botCount: e.bots.size,
    models: [...e.models.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5).map(([model, usd]) => ({ model, costUsd: r2(usd) })),
  }));
}

const byBot = agg(usage, (r) => r.botId || "unknown").sort((a, b) => b.costUsd - a.costUsd);
const byModel = agg(usage, (r) => r.model || "unknown").sort((a, b) => b.costUsd - a.costUsd);
const byDept = agg(usage, (r) => r.section || "unknown").sort((a, b) => b.costUsd - a.costUsd);
const byDay = agg(usage, (r) => dayCN(r.at || r.startedAt)).sort((a, b) => a.key.localeCompare(b.key));
const today = "2026-11-24";
const todayRows = usage.filter((r) => dayCN(r.at || r.startedAt) === today);
const todayByBot = agg(todayRows, (r) => r.botId || "unknown").sort((a, b) => b.costUsd - a.costUsd);
const monthTotal = {
  turns: usage.length,
  inputTokens: usage.reduce((s, r) => s + (Number(r.input) || 0), 0),
  outputTokens: usage.reduce((s, r) => s + (Number(r.output) || 0), 0),
  costUsd: r2(usage.reduce((s, r) => s + (Number(r.costUsd) || 0), 0)),
  costCny: cny(usage.reduce((s, r) => s + (Number(r.costUsd) || 0), 0)),
  unpricedTurns: usage.filter((r) => typeof r.costUsd !== "number").length,
  estimatedTurns: usage.filter((r) => r.costSource === "estimated").length,
  firstAt: usage[0]?.at ?? null,
  lastAt: usage.at(-1)?.at ?? null,
};
const todayTotal = {
  day: today,
  turns: todayRows.length,
  inputTokens: todayRows.reduce((s, r) => s + (Number(r.input) || 0), 0),
  outputTokens: todayRows.reduce((s, r) => s + (Number(r.output) || 0), 0),
  costUsd: r2(todayRows.reduce((s, r) => s + (Number(r.costUsd) || 0), 0)),
  costCny: cny(todayRows.reduce((s, r) => s + (Number(r.costUsd) || 0), 0)),
};

// per-bot last use + today's cost
const lastByBot = new Map();
for (const r of usage) if (r.botId) {
  const t = Date.parse(r.at || r.startedAt || "");
  if (!lastByBot.has(r.botId) || t > lastByBot.get(r.botId)) lastByBot.set(r.botId, t);
}
const todayBotCost = new Map(todayByBot.map((b) => [b.key, b]));

// ---------- bots ----------
const botRows = bots.map((b) => {
  const model = b.modelSelection?.model ?? b.model ?? null;
  const last = lastByBot.get(b.id) ?? null;
  const t = todayBotCost.get(b.id);
  return {
    id: b.id, name: b.name, title: b.title ?? "",
    department: b.department ?? b.section ?? b.group ?? b.sectionName ?? null,
    model, instanceId: b.modelSelection?.instanceId ?? null,
    createdAt: b.createdAt ?? null,
    archived: Boolean(b.archivedAt),
    tasks: Array.isArray(b.tasks) ? b.tasks.length : 0,
    lastUsedAt: last ? new Date(last).toISOString() : null,
    lastUsedDayCN: last ? dayCN(new Date(last).toISOString()) : null,
    monthCostUsd: byBot.find((x) => x.key === b.id)?.costUsd ?? 0,
    monthCostCny: byBot.find((x) => x.key === b.id)?.costCny ?? 0,
    todayCostUsd: t?.costUsd ?? 0,
    todayCostCny: t?.costCny ?? 0,
    todayTurns: t?.turns ?? 0,
  };
});

const isV4Pro = (m) => typeof m === "string" && /v4[-_.]?pro|deepseek-pro/i.test(m);
const v4proBots = botRows.filter((b) => isV4Pro(b.model));
const WHITELIST = ["abae6a7a-8a53-4f06-890b-f3ab913fb87d"]; // 工控后端工程师

// ---------- provider secrets (metadata only) ----------
const SECRET_KEY = /(^|\.)(key|token|secret|password|apiKey|accessKey|privateKey)$/i;
const entries = [];
function walk(obj, path, file) {
  if (!obj || typeof obj !== "object") return;
  for (const [k, v] of Object.entries(obj)) {
    const p = path ? `${path}.${k}` : k;
    if (v && typeof v === "object") walk(v, p, file);
    else if (SECRET_KEY.test(k) && typeof v === "string" && v.trim() && !/^(https?:|\/|\.)/i.test(v.trim())) {
      entries.push({ file, path: p, value: v });
    }
  }
}
const configPath = join(HOME, "config.json");
walk(config, "", "config.json");

// nested instance metadata for each secret path
const instanceMeta = {};
for (const [name, inst] of Object.entries(config.instances ?? {})) {
  const ms = [];
  walk(inst.config ?? {}, `instances.${name}.config`, "config.json");
  for (const e of entries.filter((x) => x.path.startsWith(`instances.${name}.config.`))) {
    ms.push({ instanceId: name, driver: inst.driver ?? null, displayName: inst.displayName ?? null, enabled: inst.enabled !== false, urlHost: (() => { try { return new URL(inst.config?.url ?? "").host; } catch { return null; } })() });
  }
  if (ms.length) instanceMeta[name] = ms[0];
}

// last use per instanceId and per model from the ledger
const lastByInstance = new Map();
const lastByModel = new Map();
for (const r of usage) {
  const t = Date.parse(r.at || r.startedAt || "");
  if (r.instanceId && (!lastByInstance.has(r.instanceId) || t > lastByInstance.get(r.instanceId))) lastByInstance.set(r.instanceId, t);
  if (r.model && (!lastByModel.has(r.model) || t > lastByModel.get(r.model))) lastByModel.set(r.model, t);
}

const secretRows = entries.map((e) => {
  const m = instanceMeta[e.path.split(".")[1]] ?? null;
  const instId = e.path.startsWith("instances.") ? e.path.split(".")[1] : null;
  const last = instId ? lastByInstance.get(instId) : null;
  return {
    id: e.path, store: e.file,
    provider: m?.displayName ?? (instId ?? e.path.split(".")[0]),
    driver: m?.driver ?? null,
    enabled: m?.enabled ?? null,
    urlHost: m?.urlHost ?? null,
    prefix: mask(e.value),
    lastUsedAt: last ? new Date(last).toISOString() : null,
    lastUsedDayCN: last ? dayCN(new Date(last).toISOString()) : null,
  };
});

// scan other likely env files for secret-bearing lines (names + masked values, never raw)
const envCandidates = [
  "F:/MengBotJob/mengbot/mengbot/.env",
  "F:/MengBotJob/mengbot/mengbot/.env.local",
  "F:/MengBotJob/mengbot/mengbot/.env.production",
  "F:/MengBotJob/mengbot/mengbot/electron/.env",
  "F:/MengBotJob/mengbot-apikey/.env",
  "F:/MengBotJob/mengbot-apikey/.env.local",
];
const envFiles = [];
for (const p of envCandidates) {
  if (!existsSync(p)) continue;
  const text = readFileSync(p, "utf8");
  const hits = [];
  for (const line of text.split(/\r?\n/)) {
    const m = /^\s*([A-Za-z0-9_.-]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Za-z0-9_.-]*)\s*=\s*(.*)\s*$/.exec(line);
    if (m) hits.push({ name: m[1], value: mask(m[2].replace(/^["']|["']$/g, "")) });
  }
  envFiles.push({ file: p, mtime: statSync(p).mtime.toISOString(), secretLines: hits });
}

// budget config as it exists today
const budgetConfig = {
  budgets: config.budgets ?? null,
  note: "Current schema supports only monthlyUsd + warnAtPercent (USD). No daily or per-bot cap exists in code (server/spend.ts).",
};

const out = {
  generatedAt: new Date().toISOString(),
  cnyRate: CNY,
  ledger: { file: "usage/2026-11.jsonl", ...monthTotal },
  today: todayTotal,
  byDay, byDept, byBot, byModel, todayByBot,
  budgetConfig,
  whitelist: {
    configured: WHITELIST,
    v4proBotsCurrentlyAssigned: v4proBots.map((b) => ({ id: b.id, name: b.name, model: b.model, department: b.department, lastUsedDayCN: b.lastUsedDayCN })),
    nonWhitelistedV4Pro: v4proBots.filter((b) => !WHITELIST.includes(b.id)).map((b) => ({ id: b.id, name: b.name, model: b.model })),
  },
  bots: botRows.sort((a, b) => b.monthCostUsd - a.monthCostUsd),
  secrets: {
    configSecrets: secretRows,
    envFiles,
    note: "Every value is masked (6-char prefix + length + truncated SHA-256). No plaintext is stored or printed by this script.",
  },
};

console.log(JSON.stringify(out, null, 2));
