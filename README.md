# Nova Lagacy : The Rivival — Moderation Discord Bot

A complete Discord Moderation Bot exclusively locked to **Nova Lagacy : The Rivival** (`1584514872312602767`), paired with a minimal Streamlit dashboard that automatically launches the bot and displays **Online / Offline** and **DND** status.

## Features
- **Single-Server Lock (`1584514872312602767`)**:
  - Slash commands sync only to server `1584514872312602767`.
  - Automatically leaves any other guild on startup or `on_guild_join`.
  - Blocks all prefix and slash commands outside `1584514872312602767`.
- **Presence**: Always set to **Do Not Disturb (`DND`)** with **Playing Nova Lagacy : The Revival**.
- **Moderation Suite** (`/slash` and `!prefix` hybrid commands):
  - `/ban`, `/hackban`, `/softban`, `/unban`, `/kick`, `/timeout`, `/untimeout`, `/nick`
  - `/warn`, `/warnings`, `/delwarn`, `/clearwarns` (with configurable auto-escalation thresholds via `/setwarns`)
  - `/case`, `/reason`, `/history`, `/note`, `/notes`
  - `/purge`, `/slowmode`, `/lock`, `/unlock`, `/lockdown`, `/unlockdown`
- **AutoMod** (`/automod`): Anti-spam, anti-invites, anti-links, anti-mass-mentions, anti-caps, banned words filter, and role/channel exemptions.
- **Audit & Mod Logging** (`/modlog set`): Logs mod actions, message edits/deletes, member joins/leaves, nickname changes, and role updates.
- **Streamlit Dashboard** (`dashboard.py`): Automatically starts `bot.py` and displays only App Status (`Online` / `Offline`) and `DND` status.

## Setup
1. Copy `.env.example` to `.env` and add your bot token:
   ```bash
   cp .env.example .env
   ```
   Edit `.env`:
   ```env
   DISCORD_TOKEN=your_actual_bot_token
   COMMAND_PREFIX=!
   ```
2. In the Discord Developer Portal for your bot application, enable:
   - **Server Members Intent**
   - **Message Content Intent**
3. Invite the bot to **Nova Lagacy : The Rivival** (`1584514872312602767`) with `bot` and `applications.commands` scopes and moderation permissions.
4. Run the Streamlit dashboard (which also starts the bot automatically):
   ```bash
   .venv/bin/streamlit run dashboard.py
   ```
