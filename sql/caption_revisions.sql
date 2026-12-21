-- PostgreSQL storage contract for one permitted caption track per track key.
CREATE TABLE caption_track (
    track_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    provider text NOT NULL,
    channel_id text NOT NULL,
    video_id text NOT NULL,
    track_key text NOT NULL,
    language text NOT NULL,
    permission_ref text NOT NULL CHECK (btrim(permission_ref) <> ''),
    active_revision bigint,
    UNIQUE (provider, channel_id, video_id, track_key)
);

CREATE TABLE caption_revision (
    track_id bigint NOT NULL REFERENCES caption_track,
    revision_id bigint GENERATED ALWAYS AS IDENTITY,
    captured_at timestamptz NOT NULL DEFAULT now(),
    original bytea NOT NULL CHECK (octet_length(original) > 0),
    fingerprint bytea GENERATED ALWAYS AS (sha256(original)) STORED,
    PRIMARY KEY (track_id, revision_id),
    UNIQUE (track_id, fingerprint)
);

ALTER TABLE caption_track ADD FOREIGN KEY (track_id, active_revision)
    REFERENCES caption_revision (track_id, revision_id);

CREATE TABLE caption_cue (
    track_id bigint NOT NULL,
    revision_id bigint NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    start_ms bigint NOT NULL CHECK (start_ms >= 0),
    end_ms bigint NOT NULL CHECK (end_ms > start_ms),
    body text NOT NULL CHECK (btrim(body) <> ''),
    PRIMARY KEY (track_id, revision_id, ordinal),
    FOREIGN KEY (track_id, revision_id) REFERENCES caption_revision
);

CREATE VIEW active_cue AS
SELECT t.provider, t.channel_id, t.video_id, t.track_key, c.*
FROM caption_track t JOIN caption_cue c
ON (t.track_id, t.active_revision) = (c.track_id, c.revision_id);
