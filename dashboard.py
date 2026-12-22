"""Minimal Streamlit status dashboard with password-protected bot activation control."""

from __future__ import annotations

import streamlit as st

from config import ENV_FILE, ensure_data_dir
from utils.runtime import (
    is_bot_activated,
    is_bot_running,
    read_bot_status,
    start_bot_process,
    stop_bot_process,
    verify_control_password,
)


def _env_stamp() -> float:
    return ENV_FILE.stat().st_mtime if ENV_FILE.exists() else 0.0


def ensure_bot_started() -> None:
    """Launch bot.py on dashboard load when persisted state is Activated and bot is not running."""
    ensure_data_dir()
    if not is_bot_activated() or is_bot_running():
        return

    current_stamp = _env_stamp()
    last_stamp = st.session_state.get("bot_launch_env_stamp")
    if st.session_state.get("bot_launch_attempted") and last_stamp == current_stamp:
        return

    st.session_state["bot_launch_attempted"] = True
    st.session_state["bot_launch_env_stamp"] = current_stamp
    start_bot_process(wait_seconds=6.0)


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
            margin: 10vh auto 1rem auto;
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

    running_now = is_bot_running()
    rendered_running = st.session_state.get("rendered_bot_running")
    if (
        st.session_state.get("pending_action") is None
        and rendered_running is not None
        and running_now != rendered_running
    ):
        st.session_state["rendered_bot_running"] = running_now
        st.rerun(scope="app")


def render_bot_controls() -> None:
    bot_running = is_bot_running()
    st.session_state["rendered_bot_running"] = bot_running
    expected_action = "deactivate" if bot_running else "activate"

    # Keep any open password prompt synchronized with live bot state
    pending = st.session_state.get("pending_action")
    if pending is not None and pending != expected_action:
        st.session_state["pending_action"] = None
        pending = None

    _, center_col, _ = st.columns([1, 2, 1])
    with center_col:
        if bot_running:
            if st.button("Deactivate Bot", key="btn_deactivate", use_container_width=True, type="primary"):
                st.session_state["pending_action"] = "deactivate"
                st.session_state.pop("password_error", None)
                st.session_state.pop("control_error", None)
                st.rerun()
        else:
            if st.button("Activate Bot", key="btn_activate", use_container_width=True, type="primary"):
                st.session_state["pending_action"] = "activate"
                st.session_state.pop("password_error", None)
                st.session_state.pop("control_error", None)
                st.rerun()

        if st.session_state.get("control_error"):
            st.error(st.session_state["control_error"])

        pending = st.session_state.get("pending_action")
        if pending in {"activate", "deactivate"}:
            action_label = "Deactivate Bot" if pending == "deactivate" else "Activate Bot"
            with st.form("password_confirm_form", clear_on_submit=True):
                entered_password = st.text_input(
                    f"Enter password to {pending} bot",
                    type="password",
                    key="control_password_input",
                )
                col_confirm, col_cancel = st.columns(2)
                confirm = col_confirm.form_submit_button(
                    f"Confirm {action_label}",
                    use_container_width=True,
                )
                cancel = col_cancel.form_submit_button(
                    "Cancel",
                    use_container_width=True,
                )

                if cancel:
                    st.session_state["pending_action"] = None
                    st.session_state.pop("password_error", None)
                    st.rerun()

                if confirm:
                    if not verify_control_password(entered_password):
                        st.session_state["password_error"] = "Incorrect password."
                        st.rerun()

                    st.session_state["pending_action"] = None
                    st.session_state.pop("password_error", None)
                    if pending == "deactivate":
                        stop_bot_process()
                    else:
                        started_pid = start_bot_process(wait_seconds=6.0)
                        if started_pid is None:
                            st.session_state["control_error"] = "Bot could not start. Verify DISCORD_TOKEN in .env."
                    st.rerun()

            if st.session_state.get("password_error"):
                st.error(st.session_state["password_error"])


st.session_state["rendered_bot_running"] = is_bot_running()
render_status_card()
render_bot_controls()
