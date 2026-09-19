# Salvaged from the deleted `backend/` (2026-09-19)

The agent-generated `backend/` package was deleted: 1,690 lines, never executed,
four unconditional crashes, built to serve an Open WebUI integration we dropped.
These three ideas from it were worth keeping.

## 1. Resumable embedding status

Track per-chunk embedding state so a crashed run resumes instead of restarting.
`ingest.py` has no equivalent — a failure means re-embedding everything.

```sql
CREATE TABLE IF NOT EXISTS chunks (
    id               TEXT PRIMARY KEY,
    video_id         TEXT,
    channel_id       TEXT,
    start_timestamp  REAL,
    end_timestamp    REAL,
    text             TEXT,
    metadata         JSON,
    embedding_status TEXT DEFAULT 'pending'
    -- pending | processing | completed | failed
);
```

Apply the same idea to transcript fetching — see the 846-empty-captions bug,
where failure was silently stored as an empty string.

## 2. Channel filter on retrieval

`retriever.py` searches the whole Chroma collection across all channels.
With 4 creators in one store that returns the wrong creator's words.

```python
where_filter = {}
if channel_id:
    where_filter = {"channel_id": {"$eq": channel_id}}

kwargs = {
    "query_embeddings": [query_embedding],
    "n_results": top_k,
    "include": ["documents", "metadatas", "distances"],
}
if where_filter:
    kwargs["where"] = where_filter
```

## 3. Profile parsing: JSON + validation, not regex-scraping

`persona_extractor.py` regex-scrapes a markdown block. Ask for JSON, strip any
code fence, fall back to the first `{...}`, then validate with a Pydantic model
so a malformed profile fails loudly instead of silently producing a broken persona.

```python
fence_match = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", text)
if fence_match:
    text = fence_match.group(1).strip()
try:
    data = json.loads(text)
except json.JSONDecodeError:
    obj_match = re.search(r"\{[\s\S]+\}", text)
    if not obj_match:
        raise ValueError(f"Could not parse JSON from LLM response:\n{raw[:500]}")
    data = json.loads(obj_match.group(0))
return CreatorProfileData(**data)
```

Note: `prompts/creator_profile.txt` contains literal `{` `}` in its JSON example.
Using `str.format()` on it raises KeyError. Escape as `{{` `}}` or use `.replace()`.
