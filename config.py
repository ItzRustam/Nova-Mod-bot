"""Central configuration for the Nova Lagacy : The Rivival moderation bot."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "moderation.db"
STATUS_FILE = DATA_DIR / "status.json"
PID_FILE = DATA_DIR / "bot.pid"
CONTROL_FILE = DATA_DIR / "control.json"
ENV_FILE = BASE_DIR / ".env"

# Dashboard activation/deactivation password
BOT_CONTROL_PASSWORD: str = "Kars6769_Nova"

# Locked server identity
ALLOWED_GUILD_ID: int = 1584514872312602767
SERVER_NAME: str = "Nova Lagacy : The Rivival"

# Presence configuration: DND + "Playing Nova Lagacy : The Revival"
BOT_STATUS_MODE: str = "dnd"
BOT_ACTIVITY_TEXT: str = "Nova Lagacy : The Revival"

# Heartbeat configuration for dashboard liveness detection
HEARTBEAT_INTERVAL_SECONDS: int = 5
HEARTBEAT_TIMEOUT_SECONDS: int = 20

# Embed theme colors
COLOR_INFO = 0x5865F2
COLOR_SUCCESS = 0x57F287
COLOR_WARNING = 0xFEE75C
COLOR_ERROR = 0xED4245
COLOR_MOD = 0xE67E22


def ensure_data_dir() -> None:
    """Create the runtime data directory if it does not exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def get_discord_token() -> str:
    """Load and return the Discord bot token from .env or environment."""
    load_dotenv(ENV_FILE, override=True)
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if token == "your_discord_bot_token_here":
        return ""
    return token


def get_command_prefix() -> str:
    """Return the configured text command prefix (default '!')."""
    load_dotenv(ENV_FILE, override=True)
    prefix = os.getenv("COMMAND_PREFIX", "!").strip()
    return prefix or "!"
