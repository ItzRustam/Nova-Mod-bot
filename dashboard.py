"""Minimal Streamlit status dashboard that also launches the Discord moderation bot."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import streamlit as st

from config import BASE_DIR, DATA_DIR, ENV_FILE, PID_FILE, ensure_data_dir
from utils.helpers import is_pid_alive, read_bot_status, read_pid_file

BOT_SCRIPT = BASE_DIR / "bot.py"


def _resolve_python_executable() -> str:
    """Prefer the workspace virtualenv Python so discord.py is always available."""
    venv_python = BASE_DIR / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python)
    return sys.executable


def _env_stamp() -> float:
    return ENV_FILE.stat().st_mtime if ENV_FILE.exists() else 0.0


def ensure_bot_started() -> None:
    """Launch bot.py in the background when the dashboard opens if not already running."""
    ensure_data_dir()
    pid = read_pid_file(PID_FILE)
    if is_pid_alive(pid):
        return

    current_stamp = _env_stamp()
    last_stamp = st.session_state.get("bot_launch_env_stamp")
    if st.session_state.get("bot_launch_attempted") and last_stamp == current_stamp:
        return

    st.session_state["bot_launch_attempted"] = True
    st.session_state["bot_launch_env_stamp"] = current_stamp

    log_path = DATA_DIR / "bot.log"
    with open(log_path, "a", encoding="utf-8") as log_handle:
        subprocess.Popen(
            [_resolve_python_executable(), str(BOT_SCRIPT)],
            cwd=str(BASE_DIR),
            stdout=log_handle,
            stderr=log_handle,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )


st.set_page_config(
    page_title="Bot Status",
    page_icon="🔴",
    layout="centered",
)

st.markdown(
    """
    <style>
        #MainMenu, header, footer { visibility: hidden; }
        .stApp {
            background-color: #0e1117;
            color: #ffffff;
        }
        .status-card {
            max-width: 360px;
            margin: 12vh auto 0 auto;
            padding: 2rem 2.25rem;
            border-radius: 16px;
            background: #161b22;
            border: 1px solid #30363d;
            display: flex;
            flex-direction: column;
            gap: 1.25rem;
        }
        .status-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            font-size: 1.15rem;
            font-weight: 600;
        }
        .badge {
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            padding: 0.35rem 0.85rem;
            border-radius: 999px;
            font-size: 0.95rem;
            font-weight: 600;
        }
        .badge-online {
            background: rgba(35, 165, 90, 0.16);
            color: #23a55a;
            border: 1px solid rgba(35, 165, 90, 0.45);
        }
        .badge-offline {
            background: rgba(128, 132, 142, 0.16);
            color: #949ba4;
            border: 1px solid rgba(128, 132, 142, 0.45);
        }
        .badge-dnd {
            background: rgba(242, 63, 67, 0.16);
            color: #f23f43;
            border: 1px solid rgba(242, 63, 67, 0.45);
        }
        .dot {
            width: 10px;
            height: 10px;
            border-radius: 50%;
            display: inline-block;
        }
        .dot-online { background: #23a55a; }
        .dot-offline { background: #949ba4; }
        .dot-dnd { background: #f23f43; }
    </style>
    """,
    unsafe_allow_html=True,
)

ensure_bot_started()


@st.fragment(run_every=3)
def render_status_card() -> None:
    state = read_bot_status()
    is_online = bool(state.get("online", False))
    app_label = "Online" if is_online else "Offline"
    app_cls = "badge-online" if is_online else "badge-offline"
    dot_cls = "dot-online" if is_online else "dot-offline"

    st.markdown(
        f"""
        <div class="status-card">
            <div class="status-row">
                <span>App Status</span>
                <span class="badge {app_cls}">
                    <span class="dot {dot_cls}"></span>{app_label}
                </span>
            </div>
            <div class="status-row">
                <span>Discord Status</span>
                <span class="badge badge-dnd">
                    <span class="dot dot-dnd"></span>DND
                </span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


render_status_card()
