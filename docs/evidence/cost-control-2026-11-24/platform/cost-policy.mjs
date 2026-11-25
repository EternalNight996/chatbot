// Cost-control policy prototype + self-test + real-data report.
// Isolated from the product: this file only demonstrates the gate logic and
// reads the local usage ledger. It changes nothing and calls no production API.
//
// Usage:
//   node cost-policy.mjs --selftest
//   node cost-policy.mjs --report
import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";

const HOME = "C:/Users/Administrator/.mengbot";
export const POLICY = {
  currency: "CNY",
  cnyPerUsd: 7.2,
  globalDailyCny: 100,
  perBotDailyCny: 30,
  monthlyBudgetCny: 3000,
  monthlyBossAtPercent: 90,
  escalation: { autoMaxCny: 100, xiaomengMaxCny: 200 },
  modelWhitelist: ["abae6a7a-8a53-4f06-890b-f3ab913fb87d"],
  defaultChatModel: "deepseek-account/deepseek-flash",
  v4proPattern: /v4[-_.]?pro|deepseek-pro/i,
  maxDelegationDepth: 1,
  contextCompactAtTokens: 400_000,
  maxStepsPerTurn: 120,
};

const r2 = (n) => Math.round(n * 100) / 100;
const cnyOf = (usd) => (Number(usd) || 0) * POLICY.cnyPerUsd;

export function dayKeyCN(value) {
  const t = typeof value === "number" ? value : Date.parse(value);
  if (!Number.isFinite(t)) return "unknown";
  return new Date(t + 8 * 3600_000).toISOString().slice(0, 10);
}

export function spendForDay(rows, day) {
  return r2(rows.filter((r) => dayKeyCN(r.at || r.startedAt) === day).reduce((s, r) => s + cnyOf(r.costUsd), 0));
}

export function botSpendForDay(rows, botId, day) {
  return r2(rows.filter((r) => r.botId === botId && dayKeyCN(r.at || r.startedAt) === day).reduce((s, r) => s + cnyOf(r.costUsd), 0));
}

/** The gate the order asks for: daily global, daily per bot, monthly 90% boss line. */
export function gate({ dayCny, botCny = 0, monthCny = 0 }) {
  if (monthCny >= (POLICY.monthlyBudgetCny * POLICY.monthlyBossAtPercent) / 100) {
    return { level: "boss", allowed: true, reason: `month spend ¥${monthCny} reached ${POLICY.monthlyBossAtPercent}% of ¥${POLICY.monthlyBudgetCny}` };
  }
  if (dayCny > POLICY.escalation.xiaomengMaxCny) {
    return { level: "boss", allowed: true, reason: `daily spend ¥${dayCny} > ¥${POLICY.escalation.xiaomengMaxCny}` };
  }
  if (dayCny > POLICY.escalation.autoMaxCny) {
    return { level: "xiaomeng", allowed: true, reason: `daily spend ¥${dayCny} in ¥${POLICY.escalation.autoMaxCny}–¥${POLICY.escalation.xiaomengMaxCny}` };
  }
  if (botCny > POLICY.perBotDailyCny) {
    return { level: "xiaomeng", allowed: true, reason: `bot spend ¥${botCny} > ¥${POLICY.perBotDailyCny}` };
  }
  return { level: "auto", allowed: true, reason: `daily ¥${dayCny}, bot ¥${botCny} within autonomous limits` };
}

/** v4-pro only for the whitelist; everything else runs the default flash model. */
export function routeModel(botId, requestedModel) {
  const requested = requestedModel || "";
  if (!POLICY.v4proPattern.test(requested)) return { action: "allow", model: requested, event: null };
  if (POLICY.modelWhitelist.includes(botId)) return { action: "allow", model: requested, event: null };
  return {
    action: "fallback",
    model: POLICY.defaultChatModel,
    event: { type: "model_whitelist_fallback", botId, from: requested, to: POLICY.defaultChatModel, at: new Date().toISOString() },
  };
}

export function delegationDepth(depth) {
  return depth <= POLICY.maxDelegationDepth
    ? { action: "allow", depth }
    : { action: "block", depth, event: { type: "delegation_depth_blocked", depth, max: POLICY.maxDelegationDepth } };
}

export function contextAction(tokens) {
  return tokens > POLICY.contextCompactAtTokens
    ? { action: "force-compact", tokens, at: POLICY.contextCompactAtTokens }
    : { action: "allow", tokens };
}

export function stepsAction(steps) {
  return steps >= POLICY.maxStepsPerTurn
    ? { action: "stop", steps, at: POLICY.maxStepsPerTurn }
    : { action: "allow", steps };
}

// ---------------- self-test ----------------
function assert(name, actual, expected) {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a !== e) throw new Error(`FAIL ${name}\n  expected ${e}\n  actual   ${a}`);
  console.log(`PASS ${name}`);
}

