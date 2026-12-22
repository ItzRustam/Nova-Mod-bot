"""Admin, configuration, and info cog for Nova Lagacy : The Rivival."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from config import (
    ALLOWED_GUILD_ID,
    BOT_ACTIVITY_TEXT,
    COLOR_INFO,
    COLOR_SUCCESS,
    SERVER_NAME,
)
from utils.helpers import build_embed

if TYPE_CHECKING:
    from bot import NovaModBot


class AdminCog(commands.Cog, name="Admin"):
    """Server configuration, announcements, status diagnostics, and help."""

    def __init__(self, bot: NovaModBot) -> None:
        self.bot = bot

    @commands.hybrid_command(name="config", description="View moderation & escalation configuration for this server.")
    @commands.has_permissions(manage_guild=True)
    async def view_config(self, ctx: commands.Context) -> None:
        s = await self.bot.db.get_settings(ctx.guild.id)
        modlog = f"<#{s['modlog_channel_id']}>" if s["modlog_channel_id"] else "Not set"
        desc = (
            f"**Server:** {SERVER_NAME} (`{ALLOWED_GUILD_ID}`)\n"
            f"**Mod-Log Channel:** {modlog}\n"
            f"**Auto-Escalation Thresholds:**\n"
            f"• 1h Timeout at **{s['auto_warn_timeout']}** active warns\n"
            f"• Kick at **{s['auto_warn_kick']}** active warns\n"
            f"• Ban at **{s['auto_warn_ban']}** active warns"
        )
        await ctx.reply(embed=build_embed("Server Moderation Config", desc, color=COLOR_INFO), ephemeral=True)

    @commands.hybrid_command(name="setwarns", description="Configure auto-escalation warning thresholds (0 disables).")
    @app_commands.describe(
        timeout_at="Active warnings to trigger 1h timeout (0 to disable)",
        kick_at="Active warnings to trigger kick (0 to disable)",
        ban_at="Active warnings to trigger ban (0 to disable)",
    )
    @commands.has_permissions(administrator=True)
    async def set_warns(
        self,
        ctx: commands.Context,
        timeout_at: app_commands.Range[int, 0, 25] = 3,
        kick_at: app_commands.Range[int, 0, 25] = 5,
        ban_at: app_commands.Range[int, 0, 25] = 7,
    ) -> None:
        await self.bot.db.update_setting("auto_warn_timeout", int(timeout_at), ctx.guild.id)
        await self.bot.db.update_setting("auto_warn_kick", int(kick_at), ctx.guild.id)
        await self.bot.db.update_setting("auto_warn_ban", int(ban_at), ctx.guild.id)
        embed = build_embed(
            "Warning Thresholds Updated",
            f"Timeout: **{timeout_at}** | Kick: **{kick_at}** | Ban: **{ban_at}**",
            color=COLOR_SUCCESS,
        )
        await ctx.reply(embed=embed, ephemeral=True)

    @commands.hybrid_command(name="announce", description="Post an official moderation announcement embed.")
    @app_commands.describe(
        channel="Target channel",
        title="Announcement title",
        message="Announcement body",
    )
    @commands.has_permissions(manage_guild=True)
    async def announce(
        self,
        ctx: commands.Context,
        channel: discord.TextChannel,
        title: str,
        *,
        message: str,
    ) -> None:
        embed = build_embed(title, message, color=COLOR_INFO, footer=f"{SERVER_NAME} • Staff Announcement")
        await channel.send(embed=embed)
        await ctx.reply(embed=build_embed("Announcement Sent", f"Posted in {channel.mention}.", color=COLOR_SUCCESS), ephemeral=True)

    @commands.hybrid_command(name="ping", description="Check bot latency and server lock status.")
    async def ping(self, ctx: commands.Context) -> None:
        latency_ms = round(self.bot.latency * 1000)
        desc = (
            f"**Latency:** `{latency_ms}ms`\n"
            f"**Status:** Do Not Disturb (`DND`)\n"
            f"**Activity:** Playing {BOT_ACTIVITY_TEXT}\n"
            f"**Locked Guild:** `{ALLOWED_GUILD_ID}`"
        )
        await ctx.reply(embed=build_embed("Bot Status", desc, color=COLOR_INFO))

    @commands.hybrid_command(name="modhelp", description="Display all available moderation commands.")
    async def mod_help(self, ctx: commands.Context) -> None:
        embed = build_embed(
            f"{SERVER_NAME} — Moderation Commands",
            "All commands work as `/slash` commands or with the prefix.",
            color=COLOR_INFO,
        )
        embed.add_field(
            name="Member Moderation",
            value="`/ban`, `/hackban`, `/softban`, `/unban`, `/kick`, `/timeout`, `/untimeout`, `/nick`",
            inline=False,
        )
        embed.add_field(
            name="Warnings & Cases",
            value="`/warn`, `/warnings`, `/delwarn`, `/clearwarns`, `/case`, `/reason`, `/history`, `/note`, `/notes`",
            inline=False,
        )
        embed.add_field(
            name="Channel Control",
            value="`/purge`, `/slowmode`, `/lock`, `/unlock`, `/lockdown`, `/unlockdown`",
            inline=False,
        )
        embed.add_field(
            name="AutoMod & Logging",
            value="`/automod status|toggle|addword|removeword|words|exemptrole|exemptchannel`\n`/modlog set|disable|status`, `/config`, `/setwarns`, `/announce`",
            inline=False,
        )
        await ctx.reply(embed=embed, ephemeral=True)


async def setup(bot: NovaModBot) -> None:
    await bot.add_cog(AdminCog(bot))
