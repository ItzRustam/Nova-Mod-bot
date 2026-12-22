"""Main Discord Moderation Bot entrypoint for Nova Lagacy : The Rivival."""

from __future__ import annotations

import asyncio
import atexit
import logging
import os
import signal
import sys
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import (
    ALLOWED_GUILD_ID,
    BOT_ACTIVITY_TEXT,
    COLOR_ERROR,
    DATA_DIR,
    HEARTBEAT_INTERVAL_SECONDS,
    PID_FILE,
    SERVER_NAME,
    ensure_data_dir,
    get_command_prefix,
    get_discord_token,
)
from database import ModerationDatabase
from utils.helpers import build_embed, is_allowed_guild, is_bot_activated, write_status_state

ensure_data_dir()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(DATA_DIR / "bot.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("NovaModBot")

EXTENSIONS = (
    "cogs.logging",
    "cogs.moderation",
    "cogs.automod",
    "cogs.admin",
)


class NovaModBot(commands.Bot):
    """Moderation bot locked exclusively to Nova Lagacy : The Rivival."""

    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.moderation = True

        super().__init__(
            command_prefix=commands.when_mentioned_or(get_command_prefix()),
            intents=intents,
            status=discord.Status.dnd,
            activity=discord.Game(name=BOT_ACTIVITY_TEXT),
            help_command=None,
        )
        self.db = ModerationDatabase()
        self._synced_guild = False

        # Global checks: refuse any prefix or slash command outside ALLOWED_GUILD_ID
        self.add_check(self._check_prefix_guild)
        self.tree.interaction_check = self._check_interaction_guild
        self.tree.on_error = self._on_app_command_error

    async def _check_prefix_guild(self, ctx: commands.Context) -> bool:
        return is_allowed_guild(ctx.guild)

    async def _check_interaction_guild(self, interaction: discord.Interaction) -> bool:
        if is_allowed_guild(interaction.guild):
            return True
        if not interaction.response.is_done():
            await interaction.response.send_message(
                f"This bot is locked exclusively to **{SERVER_NAME}** (`{ALLOWED_GUILD_ID}`).",
                ephemeral=True,
            )
        return False

    async def setup_hook(self) -> None:
        for ext in EXTENSIONS:
            await self.load_extension(ext)
            logger.info("Loaded extension: %s", ext)

        # Sync slash commands exclusively to Nova Lagacy : The Rivival
        guild_obj = discord.Object(id=ALLOWED_GUILD_ID)
        self.tree.copy_global_to(guild=guild_obj)
        try:
            synced = await self.tree.sync(guild=guild_obj)
            self._synced_guild = True
            logger.info("Synced %d slash command(s) to guild %s.", len(synced), ALLOWED_GUILD_ID)
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.warning("Could not sync slash commands during setup_hook: %s", exc)

        if not self.heartbeat_loop.is_running():
            self.heartbeat_loop.start()

    async def _enforce_single_server(self) -> None:
        """Leave any guild that is not ALLOWED_GUILD_ID."""
        for guild in list(self.guilds):
            if guild.id != ALLOWED_GUILD_ID:
                logger.warning("Leaving unauthorized guild: %s (%s)", guild.name, guild.id)
                try:
                    await guild.leave()
                except discord.HTTPException as exc:
                    logger.error("Failed leaving guild %s: %s", guild.id, exc)

    async def _apply_dnd_presence(self) -> None:
        await self.change_presence(
            status=discord.Status.dnd,
            activity=discord.Game(name=BOT_ACTIVITY_TEXT),
        )

    @tasks.loop(seconds=HEARTBEAT_INTERVAL_SECONDS)
    async def heartbeat_loop(self) -> None:
        if not is_bot_activated():
            logger.info("Bot deactivated via dashboard; shutting down.")
            await self.close()
            return
        if not PID_FILE.exists():
            _write_pid()
        if self.is_ready() and not self.is_closed():
            write_status_state(online=True, pid=os.getpid())

    @heartbeat_loop.before_loop
    async def _before_heartbeat(self) -> None:
        await self.wait_until_ready()

    async def on_ready(self) -> None:
        await self._enforce_single_server()
        await self._apply_dnd_presence()

        if not self._synced_guild and self.get_guild(ALLOWED_GUILD_ID) is not None:
            try:
                synced = await self.tree.sync(guild=discord.Object(id=ALLOWED_GUILD_ID))
                self._synced_guild = True
                logger.info("Synced %d slash command(s) on_ready.", len(synced))
            except discord.HTTPException as exc:
                logger.warning("Deferred guild sync failed: %s", exc)

        write_status_state(online=True, pid=os.getpid())
        logger.info("Logged in as %s (%s) | Status: DND | Playing %s", self.user, self.user.id, BOT_ACTIVITY_TEXT)

    async def on_resumed(self) -> None:
        await self._apply_dnd_presence()
        write_status_state(online=True, pid=os.getpid())

    async def on_disconnect(self) -> None:
        write_status_state(online=False, pid=os.getpid())

    async def on_guild_join(self, guild: discord.Guild) -> None:
        if guild.id != ALLOWED_GUILD_ID:
            logger.warning("Joined unauthorized guild %s (%s); leaving immediately.", guild.name, guild.id)
            try:
                await guild.leave()
            except discord.HTTPException as exc:
                logger.error("Failed leaving unauthorized guild %s: %s", guild.id, exc)
            return

        if not self._synced_guild and self.application_id:
            try:
                await self.tree.sync(guild=discord.Object(id=ALLOWED_GUILD_ID))
                self._synced_guild = True
            except (discord.HTTPException, discord.ClientException):
                pass

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.CheckFailure):
            return
        if isinstance(error, commands.CommandNotFound):
            return
        await self._send_error(ctx, error)

    async def _on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.CheckFailure):
            return
        msg = str(getattr(error, "original", error))
        embed = build_embed("Command Error", msg, color=COLOR_ERROR)
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _send_error(self, ctx: commands.Context, error: Exception) -> None:
        err = getattr(error, "original", error)
        if isinstance(err, commands.MissingPermissions):
            msg = "You do not have permission to use this command."
        elif isinstance(err, commands.BotMissingPermissions):
            msg = "I lack the required Discord permissions to complete this action."
        elif isinstance(err, (commands.MissingRequiredArgument, commands.BadArgument)):
            msg = str(err)
        else:
            logger.exception("Unhandled command error", exc_info=err)
            msg = str(err) or "An unexpected error occurred."

        await ctx.reply(embed=build_embed("Command Error", msg, color=COLOR_ERROR), ephemeral=True)

    async def close(self) -> None:
        if self.heartbeat_loop.is_running():
            self.heartbeat_loop.cancel()
        write_status_state(online=False, pid=os.getpid())
        self.db.close()
        await super().close()


def _write_pid() -> None:
    ensure_data_dir()
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")


def _cleanup_runtime_files() -> None:
    write_status_state(online=False, pid=os.getpid())
    try:
        if PID_FILE.exists() and PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def main() -> int:
    _write_pid()
    atexit.register(_cleanup_runtime_files)
    write_status_state(online=False, pid=os.getpid())

    token = get_discord_token()
    if not token:
        logger.error("DISCORD_TOKEN is missing in .env or environment. Bot remains offline.")
        _cleanup_runtime_files()
        return 1

    bot = NovaModBot()

    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info("Received signal %s, shutting down...", signum)
        write_status_state(online=False, pid=os.getpid())
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        bot.run(token, log_handler=None)
    except KeyboardInterrupt:
        logger.info("Bot shutdown requested.")
    except discord.LoginFailure:
        logger.error("Invalid Discord token provided. Bot remains offline.")
        return 1
    finally:
        _cleanup_runtime_files()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
