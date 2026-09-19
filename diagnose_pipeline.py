"""
Full pipeline diagnostic script.
Traces every stage and prints exact counts, errors, and DB state.
"""
import os
import sqlite3
import http.cookiejar
import requests
import traceback
from youtube_transcript_api import YouTubeTranscriptApi

# ─── CONFIG ────────────────────────────────────────────────────────────────────
API_KEY    = os.environ.get("YOUTUBE_API_KEY", "")  # set in .env / environment; never hardcode
YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"

# The app uses database/youtube_data.db — diagnose THAT path
APP_DB_PATH = os.path.join("database", "youtube_data.db")

print("=" * 60)
print("PIPELINE DIAGNOSTIC")
print("=" * 60)

# ─── 0. DB Paths ───────────────────────────────────────────────────────────────
print(f"\n[DB] App database path: {os.path.abspath(APP_DB_PATH)}")
print(f"[DB] App DB exists: {os.path.exists(APP_DB_PATH)}")

# ─── 1. Channel/Playlist ───────────────────────────────────────────────────────
# Read what channel the user last entered; we'll ask the app DB what channels are stored
channel_id = None
uploads_playlist_id = None

if os.path.exists(APP_DB_PATH):
    conn = sqlite3.connect(APP_DB_PATH)
    cur = conn.cursor()
    try:
        cur.execute("SELECT DISTINCT channel_id FROM videos LIMIT 1")
        row = cur.fetchone()
        if row:
            channel_id = row[0]
            print(f"\n[CHANNEL] Found channel_id in DB: {channel_id}")
    except Exception as e:
        print(f"[CHANNEL] Could not read channel_id from DB: {e}")
    conn.close()

if not channel_id:
    print("[ERROR] Could not find a channel_id. No data in DB. Exiting.")
    exit(1)

print(f"CHANNEL: {channel_id}")


# ─── 2. Resolve uploads playlist ───────────────────────────────────────────────
params = {"part": "contentDetails,id", "key": API_KEY}
if channel_id.startswith("@"):
    params["forHandle"] = channel_id
else:
    params["id"] = channel_id

resp = requests.get(f"{YOUTUBE_API_BASE}/channels", params=params)
resp.raise_for_status()
data = resp.json()
items = data.get("items", [])
if not items:
    print(f"[ERROR] Channel not found: {channel_id}")
    exit(1)

resolved_channel_id = items[0]["id"]
uploads_playlist_id = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
print(f"CHANNEL (resolved): {resolved_channel_id}")
print(f"PLAYLIST: {uploads_playlist_id}")

# ─── 3. Video IDs ──────────────────────────────────────────────────────────────
video_ids = []
next_page_token = None
while True:
    p = {
        "part": "contentDetails",
        "playlistId": uploads_playlist_id,
        "maxResults": 50,
        "key": API_KEY,
        "pageToken": next_page_token
    }
    r = requests.get(f"{YOUTUBE_API_BASE}/playlistItems", params=p)
    r.raise_for_status()
    d = r.json()
    for item in d.get("items", []):
        video_ids.append(item["contentDetails"]["videoId"])
    next_page_token = d.get("nextPageToken")
    if not next_page_token:
        break

print(f"\nVIDEO IDS:")
print(f"  total = {len(video_ids)}")
print(f"  first 5 = {video_ids[:5]}")

# ─── 4. Video stats ────────────────────────────────────────────────────────────
stats = []
for i in range(0, len(video_ids), 50):
    chunk = video_ids[i:i+50]
    p = {"part": "snippet,statistics,contentDetails", "id": ",".join(chunk), "key": API_KEY}
    r = requests.get(f"{YOUTUBE_API_BASE}/videos", params=p)
    r.raise_for_status()
    stats.extend(r.json().get("items", []))

print(f"\nVIDEO STATS:")
print(f"  total = {len(stats)}")

# ─── 5. Build ytt_api ──────────────────────────────────────────────────────────
cookie_jar = http.cookiejar.MozillaCookieJar('cookies.txt')
if os.path.exists('cookies.txt'):
    print("\n[COOKIES] cookies.txt found. Loading...")
    try:
        cookie_jar.load(ignore_discard=True, ignore_expires=True)
        print("[COOKIES] Loaded successfully.")
    except Exception as e:
        print(f"[COOKIES] Failed to load: {e}")
else:
    print("\n[COOKIES] cookies.txt NOT found. Proceeding without cookies.")

session = requests.Session()
session.cookies = cookie_jar
ytt_api = YouTubeTranscriptApi(http_client=session)

