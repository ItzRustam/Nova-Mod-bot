"""Utility helpers for duration parsing, permission checks, and Discord embeds."""

from __future__ import annotations

import re
from datetime import datetime, timezone

import discord

from config import (
    ALLOWED_GUILD_ID,
    COLOR_ERROR,
    COLOR_INFO,
    COLOR_MOD,
    COLOR_SUCCESS,
    SERVER_NAME,
)
from utils.runtime import (  # noqa: F401
    is_bot_activated,
    is_bot_running,
    is_pid_alive,
    read_bot_status,
    read_pid_file,
    resolve_python_executable,
    set_bot_activated,
    start_bot_process,
    stop_bot_process,
    verify_control_password,
    write_status_state,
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
