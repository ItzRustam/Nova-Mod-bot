"""Audit and moderation event logging cog for Nova Lagacy : The Rivival."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from config import COLOR_ERROR, COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING, SERVER_NAME
from utils.helpers import build_embed, is_allowed_guild

if TYPE_CHECKING:
    from bot import NovaModBot


class LoggingCog(commands.Cog, name="Logging"):
    """Handles mod-log configuration and server audit event logging."""

    def __init__(self, bot: NovaModBot) -> None:
        self.bot = bot

    async def get_modlog_channel(self, guild: discord.Guild) -> discord.TextChannel | None:
        if not is_allowed_guild(guild):
            return None
        settings = await self.bot.db.get_settings(guild.id)
        channel_id = settings.get("modlog_channel_id")
        if not channel_id:
            return None
        channel = guild.get_channel(int(channel_id))
        if isinstance(channel, discord.TextChannel):
            return channel
        return None

    async def dispatch_log(self, guild: discord.Guild, embed: discord.Embed) -> None:
        """Send an audit or moderation embed to the configured mod-log channel."""
        channel = await self.get_modlog_channel(guild)
        if channel is None:
            return
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

    @commands.hybrid_group(name="modlog", description="Configure the moderation log channel.")
    @commands.has_permissions(administrator=True)
    async def modlog_group(self, ctx: commands.Context) -> None:
        if ctx.invoked_subcommand is None:
            await self.modlog_status(ctx)

    @modlog_group.command(name="set", description="Set the channel for moderation and audit logs.")
    @app_commands.describe(channel="Text channel where moderation logs will be sent.")
    @commands.has_permissions(administrator=True)
    async def modlog_set(self, ctx: commands.Context, channel: discord.TextChannel) -> None:
        await self.bot.db.update_setting("modlog_channel_id", channel.id, ctx.guild.id)
        embed = build_embed(
            "Mod-Log Channel Updated",
            f"All moderation and server audit logs will now be posted in {channel.mention}.",
            color=COLOR_SUCCESS,
        )
        await ctx.reply(embed=embed, ephemeral=True)

    @modlog_group.command(name="disable", description="Disable moderation logging.")
    @commands.has_permissions(administrator=True)
    async def modlog_disable(self, ctx: commands.Context) -> None:
        await self.bot.db.update_setting("modlog_channel_id", None, ctx.guild.id)
        embed = build_embed(
            "Mod-Log Disabled",
            "Moderation and audit logging has been disabled.",
            color=COLOR_WARNING,
        )
        await ctx.reply(embed=embed, ephemeral=True)

    @modlog_group.command(name="status", description="Show the current moderation log channel.")
    @commands.has_permissions(manage_guild=True)
    async def modlog_status(self, ctx: commands.Context) -> None:
        channel = await self.get_modlog_channel(ctx.guild)
        desc = f"Current mod-log channel: {channel.mention}" if channel else "Mod-log channel is **not configured**."
        await ctx.reply(embed=build_embed("Mod-Log Status", desc, color=COLOR_INFO), ephemeral=True)

    # ------------------------------------------------------------------
    # Server Audit Listeners
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if not is_allowed_guild(message.guild) or message.author.bot:
            return
        content = message.content or "*[No text content / embed or attachment]*"
        if len(content) > 1000:
            content = content[:997] + "..."
        embed = build_embed("Message Deleted", color=COLOR_WARNING)
        embed.add_field(name="Author", value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
        embed.add_field(name="Channel", value=message.channel.mention, inline=True)
        embed.add_field(name="Content", value=content, inline=False)
        if message.attachments:
            names = ", ".join(att.filename for att in message.attachments[:5])
            embed.add_field(name="Attachments", value=names, inline=False)
        await self.dispatch_log(message.guild, embed)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if not is_allowed_guild(after.guild) or after.author.bot:
            return
        if before.content == after.content:
            return
        old_text = (before.content or "*[Empty]*")[:500]
        new_text = (after.content or "*[Empty]*")[:500]
        embed = build_embed("Message Edited", color=COLOR_INFO)
        embed.add_field(name="Author", value=f"{after.author.mention} (`{after.author.id}`)", inline=True)
        embed.add_field(name="Channel", value=f"{after.channel.mention} ([Jump]({after.jump_url}))", inline=True)
        embed.add_field(name="Before", value=old_text, inline=False)
        embed.add_field(name="After", value=new_text, inline=False)
        await self.dispatch_log(after.guild, embed)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if not is_allowed_guild(member.guild):
            return
        account_age = datetime.now(timezone.utc) - member.created_at
        age_days = account_age.days
        color = COLOR_WARNING if age_days < 7 else COLOR_SUCCESS
        embed = build_embed("Member Joined", color=color)
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="Member", value=f"{member.mention} (`{member.id}`)", inline=True)
        embed.add_field(name="Account Age", value=f"{age_days} day(s)", inline=True)
        embed.add_field(name="Member Count", value=str(member.guild.member_count), inline=True)
        if age_days < 7:
            embed.add_field(name="Notice", value="Newly created account (< 7 days old).", inline=False)
        await self.dispatch_log(member.guild, embed)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        if not is_allowed_guild(member.guild):
            return
        roles = [r.mention for r in member.roles if r != member.guild.default_role]
        embed = build_embed("Member Left", color=COLOR_ERROR)
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="Member", value=f"{member} (`{member.id}`)", inline=True)
        embed.add_field(name="Roles", value=", ".join(roles[:15]) or "None", inline=False)
        embed.set_footer(text=SERVER_NAME)
        await self.dispatch_log(member.guild, embed)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        if not is_allowed_guild(after.guild):
            return
        if before.nick != after.nick:
            embed = build_embed("Nickname Changed", color=COLOR_INFO)
            embed.add_field(name="Member", value=f"{after.mention} (`{after.id}`)", inline=True)
            embed.add_field(name="Before", value=before.nick or before.name, inline=True)
            embed.add_field(name="After", value=after.nick or after.name, inline=True)
            await self.dispatch_log(after.guild, embed)

        added = [r for r in after.roles if r not in before.roles]
        removed = [r for r in before.roles if r not in after.roles]
        if added or removed:
            embed = build_embed("Member Roles Updated", color=COLOR_INFO)
            embed.add_field(name="Member", value=f"{after.mention} (`{after.id}`)", inline=False)
            if added:
                embed.add_field(name="Added", value=", ".join(r.mention for r in added), inline=True)
            if removed:
                embed.add_field(name="Removed", value=", ".join(r.mention for r in removed), inline=True)
            await self.dispatch_log(after.guild, embed)


async def setup(bot: NovaModBot) -> None:
    await bot.add_cog(LoggingCog(bot))