function selftest() {
  assert("day ¥99 is autonomous", gate({ dayCny: 99, botCny: 29 }).level, "auto");
  assert("day ¥100.01 needs 小梦", gate({ dayCny: 100.01, botCny: 10 }).level, "xiaomeng");
  assert("day ¥200.01 needs boss", gate({ dayCny: 200.01, botCny: 10 }).level, "boss");
  assert("month 90% needs boss", gate({ dayCny: 10, botCny: 5, monthCny: 2700 }).level, "boss");
  assert("single bot over ¥30 needs 小梦", gate({ dayCny: 50, botCny: 30.01 }).level, "xiaomeng");
  assert("v4-pro whitelisted bot allowed", routeModel(POLICY.modelWhitelist[0], "deepseek-account/deepseek-v4-pro").action, "allow");
  assert("v4-pro non-whitelisted falls back", routeModel("bot-x", "deepseek-account/deepseek-v4-pro").model, POLICY.defaultChatModel);
  assert("fallback emits event", routeModel("bot-x", "deepseek-account/deepseek-v4-pro").event.type, "model_whitelist_fallback");
  assert("one level of delegation allowed", delegationDepth(1).action, "allow");
  assert("two levels of delegation blocked", delegationDepth(2).action, "block");
  assert("400k context is allowed", contextAction(400_000).action, "allow");
  assert("400001 tokens force compaction", contextAction(400_001).action, "force-compact");
  assert("120 steps stops the turn", stepsAction(120).action, "stop");
  assert("119 steps continue", stepsAction(119).action, "allow");
  console.log(`\n${14}/14 policy cases passed`);
}

// ---------------- real-data report ----------------
function readJsonl(p) {
  if (!existsSync(p)) return [];
  return readFileSync(p, "utf8").split(/\r?\n/).filter(Boolean).flatMap((l) => {
    try { return [JSON.parse(l)]; } catch { return []; }
  });
}

function report() {
  const rows = readJsonl(join(HOME, "usage/2026-11.jsonl"));
  const bots = JSON.parse(readFileSync(join(HOME, "bots.json"), "utf8"));
  const today = dayKeyCN(new Date());
  const todayRows = rows.filter((r) => dayKeyCN(r.at || r.startedAt) === today).sort((a, b) => Date.parse(a.at || a.startedAt) - Date.parse(b.at || b.startedAt));
  const monthCny = r2(rows.reduce((s, r) => s + cnyOf(r.costUsd), 0));
  const dayCny = r2(todayRows.reduce((s, r) => s + cnyOf(r.costUsd), 0));

  // first turn that crossed the global lines today
  let cum = 0;
  const crossings = {};
  for (const row of todayRows) {
    cum += cnyOf(row.costUsd);
    for (const line of [100, 200]) {
      if (!crossings[line] && cum > line) {
        crossings[line] = { at: row.at || row.startedAt, dayCN: today, botId: row.botId, botName: row.botName, model: row.model, cumulativeCny: r2(cum) };
      }
    }
  }

  const perBot = new Map();
  for (const row of todayRows) {
    const e = perBot.get(row.botId) ?? { botId: row.botId, botName: row.botName, cny: 0, turns: 0, firstCross30: null };
    e.cny += cnyOf(row.costUsd);
    e.turns += 1;
    if (!e.firstCross30 && e.cny > POLICY.perBotDailyCny) e.firstCross30 = { at: row.at || row.startedAt, cumulativeCny: r2(e.cny) };
    perBot.set(row.botId, e);
  }
  const botsToday = [...perBot.values()].map((b) => ({ ...b, cny: r2(b.cny), decision: gate({ dayCny, botCny: r2(b.cny), monthCny }) })).sort((a, b) => b.cny - a.cny);

  const modelAudit = bots.map((b) => {
    const model = b.modelSelection?.model ?? null;
    const decision = routeModel(b.id, model);
    return { botId: b.id, name: b.name, model, action: decision.action, effectiveModel: decision.model, event: decision.event };
  }).filter((b) => b.action !== "allow" || POLICY.v4proPattern.test(b.model || ""));

  const out = {
    generatedAt: new Date().toISOString(),
    day: today,
    policy: POLICY,
    month: { cny: monthCny, budgetCny: POLICY.monthlyBudgetCny, percent: r2((monthCny / POLICY.monthlyBudgetCny) * 100) },
    today: { cny: dayCny, decision: gate({ dayCny, monthCny }) },
    crossings,
    botsToday,
    modelAudit,
  };
  console.log(JSON.stringify(out, null, 2));
}

const arg = process.argv[2];
if (arg === "--selftest") selftest();
else if (arg === "--report") report();
else { console.error("use --selftest or --report"); process.exit(2); }
