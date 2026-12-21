# yt-bot

Collect YouTube transcripts in SQLite, ask questions about indexed videos, or
study a creator’s speaking style using quotes from their transcripts. The project
is in development. Collection, Q&A and style analysis run separately.

## Import one channel into PostgreSQL

The [PostgreSQL importer](import_channel.py) runs separately from the SQLite app. It reads permitted, timestamped JSON files. To run a synthetic demo in a temporary database with PostgreSQL 16 tools on your PATH and project dependencies installed, use `python3 scripts/check_postgres.py`. This test starts and stops its own database.

For a persistent local demo, use a running PostgreSQL server and a role with database creation privileges. Run the setup once in a fresh database.

```sh
createdb yt_bot_pilot
export PGDATABASE=yt_bot_pilot
psql -X -v ON_ERROR_STOP=1 -1 -f sql/caption_revisions.sql -f sql/import_runs.sql
```

Activate your project environment. With PGDATABASE still set, run the same import twice.

```sh
python3 import_channel.py --channel demo examples/channel/manifest.json
python3 import_channel.py --channel demo examples/channel/manifest.json
psql -X -c "SELECT video_id,start_ms,end_ms,body FROM active_cue ORDER BY video_id,ordinal"
```

Expect one new track, then one unchanged track. Copy the [sample manifest](examples/channel/manifest.json) and [timed cues](examples/channel/lesson.json) together to a private folder for your own authorized inputs. Replace the synthetic permission reference with a reference to the actual permission. The importer records it without verifying the grant. Use relative paths within the manifest directory. Times are integer milliseconds.

Each track commits independently. A failed run can leave earlier tracks published. Rerun the corrected manifest to reuse them. Only import trusted current files. Importing earlier bytes restores that older revision. Omission never removes a track. See [pipeline status](docs/pipeline.md).

## Discover a channel in PostgreSQL

See [the resume checkpoint](docs/RESUME.md). With PGDATABASE set as above, install the discovery schema once. This also works without the caption tables. Set YOUTUBE_API_KEY in the environment or the project .env file. Replace @handle with the channel handle or ID.

```sh
psql -X -v ON_ERROR_STOP=1 -1 -f sql/youtube_discovery.sql
python3 discover_channel.py --channel @handle
psql -X -c "SELECT channel_id,video_id,title FROM youtube_inventory ORDER BY channel_id,video_id"
```

Rerun the Python command to refresh. A retry starts from page one. A missing title means the playlist listed an ID but no metadata came back. Only a successful scan replaces the channel's previous listing. The command leaves caption tracks, SQLite, and Chroma alone.

The view hides metadata after 720 hours. Discovery purges expired records at startup. For persistent installations run `python3 discover_channel.py --purge-expired` regularly even when no scans run. No scheduler is installed. Keep cache data out of long-lived backups.

## Start collecting videos

Use Python 3.11 or later. Run these commands from the project root.

```bash
python3 -m venv .venv
source .venv/bin/activate
make dev
cp -n .env.example .env
```

Set `YOUTUBE_API_KEY` in `.env` to a YouTube Data API v3 key. Run `make start`
and enter a channel ID or handle in Streamlit. The app saves video metadata and
nonempty transcripts in `database/youtube_data.db`. Collection works without
Ollama or an Anthropic key.

| Task | Command |
| --- | --- |
| Check local caption coverage by channel | `python3 diagnose_pipeline.py` |
| Check one video on YouTube without saving it | `python3 diagnose_pipeline.py --video VIDEO_ID` |
| Retry up to ten missing or blank captions | `python3 recover_transcripts.py --channel CHANNEL_ID --limit 10` |

### How a channel sync works

1. `youtube_api.py` resolves the handle, deduplicates playlist pages and fetches
   video metadata in batches of 50.
2. `pipeline.py` saves the metadata and selects accessible videos with outstanding
   captions. Rerunning a channel refreshes metadata and skips saved transcripts.
3. `transcript_fetch.py` tries available tracks and retries temporary failures.
   `storage.py` commits each result before the next download. The first run adds
   a `transcript_attempts` table alongside existing videos and captions.

| Diagnostic | Next run |
| --- | --- |
| Nonempty transcript | Keep the existing text |
| Pending, including older blank rows without a recorded outcome | Try first |
| Retryable failure, including a network timeout or block | Retry after pending videos |
| Unavailable, including disabled or restricted tracks | Skip unless recovery uses `--include-unavailable` |

After three consecutive retryable failures, the run pauses. Wait before
rerunning the same command or syncing the channel again. The recovery command
returns exit code 1 if it encountered retryable failures. Run one sync or
recovery process at a time to avoid duplicate requests.

## Ask questions locally

Start [Ollama](https://ollama.com), set `CHAT_MODEL` to an installed chat model
and select an embedding model in `.env`. Exported variables take precedence.

```bash
make pull-models       # download the configured embedding model
python3 ingest.py      # index SQLite transcripts in chroma_db/
python3 main.py        # ask questions and see source videos
```

Run indexing again after collecting more videos. Retrieval currently searches
all indexed channels. Indexing updates matching chunk IDs but leaves obsolete
chunks when transcripts shrink or disappear. Use a fresh index if the embedding
model changes or old chunks would affect your answers.

## Analyze speaking style

The [annotation pilot](docs/annotation_pilot.md) samples one channel, sets aside
evaluation videos and checks quotes against the source text. Start offline.

```bash
python3 extract_style.py --list-channels
python3 extract_style.py --channel-id CHANNEL_ID
```

The default sample needs 20 usable transcripts. Only `--execute` sends passages
to Anthropic and may incur charges. Review the generated evidence before using
it. The older `persona_extractor.py` remains available for comparison. Its
generated prompt expects an external `search_transcripts` tool.

## Development

| Area | Files |
| --- | --- |
| Ingestion UI and workflow | `app.py`, `pipeline.py` |
| YouTube metadata and captions | `youtube_api.py`, `transcript_fetch.py` |
| Shared settings and SQLite storage | `config.py`, `storage.py` |
| Indexing, retrieval and answers | `ingest.py`, `retriever.py`, `rag.py`, `main.py` |
| Style analysis | `extract_style.py`, `annotation_schema.py`, `prompts/` |
| Tests and design notes | `tests/`, [backend notes](docs/backend_notes.md) |

Use `make install` for runtime dependencies alone. For development, `make dev`
also installs Ruff. Run `make format` to sort imports and format Python files,
then `make check` to check formatting, lint and run offline tests. Use
`make test` for tests alone.

Keep `.env`, optional `cookies.txt`, local databases and generated analysis
artifacts private. Git ignores their default locations.
