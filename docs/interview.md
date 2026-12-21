# yt-bot interview notebook

Start with reconciliation. It answers a question interviewers can ask about almost any system that keeps a local copy of changing data. The [pipeline design](pipeline.md) shows where each idea fits.

**How to describe your work.** Say “I implemented” for code you can demonstrate, “I designed” for a plan, and “I verified” only when you can explain the test and its result.

## 1. Reconciliation

**Partly implemented.** [Channel sync](../pipeline.py) checks for outstanding captions. Checking saved captions for edits and removing obsolete search passages are design goals.

Imagine you have a copy of a channel's captions on your laptop. Yesterday you saved videos A, B, and C. Today the creator gives you a corrected copy of B and adds D. Your program checks only for new video IDs. It adds D and announces success. You now have every video ID and still have the wrong data for B.

**Reconciliation means comparing what should be there with what is actually there and fixing the differences.** The first question is which source you can trust for each comparison.

| Video | Latest complete, authorized input | Local copy | Decision |
|---|---|---|---|
| A | Original captions | Same captions | Reuse |
| B | Corrected captions | Old captions | Replace affected results |
| C | Original captions | Same captions | Reuse |
| D | New captions | Missing | Import |

A Python way to think about it is to store a dictionary on each side. The key is the video ID in this one-track example. The value is a fingerprint of its captions. Real videos can have several tracks, so include the track identity too.

```python
expected = {"A": "a1", "B": "b2", "C": "c1", "D": "d1"}
local = {"A": "a1", "B": "b1", "C": "c1"}

new = expected.keys() - local.keys()                 # D
shared = expected.keys() & local.keys()              # A, B, C
changed = {v for v in shared if expected[v] != local[v]}  # B
investigate = local.keys() - expected.keys()         # empty
```

**Why compare both ways?** If C disappears from a response, the creator may have removed it, or our download may have stopped after the first page. Check whether the inventory is complete and confirm the removal. A timeout alone should never delete a good record.

**The same problem appears inside search.** A chunk is a short passage of a transcript. Suppose an old transcript produced passage IDs 0 through 9. The corrected transcript produces 0 through 5. An upsert inserts a missing ID or updates an existing one. It never receives IDs 6 through 9, so those four old passages survive. Compare all active IDs with the expected set and retire the extras. A small in-memory example using the project's chunker demonstrated this mismatch. The live index was not tested.

**How to prove it.** Shorten B, interrupt the update, and resume. Search for a phrase found only in the deleted ending. It should disappear once the new revision becomes active. Compare against rebuilding from scratch.

**Spoken answer**

> My sync can resume missing downloads, but an old video can get corrected without changing its ID. I designed a reconciliation step that checks saved revisions against the latest permitted inputs and checks search passages against the current transcript. That catches missed edits and stale results.

**Follow-up. Is reconciliation the same as retrying?** A retry repeats an operation that failed. Reconciliation also finds mistakes when every previous operation reported success.

## 2. ELT and the cost of losing information

**Proposed for caption ingestion.** [The current fetcher](../transcript_fetch.py) combines snippets before saving them.

ELT means extract, load, transform. Extract the caption track, load a permitted original copy into storage, then transform it into cleaned text. ETL performs the transformation before loading into the target. Either approach can preserve originals if designed to do so.

Imagine “Wait” starts at 10 seconds and lasts one second. “Okay” starts at 15 seconds. After joining them into “Wait Okay”, you cannot recover the four-second caption gap. Even the original timing alone cannot prove the speaker was silent. Captions can omit sounds.

**Tradeoff and test.** Raw copies take storage and require retention controls. Process the same saved track with two cleaners. Both results should link back to the original times without another download.

**Spoken answer**

> I chose ELT because our analysis rules are still changing. Saving permitted timestamped captions first lets me try another cleaning algorithm and verify the result against the same evidence.

**Follow-up. Can you recover everything later?** No. Text alone cannot recreate voice tone or facial expressions.

## 3. Incremental processing and selective rebuilds

**Partly implemented.** [Channel sync](../pipeline.py) skips successful captions. [Indexing](../ingest.py) still processes all usable transcripts.

Batch processing handles a finite set at once. Incremental processing chooses which work to repeat. A batch can be incremental. If five videos arrive after 1,000 were processed, the next batch can analyse just those five when the previous inputs and rules are unchanged.

**Why keep a full rebuild?** A new cleaning rule may affect all 1,005 videos. For a cheap channel summary, adding up current per-video counts again can be simpler than undoing old contributions. Test by comparing the incremental result with a clean rebuild using the same fixed inputs.

**Spoken answer**

> I use incremental collection to avoid repeated downloads. My design also reuses expensive analysis for unchanged videos and recalculates inexpensive channel totals from current results. A complete rebuild gives me a way to check correctness.

