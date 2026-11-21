"""Local privacy audit for the Chatbot duty instance.

Read-only. Prints counts, paths and PASS/FAIL only: never prints message
content, database rows, tokens, passwords, UINs, or group ids.

    python scripts/privacy_audit.py

Exit 0 = all checks pass. Exit 1 = at least one check failed.
"""

from __future__ import annotations

import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\Chatbot")
APP = ROOT / "app"
DB = ROOT / "data" / "ccp.db"
CFG = ROOT / "config" / "ccp.env"
LOGS = ROOT / "logs"
DOCS = ROOT / "docs"

TEXT_SUFFIXES = {".md", ".txt", ".log", ".json", ".yaml", ".yml", ".html", ".css", ".js", ".py"}


def run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")


def git(*args: str) -> subprocess.CompletedProcess:
    return run(["git", "-C", str(APP), *args])


def read_text_files(root: Path) -> tuple[str, int]:
    chunks: list[str] = []
    count = 0
    if not root.exists():
        return "", 0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:8000]:
            continue
        chunks.append(data.decode("utf-8", errors="replace"))
        count += 1
    return "\n".join(chunks), count


def cfg_secrets() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if not CFG.exists():
        return out
    for line in CFG.read_text(encoding="utf-8-sig").splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if not re.search(r"(?i)(TOKEN|PASSWORD|PASSWD|SECRET|API_KEY|_KEY$)", key):
            continue
        if len(value) < 8:
            continue
        if any(mark in value.lower() for mark in ("<", ">", "your", "example", "changeme", "***")):
            continue
        out.append((key, value))
    return out


