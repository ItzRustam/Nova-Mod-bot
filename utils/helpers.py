"""Utility helpers for duration parsing, permission checks, embeds, and bot status state."""

from __future__ import annotations

import hmac
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import discord

from config import (
    ALLOWED_GUILD_ID,
    BASE_DIR,
    BOT_ACTIVITY_TEXT,
    BOT_CONTROL_PASSWORD,
    BOT_STATUS_MODE,
    COLOR_ERROR,
    COLOR_INFO,
    COLOR_MOD,
    COLOR_SUCCESS,
    CONTROL_FILE,
    DATA_DIR,
    HEARTBEAT_TIMEOUT_SECONDS,
    PID_FILE,
    SERVER_NAME,
    STATUS_FILE,
    ensure_data_dir,
)

DURATION_PATTERN = re.compile(r"^\s*(?:(\d+)w)?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?\s*$", re.I)
MAX_TIMEOUT_SECONDS = 28 * 24 * 60 * 60  # Discord maximum timeout is 28 days


def parse_duration(raw: str) -> int | None:
    """Parse durations like '10m', '2h30m', '7d', '1w' into seconds.

    Returns None if the string is invalid or resolves to <= 0 seconds.
    """
    if not raw:
        return None
    stripped = raw.strip()
    if stripped.isdigit():
        seconds = int(stripped)
        return seconds if seconds > 0 else None

    match = DURATION_PATTERN.match(stripped)
    if not match or not any(match.groups()):
        return None

    weeks, days, hours, minutes, secs = (int(g or 0) for g in match.groups())
    total = (
        weeks * 7 * 86400
        + days * 86400
        + hours * 3600
        + minutes * 60
        + secs
    )
    return total if total > 0 else None


def format_duration(seconds: int | None) -> str:
    """Format a duration in seconds into a human-readable string."""
    if not seconds or seconds <= 0:
        return "0s"
    parts: list[str] = []
    units = [("w", 604800), ("d", 86400), ("h", 3600), ("m", 60), ("s", 1)]
    remaining = int(seconds)
    for suffix, unit_secs in units:
        if remaining >= unit_secs:
            qty, remaining = divmod(remaining, unit_secs)
            parts.append(f"{qty}{suffix}")
    return " ".join(parts)


def check_target_hierarchy(
    guild: discord.Guild,
    actor: discord.Member,
    target: discord.Member,
    bot_member: discord.Member | None = None,
) -> str | None:
    """Return an error reason string if actor or bot cannot moderate target, else None."""
    if target.id == actor.id:
        return "You cannot run this moderation action on yourself."
    if bot_member and target.id == bot_member.id:
        return "I cannot run this moderation action on myself."
    if target.id == guild.owner_id:
        return "You cannot moderate the server owner."
    if actor.id != guild.owner_id and target.top_role >= actor.top_role:
        return "You cannot moderate a member with an equal or higher role than yours."
    if bot_member and target.top_role >= bot_member.top_role:
        return "I cannot moderate a member with an equal or higher role than mine."
    return None


def is_allowed_guild(guild: discord.Guild | None) -> bool:
    """Verify the interaction/message originates exclusively from Nova Lagacy : The Rivival."""
    return guild is not None and guild.id == ALLOWED_GUILD_ID


def build_embed(
    title: str,
    description: str = "",
    color: int = COLOR_INFO,
    footer: str | None = None,
) -> discord.Embed:
    """Build a standard timestamped embed."""
    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_footer(text=footer or SERVER_NAME)
    return embed


