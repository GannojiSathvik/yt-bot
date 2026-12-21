# One-channel data pipeline

**Design decision for v1.** Use Python and PostgreSQL for incremental batch ELT. Accept one YouTube channel through a source-specific importer. Keep the shared processing steps independent of YouTube. This document describes the target. The [README](../README.md) describes today's commands.

The goal is to help a learner study a creator's communication techniques. A useful result shows a technique, its context, and an attributable example. A channel can contain guests, clips, and generated dialogue.

## Follow one video through a run

1. **Discover and check access.** Start a manual run for one channel. Record the source, scope, and whether discovery finished. Use creator-supplied timestamped caption files with permission for analysis and retention. Keep YouTube API metadata in a separate cache with refresh and expiry rules. Public visibility alone does not establish permission. See [YouTube caption access](https://developers.google.com/youtube/v3/docs/captions/download) and [developer policies](https://developers.google.com/youtube/terms/developer-policies).
2. **Extract and load.** Identify the video by provider and external ID. Record each track's language, origin, and stable identity. Save its permitted original payload, capture time, and content fingerprint before cleaning. Preserve cue order, timing, and text. Record failed attempts separately. A timeout cannot replace a valid caption.
3. **Compare revisions.** Compare matching tracks by content, including timing. A new capture time alone should not trigger analysis. A view-count change refreshes metadata only. On a regular full inventory check, revisit old tracks for corrections. A fingerprint cannot detect a change until we receive a fresh copy or a reliable revision signal.
4. **Transform and review.** Validate timing and text. Flag malformed inputs. Derive cleaned passages with references to the original cues. Keep speaker identity separate from whether the speech is original, quoted, or synthetic. Preserve reviewer corrections separately and flag them for review if their source changes. Exclude uncertain attribution from creator-specific counts.
5. **Reuse or recompute.** Record which inputs each operation reads. Reuse a successful output only when its inputs and relevant code, settings, model, prompt, and schema versions match. Recompute affected video results. Rebuild cheap channel summaries from the current accepted results. Reserve whole evaluation videos before learning patterns.
6. **Publish a complete result.** Write replacements under a new revision. Check that expected passages and citations exist. Switch the active revision in one PostgreSQL transaction. If using Chroma, limit searches to the selected channel and active revisions before ranking. Retire obsolete entries after publication. A failed build leaves the previous permitted revision active.
7. **Reconcile and recover.** Compare expected items and outputs with active records after a run and periodically against a complete inventory. Retry missing work. Investigate missing source items before inferring deletion. Apply confirmed withdrawal or expiry promptly to serving, retained inputs, and affected outputs according to source rules. A partial listing alone cannot authorize removal.

## What we store and why

| Logical group | Records | Question it answers |
|---|---|---|
| Original evidence, or Bronze | Source item, track revisions, permitted payloads | What exactly did we receive? |
| Structured data, or Silver | Validated cues, passages, attribution, review decisions | Who said what, where, and with what evidence? |
| Feature results, or Gold | Reviewed examples, aggregate statistics, optional search index | What can a learner study? |
| Run history | Discovery scope, attempts, input revisions, versions, outcomes, active revision | Why was this result produced and can we rebuild it? |

Use one PostgreSQL database for the structured records. These are logical groups. The search index is optional and rebuildable. A future podcast importer can supply the same source and track records. Do not invent timestamps or speakers when a source lacks them.

## What exists today

- [pipeline.py](../pipeline.py) and [storage.py](../storage.py) resume caption collection and keep the latest attempt per video. A full attempt history and revision comparison are proposed.
- [transcript_fetch.py](../transcript_fetch.py) joins caption snippets into text. Legacy text cannot recover exact cue timing. Label it as untimed and check provenance before analysis.
- [extract_style.py](../extract_style.py) caches annotation results. The [pilot](annotation_pilot.md) verifies quotes and holds out videos. Quote matching alone cannot confirm who spoke.
- [ingest.py](../ingest.py) updates matching chunk IDs. It lacks complete removal of stale chunks and a revision switch. [retriever.py](../retriever.py) needs channel and revision scoping.

## Acceptance experiment

Use permitted local fixtures and deterministic substitutes for paid models. Keep one video unchanged, change another's metadata, shorten a third transcript, retime a fourth, confirm removal of a fifth, and add a sixth. Interrupt a run during replacement, resume, then repeat unchanged. Separately simulate a partial source listing.

Compare active videos, passages, timestamps, citations, and summaries with a clean rebuild from the same final inputs. Ignore run IDs and processing times. Require zero obsolete passages, zero repeated expensive operations on the unchanged rerun, and no false removals after a partial listing. A generated imitation must contribute zero authentic examples. This is a proposed test, not a reported result.

Study the reasoning in the [interview notebook](interview.md).

## First implementation milestone

**Working locally.** [The CLI](../import_channel.py) validates all [input files](../caption_input.py) before writing. [PostgreSQL storage](../pg_captions.py) locks one track row during publication and records the result in the [run ledger](../sql/import_runs.sql) in the same transaction. A run covers its declared files only. A failed preflight has no ledger entry. A hard process kill can leave a running entry. A new run safely rechecks each supplied track. The existing SQLite app and its search index remain separate.

The synthetic test covers a failed second track followed by a successful replay. The [discovery command](../discover_channel.py) now publishes YouTube inventories separately in PostgreSQL. See the [checkpoint](RESUME.md) for the next block. Caption-run cleanup, portable exports, and application migration remain future work.

Start with one authorized local channel fixture and a small manifest listing the channel, scope, permissions, video IDs, track IDs, languages, and paths to original timed captions. Mark discovery complete only after processing the full declared inventory. Keep incomplete runs distinguishable from confirmed removals.

Accept the first block when it rejects a mismatched channel, preserves previous items after an interrupted listing, and creates no duplicate records on replay. Verify that a corrected cue under the same track ID creates a new revision. Export and restore a permitted snapshot in an empty workspace and compare ordered cue text, times, IDs, and revision links before relying on it for reuse.

## Storage decision and rollout

PostgreSQL is the v1 target, beginning locally. Existing application commands still use SQLite. Preserve that dataset as a migration input. Do not assign invented timestamps to legacy rows. Move reads and writes behind one storage interface and check record counts and source fidelity before switching the application.

The [PostgreSQL prototype](../sql/caption_revisions.sql) separates a stable track, its original file revisions, and ordered cues. Keep small original caption files as bytes in PostgreSQL for one coherent backup. A changed file creates a candidate revision, even for formatting changes. Later, compare normalized cue inputs before paying for repeated analysis. A raw fingerprint alone cannot establish which version is newest.

Publish only after validating the complete track. Update the active revision only if the previous value still matches the one the job started with. If another job published first, reload and reconcile. A foreign key prevents pointing to another track's revision. The CLI checks file structure and a nonempty permission reference. The operator must confirm authorization and source freshness. A filtered view does not enforce user authorization.

Run `python3 scripts/check_postgres.py` with PostgreSQL 16 tools on PATH. The [test](../scripts/check_postgres.py) uses a disposable cluster, synthetic bytes and JSON files. It checks parsing and database behavior. Live downloads, migration, Chroma, and production throughput remain untested.

Build in order. The local file importer and run ledger are connected. Next check coverage against independently supplied captions before implementing reusable transformations and per-video backfills. Then add reviewed examples, channel summaries and portable exports. Test interruption and replay at each step. Keep Chroma rebuildable and separate. Defer large media storage and distributed scheduling until needed.

## Engineering references

- [OpenAI on scaling PostgreSQL](https://openai.com/index/scaling-postgresql/) describes reducing writes and moving some workloads elsewhere. Here, identical caption imports should reuse existing revisions.
- [Meta on lineage](https://engineering.fb.com/2025/01/22/security/how-meta-discovers-data-flows-via-lineage-at-scale/) traces inputs and outputs across systems. Here, link every example to its cues, source revision, and processing version.
- [OpenAI Whisper, section 2.1](https://cdn.openai.com/papers/whisper.pdf) describes transcript quality filters. Keep questionable passages out of creator claims until reviewed.
- [Dagster on backfills](https://dagster.io/docs/guides/build/partitions-and-backfills/backfilling-data) explains rerunning historical partitions. Start with one video as the unit of work and recompute dependent channel totals. No scheduler dependency is required.