**Follow-up. How does this differ from reconciliation?** Reconciliation finds differences. Incremental processing limits work to what those differences affect.

## 4. Idempotency and crash recovery

**Partly implemented.** [Storage](../storage.py) commits a video's caption and latest attempt together. The proposed search revision switch is separate.

An operation is idempotent if repeating it leaves the intended result unchanged. Imagine a laptop shuts down after saving video B but before showing “success”. On restart, checking the saved video ID lets the program reuse B. Blindly appending B again would count it twice.

A transaction groups related database changes so they succeed or fail together. A SQLite transaction cannot undo a separate write to Chroma. Prepare a complete replacement first, then switch which revision readers can see. Test a crash immediately before and after that switch.

**Spoken answer**

> I save progress per video so an interruption doesn't force a full restart. The important check is whether a second run leaves the same active dataset, even if the first run stopped halfway.

**Follow-up. Does that guarantee one paid API call?** No. A request can succeed remotely before its response is saved. Record uncertain outcomes and check provider support before retrying paid work.

## 5. Fingerprints, caching, and lineage

**Implemented in the [annotation pilot](../extract_style.py) in part.** Applying this across the entire pipeline is proposed.

A fingerprint is a compact value computed from content. A cache stores a result for reuse. Lineage records which source and processing steps produced it. They answer different questions. Did the input change? Can we reuse the output? Where did this claim come from?

If words stay identical but a timestamp moves, a word count can be reused. A timestamped citation must change. If the analysis prompt changes, the same words can produce a different annotation. Include the inputs each step actually depends on in its cache key. Test by editing one dependency at a time and checking which results change.

**Spoken answer**

> The annotation pilot fingerprints its inputs and records the model and processing versions. This lets me explain why a result was reused and trace a claim to the passage that produced it.

**Follow-up. Can a fingerprint tell you a remote video changed?** Only after you obtain updated content or a reliable change signal. A local fingerprint alone cannot observe the remote source.

## 6. Evidence quality and speaker attribution

**Partly implemented.** [Quote validation](../annotation_schema.py) checks that a quote occurs exactly once in the target passage. Speaker identity still needs independent evidence.

A guest, a narrator, and a synthetic imitation can appear on one channel. A perfect transcript can still teach the wrong lesson if you attribute every sentence to the creator. Store who spoke separately from whether the words were original, quoted, or generated.

In the reference video, the generated segment around 16:45 to 17:53 is a test case. A reviewer should mark its boundaries. It should contribute zero authentic creator examples. Also test genuine narration so a filter that rejects everything cannot pass.

**Spoken answer**

> I separate quote verification from speaker verification. Finding the exact words proves they appear in a passage. To teach a creator's technique, I also need evidence that the creator used it in that context.

**Follow-up. How would you evaluate the filter?** Hand-label examples first. Precision asks what fraction of accepted examples are genuine. Recall asks what fraction of all genuine examples the filter kept.

## 7. SQLite or PostgreSQL for a reusable dataset?

**Current implementation.** [Channel sync](../pipeline.py) saves one caption result at a time in SQLite. [Storage](../storage.py) uses SQLite-specific queries. The UI, indexing, recovery, and profile scripts also open SQLite directly. PostgreSQL is the chosen v1 target. The [new file importer](../import_channel.py) uses PostgreSQL. The existing application migration is pending.

**What is a writer?** A writer is a connection changing stored data. Two workers can parse different videos at the same time and send their results to one writer. The number of workers doing calculations and the number of simultaneous database writes are different design choices.

Imagine one connection saves captions for A and leaves its transaction open. A second connection tries to save B. SQLite allows one writer per database file at a time. In a temporary two-connection test with zero wait time, the second insert returned `database is locked`. After the first connection committed, the retry succeeded and both rows were present. With a wait timeout, a short conflict can resolve before an error occurs. Keep network calls outside write transactions.

PostgreSQL runs as a server. Independent transactions can update different rows concurrently. Updates to the same row may still wait. A server also needs connection configuration, credentials, and operational care. The SQLite experiment demonstrates contention. It does not measure either database's throughput.

**What would make the dataset reusable?** Save permitted original cues, stable track IDs, revisions, and the processing versions. Export a versioned snapshot with a manifest listing its contents and source revisions. Restore it in an empty workspace and compare cue order, timestamps, and source links. The PostgreSQL 16.11 prototype passed a database dump and restore with synthetic records. A portable dataset export still needs its own round-trip test. Changing the database engine cannot restore discarded timestamps.

**Spoken answer**

> Our existing prototype writes sequentially to SQLite. I chose PostgreSQL for v1 so ingestion and review can write independently. I still need to handle conflicts when two jobs edit the same track. To keep the dataset reusable, I designed the pipeline around original captions, stable IDs, and versioned exports.

