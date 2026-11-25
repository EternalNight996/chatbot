// Locate where residual key-shaped strings sit, with metadata only (never the text).
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";

const sh = (v) => createHash("sha256").update(v).digest("hex").slice(0, 12);
const mask = (v) => `${v.slice(0, 6)}… (len=${v.length}, sha256:${sh(v)})`;
const RE = /sk-[A-Za-z0-9_-]{20,}/g;
const bots = JSON.parse(readFileSync("C:/Users/Administrator/.mengbot/bots.json", "utf8"));
const byThread = new Map();
for (const b of bots) {
  byThread.set(b.threadId, b.name);
  for (const t of b.tasks ?? []) byThread.set(t.threadId, b.name);
}
const db = new DatabaseSync("C:/Users/Administrator/.mengbot/messages.db", { readOnly: true });

const rows = db.prepare("SELECT thread_id, id, at, role, kind, text FROM messages WHERE text LIKE '%sk-%'").all();
const out = [];
for (const row of rows) {
  const text = row.text ?? "";
  const hits = [...new Set((text.match(RE) ?? []))].map(mask);
  if (!hits.length) continue;
  out.push({
    where: "messages",
    threadId: row.thread_id,
    botName: byThread.get(row.thread_id) ?? null,
    at: new Date(Number(row.at)).toISOString(),
    role: row.role,
    kind: row.kind,
    keys: hits,
  });
}

let memory = [];
try {
  const mem = db.prepare("SELECT bot_id, path, mtime_ms, text FROM memory_files WHERE text LIKE '%sk-%'").all();
  for (const row of mem) {
    const hits = [...new Set((row.text ?? "").match(RE) ?? [])].map(mask);
    if (!hits.length) continue;
    memory.push({ where: "memory_files", botId: row.bot_id, path: row.path, mtimeMs: Number(row.mtime_ms), keys: hits });
  }
} catch {}

console.log(JSON.stringify({
  generatedAt: new Date().toISOString(),
  messageRowsWithKeys: out.length,
  memoryRowsWithKeys: memory.length,
  timeline: out.sort((a, b) => a.at.localeCompare(b.at)),
  memory,
}, null, 2));
