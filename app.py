"""Streamlit controls and local data preview."""

import sqlite3
from contextlib import closing

import pandas as pd
import streamlit as st

import transcript_fetch as tf
from config import DB_PATH, YOUTUBE_API_KEY
from pipeline import sync_channel
from storage import init_db
from youtube_api import YouTubeError


def main():
    st.set_page_config(page_title="YouTube Data Ingestion", layout="wide")
    st.title("YouTube Data Ingestion Pipeline")
    st.markdown(
        "Fetch video metadata and transcripts from any YouTube channel and store them in a local SQLite database."
    )

    init_db()

    api_key = YOUTUBE_API_KEY
    if not api_key or api_key == "your_youtube_api_key_here":
        st.error("Set YOUTUBE_API_KEY in .env or your environment and restart the app.")
        st.stop()

    with st.sidebar:
        st.header("Configuration")
        channel_input = st.text_input(
            "Target Channel ID or Handle",
            placeholder="e.g., @GoogleDevelopers or UCxxxxxxxxxxxxxxxx",
            key="channel_input",
        )
        fetch_btn = st.button("Fetch & Store Channel Data", type="primary", width="stretch")

    if fetch_btn:
        current_channel = channel_input.strip()
        if not current_channel:
            st.error("Please provide a Channel ID or Handle.")
            return

        with st.status("Loading channel and video metadata…", expanded=True) as status:
            progress = st.empty()

            def show_progress(current, total, video_id, outcome):
                progress.progress(
                    current / total, text=f"Transcript {current}/{total} · {video_id} · {outcome}"
                )

            try:
                result = sync_channel(YOUTUBE_API_KEY, current_channel, on_progress=show_progress)
            except (YouTubeError, sqlite3.Error) as error:
                status.update(label="Ingestion stopped", state="error")
                st.error(str(error))
                return

            st.session_state.pop("preview_channel_filter", None)
            st.session_state["last_fetched_channel_id"] = result.channel_id
            st.write(f"{result.discovered} videos discovered · {result.saved} metadata rows saved")
            if result.saved < result.discovered:
                st.warning(f"{result.discovered - result.saved} videos had no accessible metadata.")
            counts = result.counts
            st.write(
                f"Captions saved {counts[tf.OK]} · unavailable {counts[tf.NO_TRANSCRIPT]} · "
                f"retryable failures {counts[tf.BLOCKED]} · previously handled {result.saved - result.queued}"
            )
            if result.remaining or counts[tf.BLOCKED]:
                status.update(label="Saved progress. Some transcripts need a retry.", state="error")
                st.warning(f"{result.remaining} unattempted. Wait before running again to resume.")
            elif not result.saved:
                status.update(label="No accessible videos found.", state="error")
            else:
                status.update(label="Channel sync complete", state="complete")
                st.success(f"Saved metadata for {result.saved} videos from {result.channel_id}.")

    st.divider()
    st.header("Database Preview")

    # If a fetch was just completed, default the preview filter to that channel.
    last_channel_id = st.session_state.get("last_fetched_channel_id", "")

    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            # Let the user choose: view all channels or the last-fetched one.
            all_channel_ids = pd.read_sql_query(
                "SELECT DISTINCT channel_id FROM videos ORDER BY channel_id", conn
            )["channel_id"].tolist()

            filter_options = ["All Channels"] + all_channel_ids
            default_idx = 0
            if last_channel_id and last_channel_id in filter_options:
                default_idx = filter_options.index(last_channel_id)

            selected_channel = st.selectbox(
                "Filter by Channel ID",
                options=filter_options,
                index=default_idx,
                key="preview_channel_filter",
            )

            if selected_channel == "All Channels":
                df_videos = pd.read_sql_query(
                    "SELECT * FROM videos ORDER BY published_at DESC", conn
                )
                df_captions = pd.read_sql_query("SELECT * FROM captions", conn)
            else:
                df_videos = pd.read_sql_query(
                    "SELECT * FROM videos WHERE channel_id = ? ORDER BY published_at DESC",
                    conn,
                    params=(selected_channel,),
                )
                df_captions = pd.read_sql_query(
                    "SELECT c.* FROM captions c JOIN videos v ON v.video_id = c.video_id WHERE v.channel_id = ?",
                    conn,
                    params=(selected_channel,),
                )

            if not df_videos.empty:
                st.caption(f"Showing **{len(df_videos)}** videos for: `{selected_channel}`")
                tab1, tab2 = st.tabs(["Videos Metadata", "Video Transcripts (Captions)"])
                with tab1:
                    st.dataframe(df_videos, width="stretch")
                with tab2:
                    st.dataframe(df_captions, width="stretch")
            else:
                st.info(
                    "The database is currently empty. Run an ingestion job to populate the tables."
                )
    except Exception as e:
        st.error(f"Error loading data from database: {e}")


if __name__ == "__main__":
    main()
