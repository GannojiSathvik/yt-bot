CREATE TABLE caption_import (
    run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    channel_id text NOT NULL,
    expected_tracks integer NOT NULL CHECK (expected_tracks > 0),
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running','complete','failed')),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CHECK ((status = 'running') = (finished_at IS NULL))
);

CREATE TABLE caption_import_item (
    run_id bigint NOT NULL REFERENCES caption_import,
    track_id bigint NOT NULL,
    revision_id bigint NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('new','changed','unchanged')),
    PRIMARY KEY (run_id, track_id),
    FOREIGN KEY (track_id, revision_id) REFERENCES caption_revision
);
