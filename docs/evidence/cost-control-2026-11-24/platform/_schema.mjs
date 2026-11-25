import { DatabaseSync } from "node:sqlite";
import { createHash } from "node:crypto";
const sh=v=>createHash("sha256").update(v).digest("hex").slice(0,12);
const db=new DatabaseSync("C:/Users/Administrator/.mengbot/messages.db",{readOnly:true});
const tables=db.prepare("SELECT name,sql FROM sqlite_master WHERE type='table'").all();
console.log("TABLES:", tables.map(t=>t.name).join(", "));
for(const t of tables){ console.log("---",t.name,"---"); console.log(t.sql); }
