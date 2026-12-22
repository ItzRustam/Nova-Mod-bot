"""Automated tests for Nova Lagacy : The Rivival moderation bot and dashboard state."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

import config
from bot import NovaModBot
from cogs.automod import evaluate_message_violations
from database import ModerationDatabase
from utils.helpers import (
    MAX_TIMEOUT_SECONDS,
    check_target_hierarchy,
    format_duration,
    is_allowed_guild,
    parse_duration,
    read_bot_status,
    write_status_state,
)


class ConfigAndPresenceTests(unittest.TestCase):
    def test_locked_server_constants(self) -> None:
        self.assertEqual(config.ALLOWED_GUILD_ID, 1584514872312602767)
        self.assertEqual(config.SERVER_NAME, "Nova Lagacy : The Rivival")
        self.assertEqual(config.BOT_STATUS_MODE, "dnd")
        self.assertEqual(config.BOT_ACTIVITY_TEXT, "Nova Lagacy : The Revival")

    def test_is_allowed_guild(self) -> None:
        allowed = SimpleNamespace(id=1584514872312602767)
        other = SimpleNamespace(id=999999999999999999)
        self.assertTrue(is_allowed_guild(allowed))
        self.assertFalse(is_allowed_guild(other))
        self.assertFalse(is_allowed_guild(None))


class DurationAndHierarchyTests(unittest.TestCase):
    def test_parse_duration(self) -> None:
        self.assertEqual(parse_duration("30s"), 30)
        self.assertEqual(parse_duration("10m"), 600)
        self.assertEqual(parse_duration("2h30m"), 9000)
        self.assertEqual(parse_duration("1d"), 86400)
        self.assertEqual(parse_duration("1w"), 604800)
        self.assertEqual(parse_duration("120"), 120)
        self.assertIsNone(parse_duration(""))
        self.assertIsNone(parse_duration("0m"))
        self.assertIsNone(parse_duration("abc"))
        self.assertEqual(MAX_TIMEOUT_SECONDS, 28 * 86400)

    def test_format_duration(self) -> None:
        self.assertEqual(format_duration(3665), "1h 1m 5s")
        self.assertEqual(format_duration(86400), "1d")
        self.assertEqual(format_duration(0), "0s")

    def test_hierarchy_checks(self) -> None:
        guild = SimpleNamespace(owner_id=1)
        actor = SimpleNamespace(id=10, top_role=5)
        bot_member = SimpleNamespace(id=20, top_role=6)
        lower_target = SimpleNamespace(id=30, top_role=3)
        higher_target = SimpleNamespace(id=31, top_role=7)
        owner_target = SimpleNamespace(id=1, top_role=10)

        self.assertIsNone(check_target_hierarchy(guild, actor, lower_target, bot_member))
        self.assertIsNotNone(check_target_hierarchy(guild, actor, actor, bot_member))
        self.assertIsNotNone(check_target_hierarchy(guild, actor, bot_member, bot_member))
        self.assertIsNotNone(check_target_hierarchy(guild, actor, owner_target, bot_member))
        self.assertIsNotNone(check_target_hierarchy(guild, actor, higher_target, bot_member))


class DatabaseTests(unittest.TestCase):
    def test_cases_warnings_notes_and_automod(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = ModerationDatabase(Path(tmp) / "test.db")
                try:
                    case1, count1 = await db.add_warning(111, 222, "Spamming")
                    self.assertEqual(case1["action"], "WARN")
                    self.assertEqual(count1, 1)

                    _, count2 = await db.add_warning(111, 222, "Repeated spam")
                    self.assertEqual(count2, 2)

                    updated = await db.update_case_reason(case1["id"], "Updated spam reason")
                    self.assertEqual(updated["reason"], "Updated spam reason")

                    removed = await db.deactivate_warning_by_case(case1["id"])
                    self.assertTrue(removed)
                    remaining = await db.get_warnings(111, active_only=True)
                    self.assertEqual(len(remaining), 1)

                    cleared = await db.clear_warnings(111)
                    self.assertEqual(cleared, 1)
                    self.assertEqual(await db.get_warnings(111, active_only=True), [])

                    note = await db.add_note(111, 222, "Watch for alt accounts")
                    self.assertEqual(note["note"], "Watch for alt accounts")
                    self.assertEqual(len(await db.get_notes(111)), 1)

                    await db.add_banned_word("BadWord")
                    self.assertEqual(await db.get_banned_words(), ["badword"])
                    await db.remove_banned_word("badword")
                    self.assertEqual(await db.get_banned_words(), [])

                    await db.update_setting("modlog_channel_id", 555666)
                    settings = await db.get_settings()
                    self.assertEqual(settings["modlog_channel_id"], 555666)
                finally:
                    db.close()

        asyncio.run(_run())


class AutoModRulesTests(unittest.TestCase):
    def test_evaluate_message_violations(self) -> None:
        settings = {
            "automod_invites": 1,
            "automod_links": 0,
            "automod_mentions": 1,
            "automod_caps": 1,
            "mention_limit": 4,
        }
        v_invite = evaluate_message_violations("Join discord.gg/test123 now!", 0, settings, [])
        self.assertIn("Unauthorized Discord invite link", v_invite)

        v_mentions = evaluate_message_violations("hello everyone", 5, settings, [])
        self.assertTrue(any("Mass mentions" in v for v in v_mentions))

        v_caps = evaluate_message_violations("STOP SHOUTING RIGHT NOW PLEASE", 0, settings, [])
        self.assertIn("Excessive capital letters", v_caps)

        v_words = evaluate_message_violations("this has a badword inside", 0, settings, ["badword"])
        self.assertIn("Prohibited word/phrase", v_words)

        v_clean = evaluate_message_violations("Welcome to Nova Lagacy : The Rivival!", 1, settings, ["badword"])
        self.assertEqual(v_clean, [])


class StatusFileTests(unittest.TestCase):
    def test_status_online_offline_and_dnd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            status_file = tmp_path / "status.json"
            pid_file = tmp_path / "bot.pid"
            pid_file.write_text(str(os.getpid()), encoding="utf-8")

            write_status_state(online=True, status_file=status_file, pid=os.getpid())
            state = read_bot_status(status_file=status_file, pid_file=pid_file, timeout_seconds=20)
            self.assertTrue(state["online"])
            self.assertEqual(state["status"], "dnd")

            write_status_state(online=False, status_file=status_file, pid=os.getpid())
            state_off = read_bot_status(status_file=status_file, pid_file=pid_file, timeout_seconds=20)
            self.assertFalse(state_off["online"])
            self.assertEqual(state_off["status"], "dnd")

            # Stale heartbeat should report offline
            stale_payload = {
                "online": True,
                "status": "dnd",
                "pid": os.getpid(),
                "updated_at": time.time() - 60,
            }
            status_file.write_text(json.dumps(stale_payload), encoding="utf-8")
            state_stale = read_bot_status(status_file=status_file, pid_file=pid_file, timeout_seconds=20)
            self.assertFalse(state_stale["online"])


class BotSingleGuildAndExtensionsTests(unittest.TestCase):
    def test_bot_loads_extensions_and_leaves_foreign_guilds(self) -> None:
        async def _run() -> None:
            bot = NovaModBot()
            try:
                self.assertEqual(bot.status, discord.Status.dnd)
                self.assertIsInstance(bot.activity, discord.Game)
                self.assertEqual(bot.activity.name, "Nova Lagacy : The Revival")

                for ext in ("cogs.logging", "cogs.moderation", "cogs.automod", "cogs.admin"):
                    await bot.load_extension(ext)

                self.assertIsNotNone(bot.get_cog("Moderation"))
                self.assertIsNotNone(bot.get_cog("AutoMod"))
                self.assertIsNotNone(bot.get_cog("Logging"))
                self.assertIsNotNone(bot.get_cog("Admin"))

                # Test guild join lock: foreign guild must be left immediately
                foreign_guild = MagicMock()
                foreign_guild.id = 1234567890
                foreign_guild.name = "Other Server"
                foreign_guild.leave = AsyncMock()
                await bot.on_guild_join(foreign_guild)
                foreign_guild.leave.assert_awaited_once()

                allowed_guild = MagicMock()
                allowed_guild.id = 1584514872312602767
                allowed_guild.name = "Nova Lagacy : The Rivival"
                allowed_guild.leave = AsyncMock()
                await bot.on_guild_join(allowed_guild)
                allowed_guild.leave.assert_not_awaited()
            finally:
                bot.db.close()
                await bot.close()

        asyncio.run(_run())


class DashboardSmokeTests(unittest.TestCase):
    def test_streamlit_dashboard_renders_online_offline_and_dnd(self) -> None:
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest

        dashboard_path = str(config.BASE_DIR / "dashboard.py")

        with (
            patch("subprocess.Popen") as mock_popen,
            patch("utils.helpers.is_pid_alive", return_value=False),
            patch("utils.helpers.read_bot_status", return_value={"online": True, "status": "dnd"}),
        ):
            at = AppTest.from_file(dashboard_path).run()
            self.assertFalse(at.exception)
            mock_popen.assert_called_once()
            rendered = "\n".join(m.value for m in at.markdown)
            self.assertIn("Online", rendered)
            self.assertIn("DND", rendered)
            self.assertNotIn("Offline", rendered)

        with (
            patch("subprocess.Popen"),
            patch("utils.helpers.is_pid_alive", return_value=True),
            patch("utils.helpers.read_bot_status", return_value={"online": False, "status": "dnd"}),
        ):
            at_off = AppTest.from_file(dashboard_path).run()
            self.assertFalse(at_off.exception)
            rendered_off = "\n".join(m.value for m in at_off.markdown)
            self.assertIn("Offline", rendered_off)
            self.assertIn("DND", rendered_off)
            self.assertNotIn("Online", rendered_off)


if __name__ == "__main__":
    unittest.main()
