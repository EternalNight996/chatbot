// Residual-secret scanner (read-only, output is masked).
// Finds provider-key-shaped strings in the local MengBot data store and reports
// only: masked prefix, length, SHA-256 prefix, occurrence count and file names.
// It never prints a whole secret and never writes one to disk.
import { readFileSync, existsSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { createHash } from "node:crypto";

const HOME = "C:/Users/Administrator/.mengbot";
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
const push = (p) => { if (existsSync(p) && statSync(p).isFile()) files.push(p); };
for (const name of ["config.json", "bots.json", "groups.json", "routines.json", "team-memory.json", "section-contexts.json", "limit-notices.json"]) push(join(HOME, name));
for (const name of ["runtime.db", "runtime.db-wal", "messages.db", "messages.db-wal"]) push(join(HOME, name));
for (const dir of ["providers", "usage"]) {
  const d = join(HOME, dir);
  if (!existsSync(d)) continue;
  for (const entry of readdirSync(d, { withFileTypes: true })) {
    if (entry.isFile()) push(join(d, entry.name));
  }
}
for (const p of [
  "F:/MengBotJob/mengbot/mengbot/.env", "F:/MengBotJob/mengbot/mengbot/.env.local",
  "F:/MengBotJob/mengbot/mengbot/.env.example", "F:/MengBotJob/mengbot-apikey/.env",
  "F:/MengBotJob/mengbot-apikey/.env.example",
]) push(p);

const found = new Map(); // sha -> record
for (const file of files) {
  let text;
  try { text = readFileSync(file, "latin1"); } catch { continue; }
  for (const [kind, re] of PATTERNS) {
    re.lastIndex = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
      const value = m[0];
      if (/example|placeholder|xxx|your[-_]|fixture|dummy|test/i.test(value)) continue;
      const hash = sh(value);
      const rec = found.get(hash) ?? { kind, prefix: mask(value), length: value.length, sha256: hash, count: 0, files: new Set() };
      rec.count += 1;
      rec.files.add(file.replace(/^C:\/Users\/Administrator\/\.mengbot\//, "~/.mengbot/"));
      found.set(hash, rec);
    }
  }
}

// Which of these are still referenced by the live config?
let configHashes = new Map();
try {
  const cfg = JSON.parse(readFileSync(join(HOME, "config.json"), "utf8").replace(/^\uFEFF/, ""));
  const walk = (o, path) => {
    if (!o || typeof o !== "object") return;
    for (const [k, v] of Object.entries(o)) {
      const p = path ? `${path}.${k}` : k;
      if (v && typeof v === "object") walk(v, p);
      else if (typeof v === "string" && /(^|\.)(key|token|secret|password|apiKey)$/i.test(k) && v.trim()) {
        configHashes.set(sh(v.trim()), { path: p, prefix: mask(v.trim()) });
      }
    }
  };
  walk(cfg, "");
} catch {}

const rows = [...found.values()].map((r) => ({
  kind: r.kind,
  prefix: r.prefix,
  length: r.length,
  sha256: r.sha256,
  occurrences: r.count,
  files: [...r.files].sort(),
  inLiveConfig: configHashes.has(r.sha256),
  configPath: configHashes.get(r.sha256)?.path ?? null,
  note: configHashes.has(r.sha256) ? "live config credential" : "not in live config — residual candidate",
})).sort((a, b) => Number(b.inLiveConfig) - Number(a.inLiveConfig) || b.length - a.length);

console.log(JSON.stringify({
  generatedAt: new Date().toISOString(),
  scannedFiles: files.map((f) => f.replace(/^C:\/Users\/Administrator\/\.mengbot\//, "~/.mengbot/")),
  uniqueSecrets: rows.length,
  liveConfigSecrets: rows.filter((r) => r.inLiveConfig).length,
  residualCandidates: rows.filter((r) => !r.inLiveConfig).length,
  rows,
}, null, 2));
