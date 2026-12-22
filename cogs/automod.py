"""Real-time AutoMod engine and configuration cog for Nova Lagacy : The Rivival."""

from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from config import COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING
from utils.helpers import build_embed, is_allowed_guild

if TYPE_CHECKING:
    from bot import NovaModBot

INVITE_REGEX = re.compile(
    r"(?:https?://)?(?:www\.)?(?:discord\.(?:gg|io|me|li)|discordapp\.com/invite|discord\.com/invite)/[A-Za-z0-9-]+",
    re.I,
)
URL_REGEX = re.compile(r"https?://[^\s<>]+", re.I)


def evaluate_message_violations(
    content: str,
    mention_count: int,
    settings: dict,
    banned_words: list[str],
) -> list[str]:
    """Evaluate a message against enabled AutoMod rules and return violation labels."""
    violations: list[str] = []
    text = content or ""
    lowered = text.lower()

    if settings.get("automod_invites") and INVITE_REGEX.search(text):
        violations.append("Unauthorized Discord invite link")

    if settings.get("automod_links") and URL_REGEX.search(text):
        violations.append("External link blocked")

    mention_limit = int(settings.get("mention_limit", 5))
    if settings.get("automod_mentions") and mention_count >= mention_limit:
        violations.append(f"Mass mentions ({mention_count} >= {mention_limit})")

    if settings.get("automod_caps") and len(text) >= 12:
        alpha = [c for c in text if c.isalpha()]
        if len(alpha) >= 8:
            upper_ratio = sum(1 for c in alpha if c.isupper()) / len(alpha)
            if upper_ratio >= 0.75:
                violations.append("Excessive capital letters")

    for word in banned_words:
        pattern = rf"\b{re.escape(word)}\b" if word.isalnum() else re.escape(word)
        if re.search(pattern, lowered):
            violations.append("Prohibited word/phrase")
            break

    return violations


