# Evidence-first style extraction pilot

This pilot turns existing SQLite transcripts into reviewable observations using
Claude. It does not generate impersonation prompts or replace the existing Q&A
CLI. It needs neither Ollama nor embeddings. No database migration is required.

## Run it

Install the project's requirements, then list the available channel IDs:

```bash
python3 extract_style.py --list-channels
python3 extract_style.py --channel-id YOUR_CHANNEL_ID
```

The default is an **offline dry run**: 20 videos, including four held out, with a
preview of the next five passages. It writes to ignored `extraction_runs/` and
never modifies the source database. You must have at least 20 nonempty transcripts,
or explicitly lower `--videos` and `--holdout`.

Before live extraction, set `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` in `.env`.
Use an exact model ID supporting structured outputs from your Anthropic account.
Do not paste credentials into chat, source code, or command arguments.

```bash
python3 extract_style.py --channel-id YOUR_CHANNEL_ID --execute --max-calls 5
```

`--execute` sends transcript passages and neighboring context to Anthropic and
incurs API charges. The limit is five requests, not five dollars. Each request
permits up to 3,000 output tokens by default. Usage is recorded, including rejected
responses; actual charges depend on your model's current rates. Network failures
may incur usage that cannot be recorded if no response arrives. No automatic
retry is made after an uncertain paid request.

Repeat the same command to resume with the next uncached passages. Successful
annotations are cached by source content, model, rubric, schema, and pipeline
version. Changing the sample reuses unchanged annotations; changing the rubric or
model invalidates the affected cache. Run only one extraction process at a time
per output directory. Keep `.env`, raw responses, and transcript artifacts private.

## What gets extracted

The canonical rubric is `prompts/annotate_passage.txt`. The executable schema is
`annotation_schema.py`; each plan also exports `annotation.schema.json`.

Each observation records a fixed feature label, a specific description, an exact
quote, speaker attribution, context, confidence, and uncertainty. Opinions also
require a topic and explicitly expressed position. Missing evidence produces an
empty observation list; the model must not fill a quota.

The schema covers lexical choices, register shifts, repetition, audience address,
questions, objections, disclosure, openings/transitions/closings, callbacks,
argument structure, uncertainty, humor, and expressed opinions. It deliberately
does not infer personality traits, private beliefs, future opinions, or behaviors
the creator supposedly never exhibits.

Quotes must occur exactly once in the target passage. Python computes character
offsets in the original transcript. Timestamps remain null: the current captions
table has no segment timing. A quote can be mechanically verified while its
interpretation or attribution is wrong; human review remains necessary.

## Sampling and boundaries

The pilot alternates recent and popular videos and removes duplicates. It then
uses a deterministic hash ordering to reserve entire videos for evaluation.
Held-out transcripts are excluded from API calls, statistics, and pack assembly.
This is a video-level holdout, **not a topic-level generalization test**.

Every run's manifest identifies the exact split and transcript fingerprints.
Changed source data can produce a new manifest; retain the previous manifest for
comparisons. This is not yet an annotation interface for production-mode tagging.
Review the sample for languages, mixed speakers, video formats, and date coverage.

Target passages contain approximately 450 words, not a guaranteed token count.
Splitting prefers punctuation near a boundary when available; 500 characters of
neighboring context are included on each side. Targets do not overlap. A short run
visits multiple videos, with beginning/middle/end passages prioritized on later
rounds. Arguments split across targets may require manual review or a larger
`--words` value.

## Artifacts and interpretation

| File | Meaning |
| --- | --- |
| `manifest.json` | Model, source split, versions, and expected passage count |
| `next_passages.json` | The next bounded batch as planned before this run |
| `annotation.schema.json` | Exact response contract |
| `style_statistics.json` | Extraction-split word/pronoun counts and repeated phrase candidates |
| `annotations.json` | All successful responses in the current extraction split |
| `persona_pack_candidates.json` | Evidence counts, exemplar candidates, and separate opinion candidates |
| `usage.jsonl` | API usage for responses received during this run series |
| `rejected/` | Invalid/incomplete responses and rejection reasons |

`annotation_cache/` is shared across run manifests. Rejected responses are not
accepted into the cache or pack. A rerun can retry them. Stop and refine the rubric
if rejection repeats, rather than paying for a large failing run.

All pack entries are **unreviewed candidates**. Only creator-attributed,
non-sponsor, high/medium-confidence observations enter the candidate pack. Other
observations remain available in the raw annotation artifact. Features are counted
across distinct videos, never interpreted as a personality probability. Statistics
include all speakers; phrase frequency without a comparison corpus does not prove
that a phrase is distinctive. No polished persona summary is generated yet.

## Evaluation gate before scaling

1. Review the first 30–50 observations against full video context. Record quote
   accuracy, attribution errors, interpretation errors, and missing uncertainty.
2. Have a human label a small held-out sample independently. Assess omissions as
   well as correctness; an extractor that finds nothing can otherwise look perfect.
3. Compare against the legacy six-field extractor on the same training videos
   using the same Claude model for a fair method comparison. The legacy script
   currently uses Ollama; that comparison harness is a separate next step.
4. Keep held-out videos out of exemplars and prompt tuning. A later topic-held-out
   evaluation is needed before claiming generalization to new topics.
5. Inspect cost and rejection rate, refine the rubric, then expand the corpus.

Suggested first gate: every accepted quote resolves exactly, no known speaker
misattribution in manually approved examples, and every claimed recurring pattern
has support from multiple videos. Do not claim an overall fidelity percentage.

Run offline regression tests with:

```bash
python3 -m unittest discover -s tests -v
```

API implementation reference: [Anthropic structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs).
