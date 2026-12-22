"""Runtime status, PID, password verification, and bot process helpers (no discord dependency)."""

from __future__ import annotations

import hmac
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from config import (
    ALLOWED_GUILD_ID,
    BASE_DIR,
    BOT_ACTIVITY_TEXT,
    BOT_CONTROL_PASSWORD,
    BOT_STATUS_MODE,
    CONTROL_FILE,
    DATA_DIR,
    DB_PATH,
    HEARTBEAT_TIMEOUT_SECONDS,
    PID_FILE,
    STATUS_FILE,
    ensure_data_dir,
)


def write_status_state(
    online: bool,
    status_file: Path = STATUS_FILE,
    pid: int | None = None,
) -> None:
    """Atomically write the bot online/offline and DND status to disk."""
    ensure_data_dir()
    status_file.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "online": bool(online),
        "status": BOT_STATUS_MODE,
        "activity": f"Playing {BOT_ACTIVITY_TEXT}",
        "guild_id": ALLOWED_GUILD_ID,
        "pid": pid if pid is not None else os.getpid(),
        "updated_at": time.time(),
    }
    fd, tmp_path = tempfile.mkstemp(
        dir=str(status_file.parent), prefix=".status_", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(tmp_path, status_file)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def is_pid_alive(pid: int | None) -> bool:
    """Return True if the given OS PID exists and is running."""
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read_pid_file(pid_file: Path = PID_FILE) -> int | None:
    """Read bot PID from disk if present and valid."""
    if not pid_file.exists():
        return None
    try:
        return int(pid_file.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return None


def read_bot_status(
    status_file: Path = STATUS_FILE,
    pid_file: Path = PID_FILE,
    timeout_seconds: int = HEARTBEAT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Read runtime bot status and verify heartbeat + process liveness."""
    default = {
        "online": False,
        "status": BOT_STATUS_MODE,
    }
    if not status_file.exists():
        return default

    try:
        data = json.loads(status_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default

    reported_online = bool(data.get("online", False))
    updated_at = float(data.get("updated_at", 0.0))
    age = time.time() - updated_at
    pid = data.get("pid") or read_pid_file(pid_file)

    is_alive = reported_online and age <= timeout_seconds and is_pid_alive(pid)
    return {
        "online": is_alive,
        "status": str(data.get("status", BOT_STATUS_MODE)).lower(),
    }


def verify_control_password(password: str) -> bool:
    """Verify the dashboard activation/deactivation password."""
    return hmac.compare_digest(password, BOT_CONTROL_PASSWORD)


def _write_app_state_db(key: str, value: str, db_path: Path = DB_PATH) -> None:
    """Persist a key-value state entry in SQLite moderation.db."""
    ensure_data_dir()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        with conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            conn.execute(
                """
                INSERT INTO app_state (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
                """,
                (key, value, time.time()),
            )
    finally:
        conn.close()


def _read_app_state_db(key: str, db_path: Path = DB_PATH) -> str | None:
    """Read a key-value state entry from SQLite moderation.db if present."""
    if not db_path.exists():
        return None
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='app_state'"
        ).fetchone()
        if not row:
            return None
        res = conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
        return str(res[0]) if res else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def is_bot_activated(
    control_file: Path = CONTROL_FILE,
    db_path: Path = DB_PATH,
) -> bool:
    """Return True if the bot is enabled to run (defaults to True on fresh install)."""
    db_val = _read_app_state_db("bot_activated", db_path=db_path)
    if db_val is not None:
        return db_val == "1"

    if not control_file.exists():
        return True
    try:
        data = json.loads(control_file.read_text(encoding="utf-8"))
        return bool(data.get("activated", True))
    except (OSError, json.JSONDecodeError):
        return True


def set_bot_activated(
    activated: bool,
    control_file: Path = CONTROL_FILE,
    db_path: Path = DB_PATH,
) -> None:
    """Persist whether the bot is activated or deactivated in both SQLite and control.json."""
    _write_app_state_db("bot_activated", "1" if activated else "0", db_path=db_path)
    _write_app_state_db("bot_status", "online" if activated else "offline", db_path=db_path)

    ensure_data_dir()
    control_file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=str(control_file.parent), prefix=".control_", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"activated": bool(activated), "updated_at": time.time()}, handle)
        os.replace(tmp_path, control_file)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def resolve_python_executable(base_dir: Path = BASE_DIR) -> str:
    """Prefer the workspace virtualenv Python so discord.py is always available."""
    venv_python = base_dir / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python)
    return sys.executable


def _read_status_pid(status_file: Path = STATUS_FILE) -> int | None:
    """Read the PID recorded inside status.json if present."""
    if not status_file.exists():
        return None
    try:
        data = json.loads(status_file.read_text(encoding="utf-8"))
        pid = int(data.get("pid") or 0)
        return pid if pid > 0 else None
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def _find_running_bot_pids(base_dir: Path = BASE_DIR) -> set[int]:
    """Scan /proc for any live python process running this project's bot.py."""
    pids: set[int] = set()
    proc_dir = Path("/proc")
    if not proc_dir.exists():
        return pids

    target_script = (base_dir / "bot.py").resolve()
    target_dir = base_dir.resolve()
    my_pid = os.getpid()

    for entry in proc_dir.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == my_pid:
            continue
        try:
            raw_args = (entry / "cmdline").read_bytes().split(b"\x00")
            args = [a.decode("utf-8", errors="ignore") for a in raw_args if a]
            if not args:
                continue
            for arg in args:
                if "bot.py" not in arg:
                    continue
                arg_path = Path(arg)
                if arg_path.is_absolute():
                    if arg_path.resolve() == target_script:
                        pids.add(pid)
                        break
                else:
                    cwd_link = (entry / "cwd").resolve()
                    if (cwd_link / arg_path).resolve() == target_script or cwd_link == target_dir:
                        pids.add(pid)
                        break
        except OSError:
            continue
    return pids


def _collect_live_bot_pids(
    pid_file: Path = PID_FILE,
    status_file: Path = STATUS_FILE,
    base_dir: Path = BASE_DIR,
) -> set[int]:
    """Return all live OS PIDs belonging to this bot from pidfile, status.json, and /proc."""
    candidates: set[int] = set()
    for maybe_pid in (read_pid_file(pid_file), _read_status_pid(status_file)):
        if maybe_pid and is_pid_alive(maybe_pid):
            candidates.add(maybe_pid)
    candidates.update(pid for pid in _find_running_bot_pids(base_dir) if is_pid_alive(pid))
    return candidates


def is_bot_running(
    pid_file: Path = PID_FILE,
    status_file: Path = STATUS_FILE,
    base_dir: Path = BASE_DIR,
) -> bool:
    """Return True if the bot process is currently alive or actively online."""
    if _collect_live_bot_pids(pid_file=pid_file, status_file=status_file, base_dir=base_dir):
        return True
    return bool(read_bot_status(status_file=status_file, pid_file=pid_file).get("online", False))


def start_bot_process(
    base_dir: Path = BASE_DIR,
    data_dir: Path = DATA_DIR,
    pid_file: Path = PID_FILE,
    control_file: Path = CONTROL_FILE,
    status_file: Path = STATUS_FILE,
    db_path: Path = DB_PATH,
    wait_seconds: float = 3.0,
) -> int | None:
    """Mark bot activated, launch bot.py in the background, and wait briefly for readiness."""
    set_bot_activated(True, control_file=control_file, db_path=db_path)
    live_pids = _collect_live_bot_pids(pid_file=pid_file, status_file=status_file, base_dir=base_dir)
    if live_pids:
        existing_pid = next(iter(live_pids))
        pid_file.write_text(str(existing_pid), encoding="utf-8")
        return existing_pid

    ensure_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = data_dir / "bot.log"
    bot_script = base_dir / "bot.py"
    with open(log_path, "a", encoding="utf-8") as log_handle:
        proc = subprocess.Popen(
            [resolve_python_executable(base_dir), str(bot_script)],
            cwd=str(base_dir),
            stdout=subprocess.DEVNULL,
            stderr=log_handle,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )

    pid_file.write_text(str(proc.pid), encoding="utf-8")
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return None
        if read_bot_status(status_file=status_file, pid_file=pid_file).get("online"):
            break
        time.sleep(0.2)
    return proc.pid if proc.poll() is None else None


def stop_bot_process(
    pid_file: Path = PID_FILE,
    status_file: Path = STATUS_FILE,
    control_file: Path = CONTROL_FILE,
    base_dir: Path = BASE_DIR,
    db_path: Path = DB_PATH,
    timeout_seconds: float = 5.0,
) -> None:
    """Deactivate and terminate every running bot process cleanly, then mark offline."""
    set_bot_activated(False, control_file=control_file, db_path=db_path)
    pids = _collect_live_bot_pids(pid_file=pid_file, status_file=status_file, base_dir=base_dir)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    deadline = time.monotonic() + max(0.0, timeout_seconds)
    while time.monotonic() < deadline and any(is_pid_alive(p) for p in pids):
        time.sleep(0.1)

    for pid in pids:
        if is_pid_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    write_status_state(online=False, status_file=status_file, pid=0)
    try:
        pid_file.unlink(missing_ok=True)
    except OSError:
        pass