# ─── 6. Transcript loop ────────────────────────────────────────────────────────
transcripts_ok = []
transcripts_failed = []

print(f"\nTRANSCRIPTS:")
print(f"  attempting {len(video_ids)} videos...")

for vid in video_ids:
    try:
        tlist = ytt_api.list(vid)
        fetched = False
        for t in tlist:
            try:
                snippets = t.fetch()
                if snippets:
                    if isinstance(snippets[0], dict):
                        full_text = " ".join(s["text"] for s in snippets)
                    else:
                        full_text = " ".join(s.text for s in snippets)
                    transcripts_ok.append({"video_id": vid, "full_transcript": full_text})
                    fetched = True
                    break
            except Exception as inner_e:
                pass
        if not fetched:
            transcripts_failed.append((vid, "NoUsableTrack", "All tracks failed or empty"))
    except Exception as e:
        transcripts_failed.append((vid, type(e).__name__, str(e)))

print(f"  attempted  = {len(video_ids)}")
print(f"  successful = {len(transcripts_ok)}")
print(f"  failed     = {len(transcripts_failed)}")

# ─── 7. Show sample failures ───────────────────────────────────────────────────
if transcripts_failed:
    print(f"\nFAILURE BREAKDOWN (first 10):")
    for vid, exc_type, msg in transcripts_failed[:10]:
        print(f"  {vid}: [{exc_type}] {msg[:120]}")

# ─── 8. Write to the APP database ─────────────────────────────────────────────
os.makedirs("database", exist_ok=True)
conn = sqlite3.connect(APP_DB_PATH)
cur = conn.cursor()

# Ensure tables exist with the correct schema app.py expects
cur.execute('''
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
cur.execute('''
    CREATE TABLE IF NOT EXISTS captions (
        video_id TEXT PRIMARY KEY,
        full_transcript TEXT,
        FOREIGN KEY(video_id) REFERENCES videos(video_id)
    )
''')
conn.commit()

# Insert videos
video_rows = []
for item in stats:
    video_rows.append((
        item["id"],
        resolved_channel_id,
        item["snippet"]["title"],
        item["snippet"]["publishedAt"],
        int(item["statistics"].get("viewCount", 0)),
        int(item["statistics"].get("likeCount", 0)),
        item["contentDetails"]["duration"]
    ))

cur.executemany(
    "INSERT OR REPLACE INTO videos (video_id, channel_id, title, published_at, view_count, like_count, duration) VALUES (?,?,?,?,?,?,?)",
    video_rows
)

# Insert transcripts
caption_rows = [(t["video_id"], t["full_transcript"]) for t in transcripts_ok]
cur.executemany(
    "INSERT OR REPLACE INTO captions (video_id, full_transcript) VALUES (?,?)",
    caption_rows
)
conn.commit()

# ─── 9. SQLite verification ────────────────────────────────────────────────────
print(f"\nDATABASE: {os.path.abspath(APP_DB_PATH)}")

cur.execute("SELECT COUNT(*) FROM videos")
videos_count = cur.fetchone()[0]

cur.execute("SELECT COUNT(*) FROM captions")
captions_count = cur.fetchone()[0]

cur.execute("""
    SELECT COUNT(*) FROM videos
    WHERE video_id NOT IN (SELECT video_id FROM captions)
""")
videos_no_transcript = cur.fetchone()[0]

print(f"\nSELECT COUNT(*) FROM videos;      --> {videos_count}")
print(f"SELECT COUNT(*) FROM captions;     --> {captions_count}")
print(f"Videos WITHOUT transcripts:        --> {videos_no_transcript}")

print(f"\nSELECT video_id, LENGTH(full_transcript) FROM captions LIMIT 20;")
cur.execute("SELECT video_id, LENGTH(full_transcript) FROM captions LIMIT 20")
for row in cur.fetchall():
    print(f"  {row[0]}  len={row[1]}")

conn.close()

# ─── 10. Summary ──────────────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("FINAL SUMMARY")
print("=" * 60)
print(f"  Videos discovered:              {len(video_ids)}")
print(f"  Video metadata fetched:         {len(stats)}")
print(f"  Transcripts attempted:          {len(video_ids)}")
print(f"  Transcripts successfully fetched: {len(transcripts_ok)}")
print(f"  Transcripts failed:             {len(transcripts_failed)}")
print(f"  Rows in videos table:           {videos_count}")
print(f"  Rows in captions table:         {captions_count}")
print(f"  Videos without transcripts:     {videos_no_transcript}")
print("=" * 60)
