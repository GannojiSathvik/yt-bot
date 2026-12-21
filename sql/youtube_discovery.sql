-- Public API metadata is a refreshable cache, separate from supplied captions.
CREATE TABLE youtube_discovery (
    run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    channel_id text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running','complete','failed')),
    listed integer,
    available integer,
    CHECK ((status = 'running') = (finished_at IS NULL)),
    CHECK (status <> 'complete' OR
        (listed IS NOT NULL AND available IS NOT NULL AND listed >= available AND available >= 0))
);
CREATE INDEX youtube_latest ON youtube_discovery(channel_id,run_id DESC)
    WHERE status='complete';

CREATE TABLE youtube_video_cache (
    run_id bigint NOT NULL REFERENCES youtube_discovery ON DELETE CASCADE,
    video_id text NOT NULL,
    title text,
    published_at timestamptz,
    duration text,
    view_count bigint,
    like_count bigint,
    PRIMARY KEY(run_id,video_id)
);

CREATE VIEW youtube_inventory AS
SELECT d.channel_id, d.started_at AS fetched_at, v.*
FROM (
    SELECT DISTINCT ON (channel_id) channel_id, run_id, started_at
    FROM youtube_discovery
    WHERE status='complete' AND started_at > now() - interval '720 hours'
    ORDER BY channel_id,run_id DESC
) d JOIN youtube_video_cache v USING (run_id);
