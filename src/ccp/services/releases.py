"""发版/回滚与测试闭环。

生产仓库只做 git 只读查询；发版动作交给老板提供的
``D:\\Chatbot\\ops\\release.ps1``，本模块只负责参数校验、后台启动、
状态文件/日志读取，以及 staging pytest 的启动与结果解析。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import repo_root

TAG_RE = re.compile(r"^prod-stable-v\d+\.\d+\.\d+$")
RUNNING_STATES = {"starting", "validated", "backup", "promoting", "smoke", "verifying"}
TERMINAL_STATES = {"done", "rolled_back", "failed"}
PROD_PORT = 8787
LAUNCH_FILE = "release-launch.json"
# Windows 进程脱离：DETACHED_PROCESS 让子进程不共享控制台，
# CREATE_NEW_PROCESS_GROUP + CREATE_BREAKAWAY_FROM_JOB 尽量脱离父作业对象。
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
DETACHED_FLAGS = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB
_START_LOCK = threading.Lock()


class ReleaseBusy(RuntimeError):
    pass


class ReleaseValidation(ValueError):
    pass


class TestBusy(RuntimeError):
    pass


class TestReadOnly(RuntimeError):
    pass


_LAUNCHED: dict[str, tuple[int, float]] = {}


def _iso(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time()).isoformat(timespec="seconds")


def _parse_ts(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _age_minutes(value: Any) -> float | None:
    ts = _parse_ts(value)
    if ts is None:
        return None
    return max(0.0, (time.time() - ts) / 60.0)


def _pid_alive(pid: Any) -> bool:
    try:
        number = int(pid)
    except (TypeError, ValueError):
        return False
    if number <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, number)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and int(code.value) == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(number, 0)
        return True
    except OSError:
        return False


def _git(app_dir: Path | str, *args: str, timeout: int = 10) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(app_dir), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _popen(command, **kwargs):
    """Single seam for tests; do not monkeypatch subprocess.Popen globally."""
    return subprocess.Popen(command, **kwargs)


def git_current(app_dir: Path | str) -> dict[str, str]:
    tag = ""
    described = _git(app_dir, "describe", "--tags", "--exact-match", "HEAD")
    if described.returncode == 0:
        tag = described.stdout.strip()
    commit = ""
    head = _git(app_dir, "rev-parse", "--short", "HEAD")
    if head.returncode == 0:
        commit = head.stdout.strip()
    version = tag[len("prod-stable-v") :] if tag.startswith("prod-stable-v") else ""
    return {"version": version, "tag": tag, "commit": commit}


def git_tags(app_dir: Path | str) -> list[dict[str, str]]:
    fmt = "%(refname:short)%09%(objectname)%09%(objecttype)"
    proc = _git(app_dir, "for-each-ref", "--sort=-creatordate", "--format=" + fmt, "refs/tags/prod-stable-v*")
    if proc.returncode != 0:
        return []
    items: list[dict[str, str]] = []
    for line in (proc.stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        tag, commit, kind = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if kind != "tag" or not TAG_RE.match(tag):
            continue
        date = ""
        log = _git(app_dir, "log", "-1", "--format=%cI", tag)
        if log.returncode == 0:
            date = log.stdout.strip()
        items.append({"tag": tag, "commit": commit, "date": date})
    items.sort(key=lambda item: item.get("date") or "", reverse=True)
    return items


def git_tag_type(app_dir: Path | str, tag: str) -> str:
    proc = _git(app_dir, "cat-file", "-t", tag)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def git_is_ancestor(app_dir: Path | str, tag: str) -> bool:
    return _git(app_dir, "merge-base", "--is-ancestor", tag, "HEAD").returncode == 0


def _read_text(path: Path) -> str:
    """PowerShell 5.1 会写 UTF-8 BOM/UTF-16LE；pytest 子进程在中文 Windows 可能写 GBK。"""
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace")
    for encoding in ("utf-8", "gbk", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(_read_text(path))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _run_dir(settings) -> Path:
    path = Path(getattr(settings, "ops_run_dir", "") or r"D:\Chatbot\run")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _launch_path(settings) -> Path:
    return _run_dir(settings) / LAUNCH_FILE


def read_launch(settings) -> dict | None:
    """读取持久化的执行器记录；控制面重启后靠它接管同一 release_id/pid。"""
    value = _read_json(_launch_path(settings))
    return value if isinstance(value, dict) else None


def _write_launch(settings, value: dict) -> None:
    _write_json(_launch_path(settings), value)


def _parse_lock_pid(lock: dict | None, spawned_at: float) -> tuple[int, str]:
    if not lock:
        return 0, ""
    try:
        pid = int(lock.get("pid") or 0)
    except (TypeError, ValueError):
        return 0, ""
    started = _parse_ts(lock.get("started_at"))
    if not _pid_alive(pid):
        return 0, ""
    # 只接受本次拉起后写入的锁，避免接到上一次残留。
    if started is not None and started < spawned_at - 120:
        return 0, ""
    return pid, str(lock.get("id") or "")


def _wait_for_lock(settings, spawned_at: float, timeout: float) -> tuple[int, str]:
    deadline = time.time() + max(0.0, float(timeout))
    while True:
        pid, rid = _parse_lock_pid(read_lock(settings), spawned_at)
        if pid:
            return pid, rid
        if time.time() >= deadline:
            return 0, ""
        time.sleep(0.1)


def _spawn_executor(settings, command: list[str], cwd: str, log_path: Path) -> tuple[int, str]:
    """启动执行器，返回 (pid, mode)。

    默认在 Windows 上走 ``cmd /c start "" /b``：cmd 立即退出，真正的
    powershell 执行器被挂到已死的 cmd 下，不再属于 8788 的进程树，
    ``taskkill /F /T`` 杀 8788 不会带走它。pid 由 release.ps1 写入的
    ``release.lock`` 回读，保证与执行器 ``$PID`` 一致。
    测试/非 Windows 走 DETACHED_PROCESS 的 Popen 兜底。
    """
    mode = str(getattr(settings, "release_spawn_mode", "cmd-start") or "cmd-start").lower()
    if os.name == "nt" and mode in {"cmd-start", "auto"}:
        wrapped = ["cmd.exe", "/c", "start", "", "/b", *command]
        log_path.touch(exist_ok=True)
        _popen(
            wrapped,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return 0, "cmd-start"

    flags = DETACHED_FLAGS if os.name == "nt" else 0
    log_path.touch(exist_ok=True)
    with log_path.open("ab") as handle:
        try:
            process = _popen(
                command,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                creationflags=flags,
            )
        except OSError:
            # 父作业对象不允许 breakaway 时退回纯 DETACHED。
            process = _popen(
                command,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            )
    return int(process.pid), "popen"



def _app_dir(settings) -> Path:
    return Path(getattr(settings, "release_app_dir", "") or r"D:\Chatbot\app")


def _script(settings) -> Path:
    return Path(getattr(settings, "release_script", "") or r"D:\Chatbot\ops\release.ps1")


def read_status(settings) -> dict | None:
    value = _read_json(_run_dir(settings) / "release-status.json")
    return value if isinstance(value, dict) else None


def read_lock(settings) -> dict | None:
    value = _read_json(_run_dir(settings) / "release.lock")
    return value if isinstance(value, dict) else None


def is_production(settings) -> bool:
    try:
        if int(getattr(settings, "port", 0) or 0) == PROD_PORT:
            return True
    except (TypeError, ValueError):
        pass
    db = str(getattr(settings, "db_path", "") or "").lower()
    data = str(getattr(settings, "data_dir", "") or "").lower()
    if "staging" in db or "staging" in data:
        return False
    return db.startswith("d:\\chatbot\\data") or data.startswith("d:\\chatbot\\data")


def release_active(settings, status: dict | None = None, lock: dict | None = None) -> bool:
    launch = read_launch(settings)
    if launch:
        if _pid_alive(launch.get("pid")):
            return True
        # 刚拉起、pid 还没从 release.lock 回读到：短暂视为进行中，防第二个执行器。
        if not launch.get("pid"):
            age = _age_minutes(launch.get("started_at"))
            if age is not None and age <= 2:
                return True
    status = status if status is not None else read_status(settings)
    if not status or str(status.get("state") or "") not in RUNNING_STATES:
        return False
    lock = lock if lock is not None else read_lock(settings)
    if lock:
        if _pid_alive(lock.get("pid")):
            return True
        age = _age_minutes(lock.get("started_at"))
        if age is not None and age <= 30:
            return True
    for key in ("updated_at", "started_at"):
        age = _age_minutes(status.get(key))
        if age is not None and age <= 30:
            return True
    return False


def _launched_active() -> bool:
    for rid, (pid, _started) in list(_LAUNCHED.items()):
        if _pid_alive(pid):
            return True
        _LAUNCHED.pop(rid, None)
    return False


def _history(settings, limit: int = 5) -> list[dict]:
    rows: list[tuple[float, Path]] = []
    directory = _run_dir(settings) / "releases"
    if directory.is_dir():
        for path in directory.glob("*.json"):
            try:
                rows.append((path.stat().st_mtime, path))
            except OSError:
                continue
    rows.sort(key=lambda pair: pair[0], reverse=True)
    items: list[dict] = []
    for _, path in rows[: max(1, int(limit))]:
        value = _read_json(path, {})
        if not isinstance(value, dict):
            continue
        items.append(
            {
                "id": value.get("id") or path.stem,
                "tag": value.get("tag") or "",
                "previous": value.get("previous") or "",
                "dry_run": bool(value.get("dry_run")),
                "state": value.get("state") or "",
                "started_at": value.get("started_at") or "",
                "finished_at": value.get("finished_at") or "",
                "exit_code": value.get("exit_code"),
                "log": value.get("log") or "",
            }
        )
    return items


def _effective_status(launch: dict | None, status: dict | None) -> dict | None:
    """把持久化 launch 与 release-status.json 合成一个视图。

    旧任务/新任务可能在同一个 release-status.json 上互相覆盖；以 launch.id
    为准，id 不一致时不让另一份状态劫持当前视图。
    """
    if not launch:
        return status
    merged = dict(status or {})
    if not status:
        # 执行器还没写第一版 status：先用 launch 记录撑住视图，避免返回空对象。
        for key in ("id", "tag", "dry_run", "started_at", "state"):
            if launch.get(key) is not None:
                merged[key] = launch[key]
        merged["log"] = launch.get("log") or ""
    merged["pid"] = launch.get("pid") or merged.get("pid")
    merged["executor_mode"] = launch.get("mode") or merged.get("executor_mode") or ""
    merged["launch_id"] = launch.get("id") or ""
    if status and str(status.get("id") or "") != str(launch.get("id") or ""):
        merged["status_conflict"] = str(status.get("id") or "")
        for key in ("id", "tag", "dry_run", "started_at"):
            if launch.get(key) is not None:
                merged[key] = launch[key]
        merged["log"] = launch.get("log") or merged.get("log") or ""
        merged["state"] = str(launch.get("state") or "starting")
    return merged


def release_snapshot(settings) -> dict:
    status = read_status(settings)
    launch = read_launch(settings)
    return {
        "current": git_current(_app_dir(settings)),
        "tags": git_tags(_app_dir(settings)),
        "status": _effective_status(launch, status),
        "launch": launch,
        "history": _history(settings),
        "active": release_active(settings, status) or _launched_active(),
        "production": is_production(settings),
    }


def _validate_tag(settings, tag: str) -> str:
    tag = str(tag or "").strip()
    if not TAG_RE.match(tag):
        raise ReleaseValidation("invalid_tag_format")
    if git_tag_type(_app_dir(settings), tag) != "tag":
        raise ReleaseValidation("annotated_tag_not_found")
    return tag


def start_release(
    settings,
    *,
    tag: str,
    dry_run: bool = False,
    force_window: bool = False,
    rollback: bool = False,
) -> dict:
    # 同一控制面内串行；跨进程由 release.lock + 持久化 launch 记录兜底。
    with _START_LOCK:
        if release_active(settings) or _launched_active():
            raise ReleaseBusy("release_in_progress")
        tag = _validate_tag(settings, tag)
        current = git_current(_app_dir(settings))
        if rollback:
            if tag == current.get("tag"):
                raise ReleaseValidation("tag_is_current")
            if not git_is_ancestor(_app_dir(settings), tag):
                raise ReleaseValidation("target_tag_is_not_older")
            dry_run = False
            force_window = True
        script_path = _script(settings)
        if not script_path.exists():
            raise ReleaseValidation("release_script_not_found")
        run_dir = _run_dir(settings)
        rid = time.strftime("%Y%m%d-%H%M%S")
        console_log = run_dir / ("release-" + rid + ".console.log")
        command = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
            "-Tag",
            tag,
        ]
        if dry_run:
            command.append("-DryRun")
        if force_window:
            command.append("-ForceWindow")
        launch = {
            "id": rid,
            "pid": 0,
            "mode": "",
            "state": "starting",
            "tag": tag,
            "dry_run": bool(dry_run),
            "rollback": bool(rollback),
            "force_window": bool(force_window),
            "started_at": _iso(),
            # 执行器自己写 release-<id>.log；控制台另开路径，避免文件锁。
            "log": str(run_dir / ("release-" + rid + ".log")),
            "console_log": str(console_log),
        }
        _write_launch(settings, launch)
        spawned_at = time.time()
        try:
            pid, mode = _spawn_executor(settings, command, str(script_path.parent), console_log)
            if mode == "cmd-start":
                # cmd start 不返回孙进程 pid；由 release.ps1 的 release.lock 回读。
                wait = float(getattr(settings, "release_lock_timeout", 6.0) or 0)
                pid, executor_id = _wait_for_lock(settings, spawned_at, wait)
                if executor_id:
                    launch["id"] = executor_id
                    rid = executor_id
                    launch["log"] = str(run_dir / ("release-" + executor_id + ".log"))
            launch["pid"] = int(pid or 0)
            launch["mode"] = mode
            _write_launch(settings, launch)
        except Exception as exc:
            launch["state"] = "failed"
            launch["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
            _write_launch(settings, launch)
            raise
        if pid:
            _LAUNCHED[rid] = (int(pid), time.time())
        return {
            "id": rid,
            "tag": tag,
            "dry_run": bool(dry_run),
            "rollback": bool(rollback),
            "force_window": bool(force_window),
            "log": launch["console_log"],
            "pid": int(pid or 0),
            "executor_mode": mode,
            "state": "starting",
        }


def status_raw(settings) -> dict | None:
    return _effective_status(read_launch(settings), read_status(settings))


def log_tail(settings, lines: int = 40) -> dict:
    status = status_raw(settings) or {}
    path_text = str(status.get("log") or "")
    path = Path(path_text) if path_text else None
    root = _run_dir(settings).resolve()
    if path is not None:
        try:
            resolved = path.resolve()
            if resolved.parent != root and root not in resolved.parents:
                path = None
        except OSError:
            path = None
    if path is None or not path.exists():
        return {"path": str(path or ""), "lines": []}
    try:
        text = _read_text(path)
    except OSError:
        return {"path": str(path), "lines": []}
    return {"path": str(path), "lines": text.splitlines()[-max(1, min(int(lines), 200)) :]}


# ----------------------------------------------------------------- tests
def _parse_pytest(text: str) -> dict:
    passed = 0
    failed = 0
    match = re.search(r"(\d+)\s+passed", text)
    if match:
        passed = int(match.group(1))
    match = re.search(r"(\d+)\s+failed", text)
    if match:
        failed = int(match.group(1))
    failed_items = [line.strip() for line in text.splitlines() if line.strip().startswith("FAILED ")]
    return {"passed": passed, "failed": failed, "failed_items": failed_items}


def _parse_smoke(text: str) -> dict:
    passed = 0
    total = 0
    match = re.search(r"SMOKE\s+(\d+)/(\d+)\s+passed", text)
    if match:
        passed, total = int(match.group(1)), int(match.group(2))
    failed_items = [line.strip() for line in text.splitlines() if " FAIL " in line or line.strip().startswith("FAIL ")]
    return {"passed": passed, "failed": max(0, total - passed), "failed_items": failed_items}


def _evidence_item(kind: str, path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        text = _read_text(path)
        stat = path.stat()
    except OSError:
        return None
    parsed = _parse_pytest(text) if kind == "pytest" else _parse_smoke(text)
    state = "passed" if parsed["failed"] == 0 and parsed["passed"] > 0 else "failed"
    return {
        "kind": kind,
        "state": state,
        "passed": parsed["passed"],
        "failed": parsed["failed"],
        "failed_items": parsed["failed_items"],
        "started_at": _iso(stat.st_mtime),
        "finished_at": _iso(stat.st_mtime),
        "log": str(path),
        "source": "evidence",
    }


def _latest_evidence(kind: str) -> dict | None:
    root = repo_root() / "docs" / "evidence"
    files = sorted(root.glob("v*/" + ("pytest.txt" if kind == "pytest" else "smoke-isolated.txt")), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    for path in files:
        item = _evidence_item(kind, path)
        if item:
            return item
    return None


def test_active(settings) -> bool:
    path = _run_dir(settings) / "test-status.json"
    status = _read_json(path, {})
    if not isinstance(status, dict) or status.get("state") != "running":
        return False
    if _pid_alive(status.get("pid")):
        return True
    age = _age_minutes(status.get("started_at"))
    return age is not None and age <= 30


def test_snapshot(settings) -> dict:
    current = _read_json(_run_dir(settings) / "test-status.json", None)
    if isinstance(current, dict) and current.get("log"):
        tail = log_tail_for(Path(str(current["log"])), 40)
        current = {**current, "tail": tail}
    items = []
    for kind in ("pytest", "smoke"):
        item = _latest_evidence(kind)
        if item:
            items.append(item)
    return {
        "items": items,
        "current": current if isinstance(current, dict) else None,
        "read_only": is_production(settings),
        "reason": "production_read_only" if is_production(settings) else "",
        "active": test_active(settings),
    }


def log_tail_for(path: Path, lines: int = 40) -> list[str]:
    try:
        text = _read_text(path)
    except OSError:
        return []
    return text.splitlines()[-max(1, min(int(lines), 200)) :]


def _finish_test(process: subprocess.Popen, log_path: Path, status_path: Path, rid: str, started: str) -> None:
    try:
        code = process.wait()
    except Exception as exc:  # pragma: no cover - defensive
        code = -1
        error = "%s: %s" % (type(exc).__name__, str(exc)[:200])
    else:
        error = ""
    try:
        text = _read_text(log_path)
    except OSError:
        text = ""
    parsed = _parse_pytest(text)
    state = "passed" if code == 0 and parsed["failed"] == 0 else "failed"
    payload = {
        "id": rid,
        "kind": "pytest",
        "state": state,
        "started_at": started,
        "finished_at": _iso(time.time()),
        "exit_code": int(code),
        "passed": parsed["passed"],
        "failed": parsed["failed"],
        "failed_items": parsed["failed_items"],
        "log": str(log_path),
        "tail": text.splitlines()[-40:],
        "error": error,
    }
    try:
        _write_json(status_path, payload)
    except OSError:
        pass


def start_test_run(settings) -> dict:
    if is_production(settings):
        raise TestReadOnly("production_read_only")
    if test_active(settings):
        raise TestBusy("test_in_progress")
    root = repo_root()
    python = root / ".venv" / "Scripts" / "python.exe"
    if not python.exists():
        python = Path(sys.executable)
    run_dir = _run_dir(settings)
    rid = time.strftime("%Y%m%d-%H%M%S")
    log_path = run_dir / ("test-" + rid + ".log")
    status_path = run_dir / "test-status.json"
    started = _iso()
    payload = {
        "id": rid,
        "kind": "pytest",
        "state": "running",
        "started_at": started,
        "finished_at": None,
        "exit_code": None,
        "passed": None,
        "failed": None,
        "failed_items": [],
        "log": str(log_path),
        "tail": [],
        "error": "",
    }
    _write_json(status_path, payload)
    env = {key: value for key, value in os.environ.items() if not key.startswith("CCP_")}
    temp_dir = root / ".pytest_tmp"
    try:
        temp_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    env["TMP"] = str(temp_dir)
    env["TEMP"] = str(temp_dir)
    env["PYTHONPATH"] = str(root / "src")
    try:
        with log_path.open("wb") as handle:
            process = _popen(
                [str(python), "-m", "pytest", "-q"],
                cwd=str(root),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except Exception as exc:
        payload.update({"state": "failed", "finished_at": _iso(), "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])})
        _write_json(status_path, payload)
        raise
    payload["pid"] = int(process.pid)
    _write_json(status_path, payload)
    threading.Thread(target=_finish_test, args=(process, log_path, status_path, rid, started), daemon=True).start()
    return {"id": rid, "kind": "pytest", "state": "running", "log": str(log_path), "pid": int(process.pid)}
