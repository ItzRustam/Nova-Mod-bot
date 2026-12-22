"""Complete moderation commands cog for Nova Lagacy : The Rivival."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from config import COLOR_ERROR, COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING
from utils.helpers import (
    MAX_TIMEOUT_SECONDS,
    build_embed,
    build_mod_embed,
    check_target_hierarchy,
    format_duration,
    parse_duration,
    try_dm_user,
)

if TYPE_CHECKING:
    from bot import NovaModBot


class ModerationCog(commands.Cog, name="Moderation"):
    """Full moderation suite: bans, kicks, timeouts, warnings, cases, notes, and channel locks."""

    def __init__(self, bot: NovaModBot) -> None:
        self.bot = bot

    async def _log_case(self, guild: discord.Guild, embed: discord.Embed) -> None:
        logging_cog = self.bot.get_cog("Logging")
        if logging_cog is not None:
            await logging_cog.dispatch_log(guild, embed)

    async def _record_and_log(
        self,
        guild: discord.Guild,
        action: str,
        target: discord.abc.User | discord.Object,
        moderator: discord.abc.User,
        reason: str,
        duration_seconds: int | None = None,
        extra: str | None = None,
    ) -> tuple[dict, discord.Embed]:
        case = await self.bot.db.create_case(
            action=action,
            user_id=target.id,
            moderator_id=moderator.id,
            reason=reason,
            duration_seconds=duration_seconds,
            guild_id=guild.id,
        )
        embed = build_mod_embed(
            action=action,
            target=target,
            moderator=moderator,
            reason=reason,
            case_id=case["id"],
            duration_seconds=duration_seconds,
            extra=extra,
        )
        await self._log_case(guild, embed)
        return case, embed

    # ------------------------------------------------------------------
    # Ban / Hackban / Softban / Unban / Kick
    # ------------------------------------------------------------------
    @commands.hybrid_command(name="ban", description="Ban a member from the server.")
    @app_commands.describe(
        member="Member to ban",
        reason="Reason for the ban",
        delete_days="Days of message history to delete (0-7)",
    )
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def ban(
        self,
        ctx: commands.Context,
        member: discord.Member,
        delete_days: app_commands.Range[int, 0, 7] = 0,
        *,
        reason: str = "No reason provided.",
    ) -> None:
        err = check_target_hierarchy(ctx.guild, ctx.author, member, ctx.guild.me)
        if err:
            await ctx.reply(embed=build_embed("Action Blocked", err, color=COLOR_ERROR), ephemeral=True)
            return

        await try_dm_user(member, "Ban", reason)
        await ctx.guild.ban(
            member,
            reason=f"{ctx.author} ({ctx.author.id}): {reason}",
            delete_message_seconds=int(delete_days) * 86400,
        )
        _, embed = await self._record_and_log(ctx.guild, "BAN", member, ctx.author, reason)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="hackban", description="Ban a user by ID even if they are not in the server.")
    @app_commands.describe(user_id="Discord User ID to ban", reason="Reason for the ban")
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def hackban(
        self,
        ctx: commands.Context,
        user_id: str,
        *,
        reason: str = "No reason provided.",
    ) -> None:
        try:
            uid = int(user_id.strip("<@!>"))
        except ValueError:
            await ctx.reply(embed=build_embed("Invalid ID", "Provide a valid numeric Discord user ID.", color=COLOR_ERROR), ephemeral=True)
            return

        member = ctx.guild.get_member(uid)
        if member is not None:
            err = check_target_hierarchy(ctx.guild, ctx.author, member, ctx.guild.me)
            if err:
                await ctx.reply(embed=build_embed("Action Blocked", err, color=COLOR_ERROR), ephemeral=True)
                return

        target: discord.abc.User | discord.Object = member or discord.Object(id=uid)
        try:
            target = await self.bot.fetch_user(uid)
        except discord.NotFound:
            pass

        await ctx.guild.ban(target, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        _, embed = await self._record_and_log(ctx.guild, "HACKBAN", target, ctx.author, reason)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="softban", description="Ban and immediately unban a member to purge their messages.")
    @app_commands.describe(
        member="Member to softban",
        delete_days="Days of message history to delete (1-7)",
        reason="Reason for the softban",
    )
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def softban(
        self,
        ctx: commands.Context,
        member: discord.Member,
        delete_days: app_commands.Range[int, 1, 7] = 1,
        *,
        reason: str = "No reason provided.",
    ) -> None:
        err = check_target_hierarchy(ctx.guild, ctx.author, member, ctx.guild.me)
        if err:
            await ctx.reply(embed=build_embed("Action Blocked", err, color=COLOR_ERROR), ephemeral=True)
            return

        await try_dm_user(member, "Softban", reason)
        audit_reason = f"Softban by {ctx.author} ({ctx.author.id}): {reason}"
        await ctx.guild.ban(member, reason=audit_reason, delete_message_seconds=int(delete_days) * 86400)
        await ctx.guild.unban(discord.Object(id=member.id), reason=audit_reason)
        _, embed = await self._record_and_log(ctx.guild, "SOFTBAN", member, ctx.author, reason)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="unban", description="Unban a user by their Discord ID.")
    @app_commands.describe(user_id="Discord User ID to unban", reason="Reason for unbanning")
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def unban(
        self,
        ctx: commands.Context,
        user_id: str,
        *,
        reason: str = "No reason provided.",
    ) -> None:
        try:
            uid = int(user_id.strip("<@!>"))
        except ValueError:
            await ctx.reply(embed=build_embed("Invalid ID", "Provide a valid numeric Discord user ID.", color=COLOR_ERROR), ephemeral=True)
            return

        try:
            ban_entry = await ctx.guild.fetch_ban(discord.Object(id=uid))
        except discord.NotFound:
            await ctx.reply(embed=build_embed("Not Banned", f"User `{uid}` is not currently banned.", color=COLOR_WARNING), ephemeral=True)
            return

        await ctx.guild.unban(ban_entry.user, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        _, embed = await self._record_and_log(ctx.guild, "UNBAN", ban_entry.user, ctx.author, reason)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="kick", description="Kick a member from the server.")
    @app_commands.describe(member="Member to kick", reason="Reason for kicking")
    @commands.has_permissions(kick_members=True)
    @commands.bot_has_permissions(kick_members=True)
    async def kick(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "No reason provided.",
    ) -> None:
        err = check_target_hierarchy(ctx.guild, ctx.author, member, ctx.guild.me)
        if err:
            await ctx.reply(embed=build_embed("Action Blocked", err, color=COLOR_ERROR), ephemeral=True)
            return

        await try_dm_user(member, "Kick", reason)
        await member.kick(reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        _, embed = await self._record_and_log(ctx.guild, "KICK", member, ctx.author, reason)
        await ctx.reply(embed=embed)

    # ------------------------------------------------------------------
    # Timeout / Untimeout
    # ------------------------------------------------------------------
    @commands.hybrid_command(name="timeout", aliases=["mute"], description="Timeout a member (e.g. 10m, 2h, 1d).")
    @app_commands.describe(
        member="Member to timeout",
        duration="Duration such as 10m, 1h30m, 2d (max 28d)",
        reason="Reason for timeout",
    )
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def timeout_member(
        self,
        ctx: commands.Context,
        member: discord.Member,
        duration: str,
        *,
        reason: str = "No reason provided.",
    ) -> None:
        err = check_target_hierarchy(ctx.guild, ctx.author, member, ctx.guild.me)
        if err:
            await ctx.reply(embed=build_embed("Action Blocked", err, color=COLOR_ERROR), ephemeral=True)
            return

        seconds = parse_duration(duration)
        if seconds is None or seconds > MAX_TIMEOUT_SECONDS:
            await ctx.reply(
                embed=build_embed(
                    "Invalid Duration",
                    "Use a valid duration like `30s`, `10m`, `2h`, `7d` (max `28d`).",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        until = discord.utils.utcnow() + timedelta(seconds=seconds)
        await member.timeout(until, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        await try_dm_user(member, "Timeout", reason, duration_seconds=seconds)
        _, embed = await self._record_and_log(
            ctx.guild, "TIMEOUT", member, ctx.author, reason, duration_seconds=seconds
        )
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="untimeout", aliases=["unmute"], description="Remove a member's active timeout.")
    @app_commands.describe(member="Member to untimeout", reason="Reason for removing timeout")
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def untimeout_member(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "Timeout removed.",
    ) -> None:
        if not member.is_timed_out():
            await ctx.reply(embed=build_embed("Not Timed Out", f"{member.mention} is not timed out.", color=COLOR_WARNING), ephemeral=True)
            return

        await member.timeout(None, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        _, embed = await self._record_and_log(ctx.guild, "UNTIMEOUT", member, ctx.author, reason)
        await ctx.reply(embed=embed)

    # ------------------------------------------------------------------
    # Warnings & Auto-Escalation
    # ------------------------------------------------------------------
    @commands.hybrid_command(name="warn", description="Issue a formal warning to a member.")
    @app_commands.describe(member="Member to warn", reason="Reason for the warning")
    @commands.has_permissions(moderate_members=True)
    async def warn(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str,
    ) -> None:
        err = check_target_hierarchy(ctx.guild, ctx.author, member, ctx.guild.me)
        if err:
            await ctx.reply(embed=build_embed("Action Blocked", err, color=COLOR_ERROR), ephemeral=True)
            return

        case, warn_count = await self.bot.db.add_warning(
            user_id=member.id,
            moderator_id=ctx.author.id,
            reason=reason,
            guild_id=ctx.guild.id,
        )
        await try_dm_user(member, f"Warning (#{warn_count})", reason)

        escalation_note: str | None = None
        settings = await self.bot.db.get_settings(ctx.guild.id)
        auto_ban = int(settings["auto_warn_ban"])
        auto_kick = int(settings["auto_warn_kick"])
        auto_timeout = int(settings["auto_warn_timeout"])

        if auto_ban > 0 and warn_count >= auto_ban and ctx.guild.me.guild_permissions.ban_members:
            await ctx.guild.ban(member, reason=f"Auto-escalation: {warn_count} active warnings")
            await self.bot.db.create_case("BAN", member.id, self.bot.user.id, f"Auto-escalation ({warn_count} warnings)", None, ctx.guild.id)
            escalation_note = f"Auto-escalation triggered: **Banned** at {warn_count} warnings."
        elif auto_kick > 0 and warn_count >= auto_kick and ctx.guild.me.guild_permissions.kick_members:
            await member.kick(reason=f"Auto-escalation: {warn_count} active warnings")
            await self.bot.db.create_case("KICK", member.id, self.bot.user.id, f"Auto-escalation ({warn_count} warnings)", None, ctx.guild.id)
            escalation_note = f"Auto-escalation triggered: **Kicked** at {warn_count} warnings."
        elif auto_timeout > 0 and warn_count >= auto_timeout and ctx.guild.me.guild_permissions.moderate_members:
            until = discord.utils.utcnow() + timedelta(hours=1)
            await member.timeout(until, reason=f"Auto-escalation: {warn_count} active warnings")
            await self.bot.db.create_case("TIMEOUT", member.id, self.bot.user.id, f"Auto-escalation ({warn_count} warnings)", 3600, ctx.guild.id)
            escalation_note = f"Auto-escalation triggered: **1h Timeout** at {warn_count} warnings."

        extra = f"Active warnings: **{warn_count}**"
        if escalation_note:
            extra += f"\n{escalation_note}"

        embed = build_mod_embed(
            action="WARN",
            target=member,
            moderator=ctx.author,
            reason=reason,
            case_id=case["id"],
            extra=extra,
        )
        await self._log_case(ctx.guild, embed)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="warnings", description="View active warnings for a member.")
    @app_commands.describe(member="Member whose warnings to view")
    @commands.has_permissions(moderate_members=True)
    async def warnings(self, ctx: commands.Context, member: discord.Member) -> None:
        rows = await self.bot.db.get_warnings(member.id, active_only=True, guild_id=ctx.guild.id)
        if not rows:
            await ctx.reply(embed=build_embed("No Active Warnings", f"{member.mention} has 0 active warnings.", color=COLOR_SUCCESS))
            return

        lines = [
            f"**Case #{r['case_id']}** • <@{r['moderator_id']}> • {r['reason']}"
            for r in rows[:15]
        ]
        embed = build_embed(
            f"Active Warnings for {member} ({len(rows)})",
            "\n".join(lines),
            color=COLOR_WARNING,
        )
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="delwarn", description="Remove a specific warning by its Case ID.")
    @app_commands.describe(case_id="Case ID of the warning to remove")
    @commands.has_permissions(moderate_members=True)
    async def delwarn(self, ctx: commands.Context, case_id: int) -> None:
        removed = await self.bot.db.deactivate_warning_by_case(case_id, guild_id=ctx.guild.id)
        if not removed:
            await ctx.reply(embed=build_embed("Not Found", f"No active warning found for Case #{case_id}.", color=COLOR_WARNING), ephemeral=True)
            return
        await ctx.reply(embed=build_embed("Warning Removed", f"Deactivated warning for Case `#{case_id}`.", color=COLOR_SUCCESS))

    @commands.hybrid_command(name="clearwarns", description="Clear all active warnings for a member.")
    @app_commands.describe(member="Member whose warnings to clear", reason="Reason for clearing")
    @commands.has_permissions(administrator=True)
    async def clearwarns(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "Warnings cleared by staff.",
    ) -> None:
        cleared = await self.bot.db.clear_warnings(member.id, guild_id=ctx.guild.id)
        _, embed = await self._record_and_log(
            ctx.guild,
            "CLEARWARNS",
            member,
            ctx.author,
            reason,
            extra=f"Cleared **{cleared}** active warning(s).",
        )
        await ctx.reply(embed=embed)

    # ------------------------------------------------------------------
    # Cases, History & Staff Notes
    # ------------------------------------------------------------------
    @commands.hybrid_command(name="case", description="Inspect a moderation case by ID.")
    @app_commands.describe(case_id="Numeric case ID")
    @commands.has_permissions(moderate_members=True)
    async def case_lookup(self, ctx: commands.Context, case_id: int) -> None:
        case = await self.bot.db.get_case(case_id, guild_id=ctx.guild.id)
        if not case:
            await ctx.reply(embed=build_embed("Case Not Found", f"Case `#{case_id}` does not exist.", color=COLOR_WARNING), ephemeral=True)
            return

        embed = build_embed(f"Case #{case['id']} | {case['action']}", color=COLOR_INFO)
        embed.add_field(name="User", value=f"<@{case['user_id']}> (`{case['user_id']}`)", inline=True)
        embed.add_field(name="Moderator", value=f"<@{case['moderator_id']}> (`{case['moderator_id']}`)", inline=True)
        if case["duration_seconds"]:
            embed.add_field(name="Duration", value=format_duration(case["duration_seconds"]), inline=True)
        embed.add_field(name="Reason", value=case["reason"], inline=False)
        embed.add_field(name="Created At (UTC)", value=case["created_at"], inline=False)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="reason", description="Update the reason on an existing moderation case.")
    @app_commands.describe(case_id="Case ID to update", new_reason="Updated reason text")
    @commands.has_permissions(moderate_members=True)
    async def update_reason(self, ctx: commands.Context, case_id: int, *, new_reason: str) -> None:
        case = await self.bot.db.update_case_reason(case_id, new_reason, guild_id=ctx.guild.id)
        if not case:
            await ctx.reply(embed=build_embed("Case Not Found", f"Case `#{case_id}` does not exist.", color=COLOR_WARNING), ephemeral=True)
            return
        await ctx.reply(embed=build_embed("Case Updated", f"Case `#{case_id}` reason updated to:\n{new_reason}", color=COLOR_SUCCESS))

    @commands.hybrid_command(name="history", description="View moderation case history for a user.")
    @app_commands.describe(member="Member or user ID to inspect")
    @commands.has_permissions(moderate_members=True)
    async def history(self, ctx: commands.Context, member: discord.User) -> None:
        cases = await self.bot.db.get_user_cases(member.id, limit=15, guild_id=ctx.guild.id)
        if not cases:
            await ctx.reply(embed=build_embed("Clean Record", f"{member.mention} has no moderation cases.", color=COLOR_SUCCESS))
            return

        lines = []
        for c in cases:
            dur = f" ({format_duration(c['duration_seconds'])})" if c["duration_seconds"] else ""
            lines.append(f"**#{c['id']}** `{c['action']}{dur}` • {c['reason']}")
        embed = build_embed(f"Moderation History — {member}", "\n".join(lines), color=COLOR_INFO)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="note", description="Add a private staff note on a member.")
    @app_commands.describe(member="Member to attach note to", note="Note text")
    @commands.has_permissions(moderate_members=True)
    async def add_note(self, ctx: commands.Context, member: discord.Member, *, note: str) -> None:
        row = await self.bot.db.add_note(member.id, ctx.author.id, note, guild_id=ctx.guild.id)
        await ctx.reply(
            embed=build_embed("Staff Note Added", f"Note `#{row['id']}` saved for {member.mention}.", color=COLOR_SUCCESS),
            ephemeral=True,
        )

    @commands.hybrid_command(name="notes", description="View private staff notes for a member.")
    @app_commands.describe(member="Member whose notes to view")
    @commands.has_permissions(moderate_members=True)
    async def view_notes(self, ctx: commands.Context, member: discord.Member) -> None:
        rows = await self.bot.db.get_notes(member.id, guild_id=ctx.guild.id)
        if not rows:
            await ctx.reply(embed=build_embed("No Notes", f"No staff notes recorded for {member.mention}.", color=COLOR_INFO), ephemeral=True)
            return
        lines = [f"**#{r['id']}** (<@{r['moderator_id']}>): {r['note']}" for r in rows]
        await ctx.reply(embed=build_embed(f"Staff Notes — {member}", "\n".join(lines), color=COLOR_INFO), ephemeral=True)

    # ------------------------------------------------------------------
    # Channel & Message Moderation
    # ------------------------------------------------------------------
    @commands.hybrid_command(name="purge", aliases=["clear"], description="Bulk delete recent messages in this channel.")
    @app_commands.describe(amount="Number of messages to delete (1-100)", member="Optional member filter")
    @commands.has_permissions(manage_messages=True)
    @commands.bot_has_permissions(manage_messages=True)
    async def purge(
        self,
        ctx: commands.Context,
        amount: app_commands.Range[int, 1, 100],
        member: discord.Member | None = None,
    ) -> None:
        if ctx.interaction:
            await ctx.defer(ephemeral=True)
        else:
            try:
                await ctx.message.delete()
            except discord.HTTPException:
                pass

        def predicate(msg: discord.Message) -> bool:
            if msg.pinned:
                return False
            if member is not None:
                return msg.author.id == member.id
            return True

        deleted = await ctx.channel.purge(limit=int(amount), check=predicate)
        target_info = f" from {member.mention}" if member else ""
        embed = build_embed(
            "Messages Purged",
            f"Deleted **{len(deleted)}** message(s){target_info} in {ctx.channel.mention}.",
            color=COLOR_SUCCESS,
        )
        await self._log_case(ctx.guild, embed)
        if ctx.interaction:
            await ctx.reply(embed=embed, ephemeral=True)
        else:
            await ctx.send(embed=embed, delete_after=5)

    @commands.hybrid_command(name="slowmode", description="Set slowmode delay (in seconds) for a channel.")
    @app_commands.describe(seconds="Delay in seconds (0 to disable, max 21600)", channel="Target text channel")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def slowmode(
        self,
        ctx: commands.Context,
        seconds: app_commands.Range[int, 0, 21600],
        channel: discord.TextChannel | None = None,
    ) -> None:
        target = channel or ctx.channel
        await target.edit(slowmode_delay=int(seconds), reason=f"Slowmode set by {ctx.author}")
        msg = (
            f"Slowmode disabled in {target.mention}."
            if seconds == 0
            else f"Slowmode set to **{seconds}s** in {target.mention}."
        )
        await ctx.reply(embed=build_embed("Slowmode Updated", msg, color=COLOR_SUCCESS))

    @commands.hybrid_command(name="lock", description="Lock a channel so @everyone cannot send messages.")
    @app_commands.describe(channel="Channel to lock (defaults to current)", reason="Reason for locking")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def lock_channel(
        self,
        ctx: commands.Context,
        channel: discord.TextChannel | None = None,
        *,
        reason: str = "Channel locked by staff.",
    ) -> None:
        target = channel or ctx.channel
        overwrite = target.overwrites_for(ctx.guild.default_role)
        overwrite.send_messages = False
        overwrite.send_messages_in_threads = False
        await target.set_permissions(ctx.guild.default_role, overwrite=overwrite, reason=f"{ctx.author}: {reason}")
        embed = build_embed("Channel Locked", f"{target.mention} has been locked.\n**Reason:** {reason}", color=COLOR_ERROR)
        await self._log_case(ctx.guild, embed)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="unlock", description="Unlock a previously locked channel.")
    @app_commands.describe(channel="Channel to unlock (defaults to current)", reason="Reason for unlocking")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def unlock_channel(
        self,
        ctx: commands.Context,
        channel: discord.TextChannel | None = None,
        *,
        reason: str = "Channel unlocked by staff.",
    ) -> None:
        target = channel or ctx.channel
        overwrite = target.overwrites_for(ctx.guild.default_role)
        overwrite.send_messages = None
        overwrite.send_messages_in_threads = None
        await target.set_permissions(ctx.guild.default_role, overwrite=overwrite, reason=f"{ctx.author}: {reason}")
        embed = build_embed("Channel Unlocked", f"{target.mention} has been unlocked.\n**Reason:** {reason}", color=COLOR_SUCCESS)
        await self._log_case(ctx.guild, embed)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="lockdown", description="Emergency lockdown: lock all public text channels.")
    @app_commands.describe(reason="Reason for server lockdown")
    @commands.has_permissions(administrator=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def lockdown(self, ctx: commands.Context, *, reason: str = "Emergency lockdown.") -> None:
        if ctx.interaction:
            await ctx.defer()
        locked_count = 0
        for ch in ctx.guild.text_channels:
            perms = ch.overwrites_for(ctx.guild.default_role)
            if perms.view_channel is False:
                continue
            if perms.send_messages is not False:
                perms.send_messages = False
                try:
                    await ch.set_permissions(ctx.guild.default_role, overwrite=perms, reason=f"Lockdown by {ctx.author}: {reason}")
                    locked_count += 1
                except discord.HTTPException:
                    pass
        embed = build_embed(
            "Server Lockdown Active",
            f"Locked **{locked_count}** public text channel(s).\n**Reason:** {reason}",
            color=COLOR_ERROR,
        )
        await self._log_case(ctx.guild, embed)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="unlockdown", description="Lift emergency lockdown across public text channels.")
    @app_commands.describe(reason="Reason for lifting lockdown")
    @commands.has_permissions(administrator=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def unlockdown(self, ctx: commands.Context, *, reason: str = "Lockdown lifted.") -> None:
        if ctx.interaction:
            await ctx.defer()
        unlocked_count = 0
        for ch in ctx.guild.text_channels:
            perms = ch.overwrites_for(ctx.guild.default_role)
            if perms.view_channel is False:
                continue
            if perms.send_messages is False:
                perms.send_messages = None
                try:
                    await ch.set_permissions(ctx.guild.default_role, overwrite=perms, reason=f"Unlockdown by {ctx.author}: {reason}")
                    unlocked_count += 1
                except discord.HTTPException:
                    pass
        embed = build_embed(
            "Server Lockdown Lifted",
            f"Unlocked **{unlocked_count}** public text channel(s).\n**Reason:** {reason}",
            color=COLOR_SUCCESS,
        )
        await self._log_case(ctx.guild, embed)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="nick", description="Change or reset a member's server nickname.")
    @app_commands.describe(member="Member whose nickname to change", nickname="New nickname (leave blank to reset)")
    @commands.has_permissions(manage_nicknames=True)
    @commands.bot_has_permissions(manage_nicknames=True)
    async def nick(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        nickname: str | None = None,
    ) -> None:
        err = check_target_hierarchy(ctx.guild, ctx.author, member, ctx.guild.me)
        if err:
            await ctx.reply(embed=build_embed("Action Blocked", err, color=COLOR_ERROR), ephemeral=True)
            return

        await member.edit(nick=nickname, reason=f"Nickname changed by {ctx.author}")
        msg = (
            f"Reset nickname for {member.mention}."
            if not nickname
            else f"Updated nickname for {member.mention} to **{nickname}**."
        )
        await ctx.reply(embed=build_embed("Nickname Updated", msg, color=COLOR_SUCCESS))


async def setup(bot: NovaModBot) -> None:
    await bot.add_cog(ModerationCog(bot))
