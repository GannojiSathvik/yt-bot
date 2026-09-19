import streamlit as st
import os
import sqlite3
import requests
import http.cookiejar
import pandas as pd
from youtube_transcript_api import (
    YouTubeTranscriptApi,
    TranscriptsDisabled,
    NoTranscriptFound,
    CouldNotRetrieveTranscript,
    RequestBlocked,
    IpBlocked,
    AgeRestricted,
    VideoUnavailable,
)
from typing import List, Dict, Any, Optional

# Constants
YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
DB_DIR = "database"
DB_PATH = os.path.join(DB_DIR, "youtube_data.db")

def init_db() -> None:
    """Initialize the SQLite database and create necessary tables."""
    if not os.path.exists(DB_DIR):
        os.makedirs(DB_DIR)
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS videos (
            video_id TEXT PRIMARY KEY,
            channel_id TEXT,
            title TEXT,
            published_at TEXT,
            view_count INTEGER,
            like_count INTEGER,
            duration TEXT
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS captions (
            video_id TEXT PRIMARY KEY,
            full_transcript TEXT,
            FOREIGN KEY(video_id) REFERENCES videos(video_id)
        )
    ''')
    
    conn.commit()
    conn.close()

def get_channel_info(api_key: str, channel_input: str) -> Optional[Dict[str, str]]:
    """Resolve the channel ID and its Uploads playlist ID from a channel ID or handle."""
    url = f"{YOUTUBE_API_BASE}/channels"
    params = {"part": "contentDetails,id", "key": api_key}
    
    # Check if the input is a handle (e.g. @channel)
    if channel_input.startswith("@"):
        params["forHandle"] = channel_input
    else:
        params["id"] = channel_input
        
    try:
        response = requests.get(url, params=params)
        response.raise_for_status()
        data = response.json()
        items = data.get("items", [])
        if not items:
            return None
        return {
            "channel_id": items[0]["id"],
            "uploads_playlist_id": items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        }
    except requests.exceptions.RequestException as e:
        st.error(f"Error fetching channel info: {e}")
        return None

def get_video_ids(api_key: str, playlist_id: str) -> List[str]:
    """Paginate through a playlist to extract all video IDs."""
    url = f"{YOUTUBE_API_BASE}/playlistItems"
    video_ids = []
    next_page_token = None
    
    while True:
        params = {
            "part": "contentDetails",
            "playlistId": playlist_id,
            "maxResults": 50,
            "key": api_key,
            "pageToken": next_page_token
        }
        try:
            response = requests.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            
            for item in data.get("items", []):
                video_ids.append(item["contentDetails"]["videoId"])
                
            next_page_token = data.get("nextPageToken")
            if not next_page_token:
                break
        except requests.exceptions.RequestException as e:
            st.error(f"Error fetching playlist items: {e}")
            break
            
    return video_ids

def get_video_stats(api_key: str, video_ids: List[str], channel_id: str) -> List[Dict[str, Any]]:
    """Fetch video metadata and statistics in batches."""
    url = f"{YOUTUBE_API_BASE}/videos"
    stats = []
    
    # YouTube API limits ID batches to 50 per request
    chunk_size = 50
    for i in range(0, len(video_ids), chunk_size):
        chunk = video_ids[i:i + chunk_size]
        params = {
            "part": "snippet,statistics,contentDetails",
            "id": ",".join(chunk),
            "key": api_key
        }
        try:
            response = requests.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            for item in data.get("items", []):
                stats.append({
                    "video_id": item["id"],
                    "channel_id": channel_id,
                    "title": item["snippet"]["title"],
                    "published_at": item["snippet"]["publishedAt"],
                    "view_count": int(item["statistics"].get("viewCount", 0)),
                    "like_count": int(item["statistics"].get("likeCount", 0)),
                    "duration": item["contentDetails"]["duration"]
                })
        except requests.exceptions.RequestException as e:
            st.error(f"Error fetching video stats: {e}")
            
    return stats

def _build_ytt_api() -> YouTubeTranscriptApi:
    """
    Build a YouTubeTranscriptApi instance, loading cookies.txt if it exists.
    Uses the correct v1.2.4 constructor: YouTubeTranscriptApi(http_client=session)
    """
    cookie_jar = http.cookiejar.MozillaCookieJar('cookies.txt')
    if os.path.exists('cookies.txt'):
        try:
            cookie_jar.load(ignore_discard=True, ignore_expires=True)
        except Exception:
            pass  # proceed without cookies if loading fails
    session = requests.Session()
    session.cookies = cookie_jar
    return YouTubeTranscriptApi(http_client=session)


def get_transcripts(video_ids: List[str], progress_callback=None) -> List[Dict[str, str]]:
    """
    Fetch transcripts for a list of videos using youtube-transcript-api v1.2.4.
    Uses the instance-based API: ytt_api.list(vid) -> t.fetch() -> snippet.text
    """
    _KNOWN_ERRORS = (
        TranscriptsDisabled, NoTranscriptFound, CouldNotRetrieveTranscript,
        RequestBlocked, IpBlocked, AgeRestricted, VideoUnavailable,
    )
    transcripts = []
    total = len(video_ids)
    ytt_api = _build_ytt_api()

    for i, vid in enumerate(video_ids):
        full_text = ""
        try:
            tlist = ytt_api.list(vid)
            for track in tlist:
                try:
                    snippets = track.fetch()
                    if snippets:
                        if isinstance(snippets[0], dict):
                            full_text = " ".join(s["text"] for s in snippets)
                        else:
                            full_text = " ".join(s.text for s in snippets)
                        break  # got a usable track
                except Exception:
                    continue  # try next track
        except _KNOWN_ERRORS as e:
            # Expected: transcripts disabled, blocked, age-restricted, etc.
            # full_text stays ""
            pass
        except Exception as e:
            # Unexpected — log it but don't crash the loop
            st.warning(f"Unexpected error fetching transcript for {vid}: {type(e).__name__}: {e}")

        transcripts.append({"video_id": vid, "full_transcript": full_text})

        if progress_callback:
            progress_callback(i + 1, total, vid)

    return transcripts

def insert_data_to_db(videos: List[Dict[str, Any]], transcripts: List[Dict[str, str]]) -> None:
    """Ingest extracted data into the SQLite database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Insert videos using INSERT OR REPLACE to avoid duplicates
    video_query = '''
        INSERT OR REPLACE INTO videos (video_id, channel_id, title, published_at, view_count, like_count, duration)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    '''
    video_data = [
        (v["video_id"], v["channel_id"], v["title"], v["published_at"], v["view_count"], v["like_count"], v["duration"])
        for v in videos
    ]
    cursor.executemany(video_query, video_data)
    
    # Insert transcripts (only if they exist)
    caption_query = '''
        INSERT OR REPLACE INTO captions (video_id, full_transcript)
        VALUES (?, ?)
    '''
    caption_data = [
        (t["video_id"], t["full_transcript"])
        for t in transcripts
    ]
    cursor.executemany(caption_query, caption_data)
    
    conn.commit()
    conn.close()

def main():
    st.set_page_config(page_title="YouTube Data Ingestion", layout="wide")
    st.title("YouTube Data Ingestion Pipeline")
    st.markdown("Fetch video metadata and transcripts from any YouTube channel and store them in a local SQLite database.")
    
    init_db()
    
    # Read the API key from the environment (see .env.example). Never hardcode secrets.
    api_key = os.environ.get("YOUTUBE_API_KEY", "")
    if not api_key:
        st.error("YOUTUBE_API_KEY is not set. Copy .env.example to .env, add your key, and start via ./start.sh (or export it).")
        st.stop()
    
    with st.sidebar:
        st.header("Configuration")
        # key= is required so Streamlit reliably reads the latest typed value
        # on the same rerun that the button is clicked.
        channel_input = st.text_input(
            "Target Channel ID or Handle",
            placeholder="e.g., @GoogleDevelopers or UCxxxxxxxxxxxxxxxx",
            key="channel_input",
        )
        st.caption(
            "💡 You can use `@handle` format directly (e.g. `@mkbhd`).  \n"
            "To find a channel's ID: "
            "[🔍 YouTube Channel ID Finder](https://clevertools.in/tool/youtube-channel-id-finder)"
        )
        st.divider()
        fetch_btn = st.button("Fetch & Store Channel Data", type="primary", width="stretch")


    if fetch_btn:
        # Read the current value from session state — always fresh on every rerun.
        current_channel = st.session_state.get("channel_input", "").strip()
        if not current_channel:
            st.error("Please provide a Channel ID or Handle.")
            return

        # ── Visible debug: confirm which channel the pipeline will use ─────
        st.info(f"🔍 About to fetch: **`{current_channel}`**")

        # Reset preview filter so it switches to the new channel after fetch
        if "preview_channel_filter" in st.session_state:
            del st.session_state["preview_channel_filter"]

        with st.status("Running Data Pipeline...", expanded=True) as status:
            st.write(f"Resolving channel identifier: `{current_channel}`...")
            channel_info = get_channel_info(api_key, current_channel)

            if not channel_info:
                status.update(label="Failed to resolve channel.", state="error")
                return

            channel_id = channel_info["channel_id"]
            uploads_playlist_id = channel_info["uploads_playlist_id"]
            st.write(f"✅ Resolved → Channel ID: `{channel_id}`")
            st.write(f"✅ Uploads Playlist: `{uploads_playlist_id}`")

            # Persist so DB preview auto-filters to this channel
            st.session_state["last_fetched_channel_id"] = channel_id

            st.write("Extracting video IDs from uploads playlist...")
            video_ids = get_video_ids(api_key, uploads_playlist_id)
            st.write(f"✅ Discovered {len(video_ids)} videos.")

            if not video_ids:
                status.update(label="No videos found in the channel.", state="complete")
                return

            st.write("Fetching video statistics and metadata...")
            videos_stats = get_video_stats(api_key, video_ids, channel_id)

            st.write("Fetching video transcripts (this may take a while)...")
            progress_bar = st.progress(0)
            status_text = st.empty()

            def update_progress(current, total, vid):
                progress_bar.progress(current / total)
                status_text.text(f"Transcript {current}/{total} — {vid}")

            transcripts = get_transcripts(video_ids, progress_callback=update_progress)

            st.write("Ingesting into SQLite (INSERT OR REPLACE — no duplicates)...")
            insert_data_to_db(videos_stats, transcripts)

            status.update(label="Pipeline Complete!", state="complete")
            st.success(f"✅ Done! Fetched **{len(video_ids)}** videos from `{channel_id}`")


    st.divider()
    st.header("Database Preview")

    # If a fetch was just completed, default the preview filter to that channel.
    last_channel_id = st.session_state.get("last_fetched_channel_id", "")

    try:
        if os.path.exists(DB_PATH):
            conn = sqlite3.connect(DB_PATH)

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
                df_videos   = pd.read_sql_query("SELECT * FROM videos ORDER BY published_at DESC", conn)
                df_captions = pd.read_sql_query("SELECT * FROM captions", conn)
            else:
                df_videos = pd.read_sql_query(
                    "SELECT * FROM videos WHERE channel_id = ? ORDER BY published_at DESC",
                    conn, params=(selected_channel,)
                )
                vids_in_channel = df_videos["video_id"].tolist()
                if vids_in_channel:
                    placeholders = ",".join(["?"] * len(vids_in_channel))
                    df_captions = pd.read_sql_query(
                        f"SELECT * FROM captions WHERE video_id IN ({placeholders})",
                        conn, params=vids_in_channel
                    )
                else:
                    df_captions = pd.DataFrame()

            conn.close()

            if not df_videos.empty:
                st.caption(f"Showing **{len(df_videos)}** videos for: `{selected_channel}`")
                tab1, tab2 = st.tabs(["Videos Metadata", "Video Transcripts (Captions)"])
                with tab1:
                    st.dataframe(df_videos, width="stretch")
                with tab2:
                    st.dataframe(df_captions, width="stretch")
            else:
                st.info("The database is currently empty. Run an ingestion job to populate the tables.")
        else:
            st.info("Database file not found yet. Run an ingestion job to create it.")
    except Exception as e:
        st.error(f"Error loading data from database: {e}")

if __name__ == "__main__":
    main()