**Follow-up. Would a million rows force a migration?** Row count alone cannot answer that. Test representative queries and concurrent writes. Look for lock waits, missed processing deadlines, and the need for access from multiple machines.

Further reading includes [SQLite's guidance on choosing a database](https://www.sqlite.org/whentouse.html) and [PostgreSQL's concurrency model](https://www.postgresql.org/docs/current/mvcc-intro.html).

## 8. Optimistic concurrency control

**Verified in the prototype.** The sequential stale update and rollback checks passed on PostgreSQL 16.11. Simultaneous worker execution remains untested. Imagine two workers read revision 1. Worker B finishes first and publishes revision 3. Worker A finishes later with revision 2. A plain update would replace B's work even though A never saw it.

Add the expected old value to the update, as in the [PostgreSQL check](../scripts/check_postgres.py).

```sql
UPDATE caption_track SET active_revision = 2
WHERE track_id = 1 AND active_revision = 1
RETURNING track_id;
```

If no row comes back, reload the current state before deciding whether to retry. For the first publication, check for a null pointer. The revision number identifies a stored version. It does not prove the source is newer. When conflicts are frequent, retries cost work. Avoid holding a transaction open during model calls.

**Spoken answer**

> I keep the previous caption revision visible while processing a correction. At publication I check that the active revision is still the one I started from. If another job changed it, I recheck the source instead of overwriting the newer work.

**Follow-up. How would you test it?** Publish a replacement, then replay the earlier update with the original expected revision. It should update zero rows. A separate rollback test should leave the old cues visible.

## 9. Backfills

**Planned.** A backfill runs a processing step over historical data. If a bug assigned guest quotes to the creator, identify affected video revisions, rerun attribution with the corrected rule, and recompute channel totals. Keep the original cues. A changed rule can require a backfill even when reconciliation finds no source changes.

**Spoken answer**

> I designed the video as the unit of reprocessing. When an attribution rule changes, I can rebuild affected observations and trace them back to the same source without collecting the channel again.

**Follow-up. What if you cannot identify all affected records?** Recompute the entire affected stage. Compare the active results against a clean rebuild on fixed inputs and verify that reviewed corrections survive.

## 10. Per-track transactions and fault injection

**Implemented and tested.** A run contains videos A and B. A commits, then a database constraint rejects a cue in B. A whole-run transaction would undo both videos. [Our writer](../pg_captions.py) commits each track separately. The new revision, its cues, the active pointer, and the run item either all succeed together or all roll back. Readers can see a mix of revisions across the channel until the run finishes.

The writer locks the track with `SELECT FOR UPDATE` while it decides what to publish. This is pessimistic locking. Another cooperating writer for that track must wait. The optimistic example in section 8 instead checks for a conflict at publication. Neither strategy can identify a stale source file by itself.

**How we tested it.** [The integration checks](../scripts/import_checks.py) deliberately added a rejecting constraint in a temporary database. This technique is called fault injection. A survived. B retained the previous captions. After removing the constraint, retrying reported A unchanged and B changed. The test exercises rollback and replay. It does not simulate a machine losing power.

**Spoken answer**

> I picked a caption track as the transaction boundary so a late failure preserves earlier work. I forced a failure while writing the second track and checked the actual database. Retrying reused the first track and published the corrected second one.

**Follow-up. What if readers need a consistent snapshot of the entire channel?** Stage all track revisions under one release ID and switch the channel's active release once every track passes. That adds storage and delays publication.

## 11. Atomic snapshot publication

**Implemented and verified.** Imagine the previous scan found 80 uploads. A refresh receives 50 IDs and then the next page times out. Replacing the list after page one would make 30 videos appear to vanish.

[Discovery](../discover_channel.py) keeps the previous listing available while it fetches the new one. A PostgreSQL advisory lock lets cooperating processes reserve one channel without keeping a write transaction open during network calls. When all pages and metadata batches succeed, one transaction publishes the new inventory and retires the old cache. An unavailable metadata row keeps its video ID with a null title. A failed page leaves the entire previous inventory intact.

**Tradeoff.** The command holds one channel's results in memory and retries from the beginning. This keeps publication straightforward. Very large channels could use a staging table with resumable pages.

**Spoken answer**

> I publish a channel inventory only after the last page succeeds. I simulated an interruption on page two and checked that PostgreSQL still returned the previous list. On retry the corrected list became visible together.

**Follow-up. Why lock if publication is atomic?** Atomicity prevents readers from seeing half an update. The lock prevents two overlapping refreshes from finishing in reverse order and publishing an older response last. The [test](../scripts/discovery_checks.py) holds the lock on a second connection and checks that the competing scan fails.
