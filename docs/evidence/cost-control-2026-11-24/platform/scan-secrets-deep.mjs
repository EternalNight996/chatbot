// Deep residual-secret scan across text stores (read-only, masked output).
import { readFileSync, existsSync, readdirSync, statSync } from "node:fs";
import { join, extname } from "node:path";
import { createHash } from "node:crypto";

const ROOTS = [
  "C:/Users/Administrator/.mengbot/workspaces",
  "C:/Users/Administrator/.mengbot/task-workspaces",
  "C:/Users/Administrator/.mengbot/memory-journal",
  "C:/Users/Administrator/.mengbot/events",
  "C:/Users/Administrator/.mengbot/native",
  "C:/Users/Administrator/.mengbot/attachments",
  "F:/MengBotJob/_handoff",
  "D:/Chatbot/staging/docs",
  "F:/MengBotJob/mengbot/mengbot/docs",
];
const TEXT_EXT = new Set([".md", ".json", ".jsonl", ".ndjson", ".txt", ".log", ".yaml", ".yml", ".env", ".ts", ".mjs", ".js", ".tsx", ".jsx", ".csv"]);
const MAX_BYTES = 25 * 1024 * 1024;
const PATTERNS = [
  ["openai-style", /sk-[A-Za-z0-9_-]{20,}/g],
  ["google-api", /AIza[0-9A-Za-z_-]{30,}/g],
  ["github-pat", /ghp_[A-Za-z0-9]{30,}/g],
  ["slack", /xox[baprs]-[A-Za-z0-9-]{10,}/g],
  ["stripe-live", /sk_live_[A-Za-z0-9]{20,}/g],
  ["aws-akid", /AKIA[0-9A-Z]{16}/g],
];
const sh = (v) => createHash("sha256").update(v).digest("hex").slice(0, 12);
const mask = (v) => `${v.slice(0, 6)}… (len=${v.length}, sha256:${sh(v)})`;

const files = [];
function walk(dir, depth = 0) {
  if (depth > 8 || !existsSync(dir)) return;
  let entries;
  try { entries = readdirSync(dir, { withFileTypes: true }); } catch { return; }
  for (const e of entries) {
    if (e.name === "node_modules" || e.name === ".git" || e.name === "agent-browser-profiles") continue;
    const p = join(dir, e.name);
    if (e.isDirectory()) walk(p, depth + 1);
    else if (TEXT_EXT.has(extname(e.name).toLowerCase())) {
      try { if (statSync(p).size <= MAX_BYTES) files.push(p); } catch {}
    }
  }
}
for (const r of ROOTS) walk(r);

const found = new Map();
for (const file of files) {
  let text;
  try { text = readFileSync(file, "utf8"); } catch { continue; }
  for (const [kind, re] of PATTERNS) {
    re.lastIndex = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
      const value = m[0];
      if (/example|placeholder|your[-_]|fixture|dummy|redact|masked|\.\.\.|<|>/i.test(value)) continue;
      const hash = sh(value);
      const rec = found.get(hash) ?? { kind, prefix: mask(value), length: value.length, sha256: hash, count: 0, files: new Set() };
      rec.count += 1;
      rec.files.add(file.replace(/^[A-Za-z]:[\\/]/, "").replace(/\\/g, "/"));
      found.set(hash, rec);
    }
  }
}

// Do the two retired provider instance ids still appear anywhere?
const RETIRED = ["openai-compat-283381ab-eb69-4958-a483-bf7a2deed20d", "openai-compat-6692bbc6-6482-428d-b006-0ccafe381904"];
const retiredRefs = Object.fromEntries(RETIRED.map((id) => [id, { files: new Set(), count: 0 }]));
for (const file of files) {
  let text;
  try { text = readFileSync(file, "utf8"); } catch { continue; }
  for (const id of RETIRED) {
    const n = text.split(id).length - 1;
    if (n > 0) { retiredRefs[id].count += n; retiredRefs[id].files.add(file.replace(/^[A-Za-z]:[\\/]/, "").replace(/\\/g, "/")); }
  }
}

console.log(JSON.stringify({
  generatedAt: new Date().toISOString(),
  scannedTextFiles: files.length,
  uniqueSecrets: found.size,
  rows: [...found.values()].map((r) => ({ kind: r.kind, prefix: r.prefix, length: r.length, sha256: r.sha256, occurrences: r.count, files: [...r.files].sort() }))
    .sort((a, b) => b.length - a.length),
  retiredInstanceRefs: Object.fromEntries(Object.entries(retiredRefs).map(([id, v]) => [id, { count: v.count, files: [...v.files].sort() }])),
}, null, 2));