def acl_principals(path: Path) -> set[str]:
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        f"(Get-Acl -LiteralPath '{path}').Access | "
        "ForEach-Object { $_.IdentityReference.Value }"
    )
    result = run(["powershell.exe", "-NoLogo", "-NoProfile", "-Command", ps])
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def main() -> int:
    checks: list[tuple[str, str, bool, str]] = []

    def add(cid: str, name: str, ok: bool, evidence: str) -> None:
        checks.append((cid, name, ok, evidence))

    # P1: ignore rules
    ignore_lines = []
    ignore_ok = True
    for rel in ("data/ccp.db", "logs/ccp.log", ".env", "config/ccp.env", "run/ccp.pid"):
        r = git("check-ignore", "-v", "--no-index", rel)
        if r.returncode != 0:
            ignore_ok = False
            ignore_lines.append(rel + " -> NOT IGNORED")
        else:
            ignore_lines.append(r.stdout.strip())
    add("P1", ".gitignore covers data/logs/db/env/run", ignore_ok, "; ".join(ignore_lines))

    # P2: tracked sensitive files
    tracked = [x for x in git("ls-files").stdout.splitlines() if x]
    bad = [
        x for x in tracked
        if re.search(r"(^|/)(data|logs|run|config)/", x)
        or re.search(r"\.(db|db-wal|db-shm|sqlite|sqlite3|log|pem|key|pfx|p12)$", x, re.I)
        or re.search(r"(^|/)\.env($|\.)", x, re.I)
    ]
    add("P2", "no sensitive file is tracked by git", not bad,
        f"tracked={len(tracked)} sensitive={len(bad)}" + ("" if not bad else " paths=" + ",".join(bad[:5])))

    # P3/P4: recall_archive lives only in the local main db
    table_ok = False
    row_count = -1
    db_file = ""
    if DB.exists():
        try:
            conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True, timeout=5)
            try:
                dbs = conn.execute("PRAGMA database_list").fetchall()
                db_file = next((row[2] for row in dbs if row[1] == "main"), "")
                table = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='recall_archive'"
                ).fetchone()
                table_ok = bool(table) and Path(db_file).resolve() == DB.resolve()
                if table_ok:
                    row_count = int(conn.execute("SELECT COUNT(*) FROM recall_archive").fetchone()[0])
            finally:
                conn.close()
        except Exception as exc:
            db_file = "error:" + type(exc).__name__
    add("P3", "recall_archive exists only in local ccp.db", table_ok,
        f"main_file={db_file} rows={row_count}")

    refs = [x for x in git("grep", "-n", "recall_archive", "--", ".").stdout.splitlines() if x]
    src_refs = [x for x in refs if x.startswith("src/")]
    code_ok = bool(src_refs) and all(
        x.startswith("src/ccp/services/antirevoke.py:") for x in src_refs
    )
    add("P4", "SQL access to recall_archive only in antirevoke service", code_ok,
        f"refs={len(refs)} src_refs={len(src_refs)} files=" +
        ",".join(sorted({x.split(":", 1)[0] for x in src_refs})))

    # P5/P6: logs contain neither archive marker nor exact message content
    log_text, log_files = read_text_files(LOGS)
    archive_hits = log_text.count("recall_archive")
    add("P5", "logs contain no recall_archive marker", archive_hits == 0,
        f"log_files={log_files} hits={archive_hits}")

    msg_count = 0
    msg_hits = 0
    if DB.exists():
        try:
            conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True, timeout=5)
            try:
                rows = conn.execute(
                    "SELECT content FROM messages WHERE content IS NOT NULL AND length(content) >= 8"
                ).fetchall()
                msg_count = len(rows)
                for (content,) in rows:
                    if content and content in log_text:
                        msg_hits += 1
            finally:
                conn.close()
        except Exception:
            msg_hits = -1
    add("P6", "logs contain no exact message content", msg_hits == 0,
        f"messages_checked={msg_count} exact_hits={msg_hits}")

    # P7/P8: local docs do not leak message content or configured secrets
    doc_text, doc_files = read_text_files(DOCS)
    doc_msgs = 0
    if DB.exists():
        try:
            conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True, timeout=5)
            try:
                rows = conn.execute(
                    "SELECT content FROM messages WHERE content IS NOT NULL AND length(content) >= 8"
                ).fetchall()
                for (content,) in rows:
                    if content and content in doc_text:
                        doc_msgs += 1
            finally:
                conn.close()
        except Exception:
            doc_msgs = -1
    add("P7", "local docs contain no exact message content", doc_msgs == 0,
        f"doc_files={doc_files} exact_hits={doc_msgs}")

    secrets = cfg_secrets()
    secret_hits = 0
    hit_keys: list[str] = []
    for key, value in secrets:
        if value in log_text or value in doc_text:
            secret_hits += 1
            hit_keys.append(key)
    add("P8", "logs and docs contain no configured secret value", secret_hits == 0,
        f"keys_checked={len(secrets)} hits={secret_hits}" +
        ("" if not hit_keys else " keys=" + ",".join(hit_keys)))

    # P9: gateway password is env-only
    main_rs = APP / "desktop" / "src-tauri" / "src" / "main.rs"
    env_reads = 0
    literal_hits = 0
    if main_rs.exists():
        text = main_rs.read_text(encoding="utf-8", errors="replace")
        env_reads = len(re.findall(r'env::var\("CCP_GATEWAY_ADMIN_PASSWORD"\)', text))
        literal_hits = len(re.findall(
            r'CCP_GATEWAY_ADMIN_PASSWORD\s*,\s*"', text
        )) + len(re.findall(r'CCP_GATEWAY_ADMIN_PASSWORD\s*=\s*"', text))
    add("P9", "gateway password is read from env, no literal", env_reads >= 1 and literal_hits == 0,
        f"env_reads={env_reads} literal_hits={literal_hits}")

    # P10: local data directory ACL is not world-readable
    allowed = {"administrator", "administrators", "nt authority\\system", "system",
               "builtin\\administrators", "\\administrator"}
    broad = set()
    principals = acl_principals(ROOT / "data") | acl_principals(ROOT / "config")
    for p in principals:
        low = p.lower()
        if low not in allowed and "administrator" not in low and "system" not in low:
            broad.add(p)
    add("P10", "data/config ACL limited to Administrator + SYSTEM", not broad,
        "principals=" + ",".join(sorted(principals)) + " broad=" + ",".join(sorted(broad)))

    # P11: no third-party telemetry SDK in the control plane
    telemetry = []
    for path in list((APP / "src").rglob("*.py")) + list((APP / "desktop" / "src-tauri" / "src").rglob("*.rs")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace").lower()
        except OSError:
            continue
        for token in ("sentry", "posthog", "mixpanel", "bugsnag", "amplitude", "segment.io"):
            if token in text:
                telemetry.append(path.relative_to(APP).as_posix())
    add("P11", "no third-party telemetry SDK in source", not telemetry,
        f"hits={len(telemetry)}" + ("" if not telemetry else " files=" + ",".join(sorted(set(telemetry)))))

    # ------------------------------------------------------------------ print
    width = max(len(name) for _, name, _, _ in checks)
    for cid, name, ok, evidence in checks:
        tag = "PASS" if ok else "FAIL"
        print(f"{cid} {tag}  {name.ljust(width)}  [{evidence}]")
    passed = sum(1 for _, _, ok, _ in checks if ok)
    print()
    print(f"PRIVACY {passed}/{len(checks)} passed")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
