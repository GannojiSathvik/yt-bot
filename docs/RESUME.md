# Resume yt-bot · 22 December 2026

**Last completed block: YouTube inventory discovery into PostgreSQL.** Start here, then read [the target design](pipeline.md), [interview notes](interview.md), and [agent instructions](../AGENTS.md).

The first channel is for learning communication techniques from attributable examples. Use PostgreSQL for new work. The SQLite app, original private data, and Chroma index remain separate. No migration or background job has run.

## Saved implementation

- [Discovery CLI](../discover_channel.py) resolves a channel, follows the uploads playlist, and publishes a complete inventory. [API client](../youtube_api.py) validates pages, scopes IDs, and retries transient failures. [Schema](../sql/youtube_discovery.sql) separates temporary API data from supplied captions.
- [Local importer](../import_channel.py) accepts authorized timed JSON tracks, preserves bytes, and commits each track separately. A discovery refresh never fetches captions and never withdraws existing permissions.
- [Integration tests](../scripts/discovery_checks.py) simulate multiple pages, missing metadata, a failed second page, recovery, overlapping scans, and expiry. A successful inventory is a complete traversal of available pages. It cannot prove that omitted videos were deleted.

## Verified

43 offline tests and Ruff passed. PostgreSQL 16.11 passed the disposable integration and dump/restore checks. One live check used the smallest existing SQLite channel by saved video count. It listed 15 uploads, received metadata for all 15, and verified the published count. The temporary cluster was removed. No persistent live inventory, credentials, or transcripts were saved in these notes.

From the repo root with PostgreSQL 16 binaries on PATH, rerun the offline checks below.

```sh
.venv/bin/python -B -m unittest discover -s tests
.venv/bin/python scripts/check_postgres.py
```

Use the [README](../README.md) for persistent setup. To repeat the optional live test use `.venv/bin/python scripts/check_postgres.py --live-channel @handle` with a real channel and configured key. This consumes API quota.

## Next block: match authorized captions to the inventory

Start with a read-only coverage report for a selected channel. Compare video IDs in the latest successful inventory with active permitted tracks. Show missing tracks, available tracks by language, unavailable metadata, and supplied files absent from the current listing separately. Treat missing or expired discovery as unknown coverage. Do not delete captions or infer permission from public availability. Use synthetic fixtures first. Keep API metadata separate from creator analysis.

Acceptance checks: a second channel cannot change the first report, an interrupted refresh preserves the last successful result, two languages do not double-count a video, and a missing video never removes a track. Discuss the next block with the user before moving into feature extraction.