def build_mod_embed(
    action: str,
    target: discord.abc.User | discord.Object,
    moderator: discord.abc.User,
    reason: str,
    case_id: int | None = None,
    duration_seconds: int | None = None,
    extra: str | None = None,
) -> discord.Embed:
    """Build a standardized moderation action embed."""
    color = COLOR_ERROR if action in {"BAN", "HACKBAN", "SOFTBAN", "KICK"} else COLOR_MOD
    if action in {"UNBAN", "UNTIMEOUT", "UNLOCK", "UNLOCKDOWN", "CLEARWARNS"}:
        color = COLOR_SUCCESS

    title = f"Case #{case_id} | {action}" if case_id else f"Moderation | {action}"
    embed = discord.Embed(
        title=title,
        color=color,
        timestamp=datetime.now(timezone.utc),
    )
    target_label = f"{target} (`{target.id}`)" if hasattr(target, "name") else f"`{target.id}`"
    embed.add_field(name="User", value=target_label, inline=True)
    embed.add_field(name="Moderator", value=f"{moderator.mention} (`{moderator.id}`)", inline=True)
    if duration_seconds:
        embed.add_field(name="Duration", value=format_duration(duration_seconds), inline=True)
    embed.add_field(name="Reason", value=reason or "No reason provided.", inline=False)
    if extra:
        embed.add_field(name="Details", value=extra, inline=False)
    embed.set_footer(text=f"{SERVER_NAME} • Moderation")
    return embed


async def try_dm_user(
    user: discord.abc.User,
    action: str,
    reason: str,
    duration_seconds: int | None = None,
) -> bool:
    """Attempt to DM a user about a moderation action; fails silently if DMs are closed."""
    if getattr(user, "bot", False):
        return False
    embed = build_embed(
        title=f"Moderation Notice — {SERVER_NAME}",
        description=f"You received a **{action}** in **{SERVER_NAME}**.",
        color=COLOR_MOD,
    )
    embed.add_field(name="Reason", value=reason or "No reason provided.", inline=False)
    if duration_seconds:
        embed.add_field(name="Duration", value=format_duration(duration_seconds), inline=True)
    try:
        await user.send(embed=embed)
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False


# ------------------------------------------------------------------
# Runtime Status & PID Helpers (for Streamlit Dashboard)
# ------------------------------------------------------------------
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


def is_bot_activated(control_file: Path = CONTROL_FILE) -> bool:
    """Return True if the bot is enabled to run (defaults to True before first deactivation)."""
    if not control_file.exists():
        return True
    try:
        data = json.loads(control_file.read_text(encoding="utf-8"))
        return bool(data.get("activated", True))
    except (OSError, json.JSONDecodeError):
        return True


def set_bot_activated(activated: bool, control_file: Path = CONTROL_FILE) -> None:
    """Persist whether the bot should be activated or deactivated."""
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


def is_bot_running(
    pid_file: Path = PID_FILE,
    status_file: Path = STATUS_FILE,
) -> bool:
    """Return True if the bot process is currently alive or actively online."""
    pid = read_pid_file(pid_file)
    if is_pid_alive(pid):
        return True
    return bool(read_bot_status(status_file=status_file, pid_file=pid_file).get("online", False))


def start_bot_process(
    base_dir: Path = BASE_DIR,
    data_dir: Path = DATA_DIR,
    pid_file: Path = PID_FILE,
    control_file: Path = CONTROL_FILE,
    status_file: Path = STATUS_FILE,
    wait_seconds: float = 3.0,
) -> int | None:
    """Mark bot activated, launch bot.py in the background, and wait briefly for readiness."""
    set_bot_activated(True, control_file=control_file)
    existing_pid = read_pid_file(pid_file)
    if is_pid_alive(existing_pid):
        return existing_pid

    ensure_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = data_dir / "bot.log"
    bot_script = base_dir / "bot.py"
    with open(log_path, "a", encoding="utf-8") as log_handle:
        proc = subprocess.Popen(
            [resolve_python_executable(base_dir), str(bot_script)],
            cwd=str(base_dir),
            stdout=log_handle,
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
    timeout_seconds: float = 5.0,
) -> None:
    """Deactivate and terminate the running bot process cleanly, then mark offline."""
    set_bot_activated(False, control_file=control_file)
    pid = read_pid_file(pid_file)
    if is_pid_alive(pid) and pid is not None:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while time.monotonic() < deadline and is_pid_alive(pid):
            time.sleep(0.1)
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