class AutoModCog(commands.Cog, name="AutoMod"):
    """Protects Nova Lagacy : The Rivival from spam, invites, mass mentions, and banned words."""

    def __init__(self, bot: NovaModBot) -> None:
        self.bot = bot
        self._msg_buckets: dict[int, deque[float]] = defaultdict(deque)

    def _is_staff_or_exempt(self, member: discord.Member, channel_id: int, exemptions: dict[str, set[int]]) -> bool:
        if member.guild_permissions.manage_messages or member.guild_permissions.administrator:
            return True
        if channel_id in exemptions["channel"]:
            return True
        if any(role.id in exemptions["role"] for role in member.roles):
            return True
        return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if not is_allowed_guild(message.guild) or message.author.bot:
            return
        if not isinstance(message.author, discord.Member):
            return

        guild = message.guild
        settings = await self.bot.db.get_settings(guild.id)
        exemptions = await self.bot.db.get_exemptions(guild.id)

        if self._is_staff_or_exempt(message.author, message.channel.id, exemptions):
            return

        # 1. Anti-spam rate limiter
        violations: list[str] = []
        if settings.get("automod_spam"):
            now = time.monotonic()
            window = max(1, int(settings.get("spam_window", 6)))
            limit = max(2, int(settings.get("spam_limit", 5)))
            bucket = self._msg_buckets[message.author.id]
            bucket.append(now)
            while bucket and now - bucket[0] > window:
                bucket.popleft()
            if len(bucket) > limit:
                violations.append(f"Message spam ({len(bucket)} msgs in {window}s)")

        # 2. Content checks
        banned_words = await self.bot.db.get_banned_words(guild.id)
        mention_count = len(message.mentions) + len(message.role_mentions)
        violations.extend(
            evaluate_message_violations(message.content, mention_count, settings, banned_words)
        )

        if not violations:
            return

        try:
            await message.delete()
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            pass

        reason = f"AutoMod: {', '.join(violations)}"
        await self.bot.db.create_case(
            action="AUTOMOD",
            user_id=message.author.id,
            moderator_id=self.bot.user.id,
            reason=reason,
            guild_id=guild.id,
        )

        try:
            await message.channel.send(
                f"{message.author.mention}, your message was removed ({', '.join(violations)}).",
                delete_after=6,
            )
        except discord.HTTPException:
            pass

        logging_cog = self.bot.get_cog("Logging")
        if logging_cog is not None:
            embed = build_embed("AutoMod Triggered", color=COLOR_WARNING)
            embed.add_field(name="Member", value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
            embed.add_field(name="Channel", value=message.channel.mention, inline=True)
            embed.add_field(name="Reason", value=", ".join(violations), inline=False)
            if message.content:
                embed.add_field(name="Message", value=message.content[:500], inline=False)
            await logging_cog.dispatch_log(guild, embed)

    # ------------------------------------------------------------------
    # AutoMod Admin Commands
    # ------------------------------------------------------------------
    @commands.hybrid_group(name="automod", description="Configure AutoMod protections.")
    @commands.has_permissions(administrator=True)
    async def automod_group(self, ctx: commands.Context) -> None:
        if ctx.invoked_subcommand is None:
            await self.automod_status(ctx)

    @automod_group.command(name="status", description="Show current AutoMod rules and settings.")
    @commands.has_permissions(manage_guild=True)
    async def automod_status(self, ctx: commands.Context) -> None:
        s = await self.bot.db.get_settings(ctx.guild.id)
        words = await self.bot.db.get_banned_words(ctx.guild.id)
        exemptions = await self.bot.db.get_exemptions(ctx.guild.id)
        flag = lambda v: "Enabled" if v else "Disabled"
        desc = (
            f"• **Anti-Spam:** {flag(s['automod_spam'])} ({s['spam_limit']} msgs / {s['spam_window']}s)\n"
            f"• **Anti-Invites:** {flag(s['automod_invites'])}\n"
            f"• **Anti-Links:** {flag(s['automod_links'])}\n"
            f"• **Anti-Mentions:** {flag(s['automod_mentions'])} (limit: {s['mention_limit']})\n"
            f"• **Anti-Caps:** {flag(s['automod_caps'])}\n"
            f"• **Banned Words:** {len(words)}\n"
            f"• **Exempt Roles:** {len(exemptions['role'])} | **Exempt Channels:** {len(exemptions['channel'])}"
        )
        await ctx.reply(embed=build_embed("AutoMod Configuration", desc, color=COLOR_INFO), ephemeral=True)

    @automod_group.command(name="toggle", description="Enable or disable a specific AutoMod module.")
    @app_commands.describe(
        module="Module name: spam, invites, links, mentions, or caps",
        enabled="True to enable, False to disable",
    )
    @app_commands.choices(
        module=[
            app_commands.Choice(name="spam", value="automod_spam"),
            app_commands.Choice(name="invites", value="automod_invites"),
            app_commands.Choice(name="links", value="automod_links"),
            app_commands.Choice(name="mentions", value="automod_mentions"),
            app_commands.Choice(name="caps", value="automod_caps"),
        ]
    )
    @commands.has_permissions(administrator=True)
    async def automod_toggle(self, ctx: commands.Context, module: str, enabled: bool) -> None:
        key = module if module.startswith("automod_") else f"automod_{module}"
        await self.bot.db.update_setting(key, 1 if enabled else 0, ctx.guild.id)
        state = "enabled" if enabled else "disabled"
        await ctx.reply(embed=build_embed("AutoMod Updated", f"`{key}` is now **{state}**.", color=COLOR_SUCCESS), ephemeral=True)

    @automod_group.command(name="addword", description="Add a word or phrase to the banned words filter.")
    @app_commands.describe(word="Word or phrase to block")
    @commands.has_permissions(administrator=True)
    async def automod_addword(self, ctx: commands.Context, *, word: str) -> None:
        added = await self.bot.db.add_banned_word(word, ctx.guild.id)
        msg = f"Added `{word.lower()}` to banned words." if added else f"`{word.lower()}` is already in the list."
        await ctx.reply(embed=build_embed("Banned Words", msg, color=COLOR_SUCCESS), ephemeral=True)

    @automod_group.command(name="removeword", description="Remove a word from the banned words filter.")
    @app_commands.describe(word="Word or phrase to remove")
    @commands.has_permissions(administrator=True)
    async def automod_removeword(self, ctx: commands.Context, *, word: str) -> None:
        removed = await self.bot.db.remove_banned_word(word, ctx.guild.id)
        msg = f"Removed `{word.lower()}` from banned words." if removed else f"`{word.lower()}` was not found."
        await ctx.reply(embed=build_embed("Banned Words", msg, color=COLOR_INFO), ephemeral=True)

    @automod_group.command(name="words", description="List all banned words configured for this server.")
    @commands.has_permissions(moderate_members=True)
    async def automod_words(self, ctx: commands.Context) -> None:
        words = await self.bot.db.get_banned_words(ctx.guild.id)
        desc = ", ".join(f"`{w}`" for w in words) if words else "No banned words configured."
        await ctx.reply(embed=build_embed(f"Banned Words ({len(words)})", desc, color=COLOR_INFO), ephemeral=True)

    @automod_group.command(name="exemptrole", description="Exempt or unexempt a role from AutoMod.")
    @commands.has_permissions(administrator=True)
    async def automod_exempt_role(self, ctx: commands.Context, role: discord.Role, exempt: bool = True) -> None:
        await self.bot.db.set_exemption("role", role.id, exempt, ctx.guild.id)
        state = "exempted from" if exempt else "no longer exempted from"
        await ctx.reply(embed=build_embed("AutoMod Exemption", f"{role.mention} is now {state} AutoMod.", color=COLOR_SUCCESS), ephemeral=True)

    @automod_group.command(name="exemptchannel", description="Exempt or unexempt a channel from AutoMod.")
    @commands.has_permissions(administrator=True)
    async def automod_exempt_channel(self, ctx: commands.Context, channel: discord.TextChannel, exempt: bool = True) -> None:
        await self.bot.db.set_exemption("channel", channel.id, exempt, ctx.guild.id)
        state = "exempted from" if exempt else "no longer exempted from"
        await ctx.reply(embed=build_embed("AutoMod Exemption", f"{channel.mention} is now {state} AutoMod.", color=COLOR_SUCCESS), ephemeral=True)


async def setup(bot: NovaModBot) -> None:
    await bot.add_cog(AutoModCog(bot))
