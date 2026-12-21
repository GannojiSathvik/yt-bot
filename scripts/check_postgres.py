"""Exercise the caption schema in a disposable, socket-only local PostgreSQL cluster."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from import_checks import check_import

SCHEMA = Path(__file__).resolve().parents[1] / "sql" / "caption_revisions.sql"


def check(folder, live_channel=None):
    sys.path.insert(0, str(SCHEMA.parents[1]))
    from discovery_checks import check_discovery

    data = folder + "/data"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(PGHOST=folder, PGDATABASE="postgres", PGUSER="pilot")

    def run(*args):
        subprocess.run(args, env=env, check=True, stdout=subprocess.DEVNULL)

    def sql(statement):
        return subprocess.check_output(
            ["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-c", statement],
            env=env,
            text=True,
        ).strip()

    run(
        "initdb",
        "-D",
        data,
        "-U",
        "pilot",
        "--auth-local=trust",
        "--auth-host=reject",
        "--no-locale",
        "--encoding=UTF8",
    )
    run(
        "pg_ctl",
        "-D",
        data,
        "-l",
        folder + "/server.log",
        "-o",
        f"-k {folder} -c listen_addresses='' -c unix_socket_permissions=0700",
        "-w",
        "start",
    )
    try:
        print(sql("SHOW server_version"))
        sql(SCHEMA.read_text())
        sql("""
            INSERT INTO caption_track(provider,channel_id,video_id,track_key,language,permission_ref)
            VALUES ('fixture','one','A','en','en','demo'), ('fixture','two','B','en','en','demo');
            INSERT INTO caption_revision(track_id,original)
            VALUES (1,'0 1000 hello;1000 2000 old'), (2,'0 1000 other');
            INSERT INTO caption_cue VALUES
                (1,1,0,0,1000,'hello'), (1,1,1,1000,2000,'old'), (2,2,0,0,1000,'other');
            UPDATE caption_track SET active_revision=track_id;
            INSERT INTO caption_revision(track_id,original)
            VALUES (1,'0 1000 hello;1000 2000 old') ON CONFLICT DO NOTHING;
        """)
        assert sql("SELECT count(*) FROM caption_revision") == "2"
        rev = sql(
            "INSERT INTO caption_revision(track_id,original) VALUES (1,'50 1000 hello') RETURNING revision_id"
        )
        sql(f"INSERT INTO caption_cue VALUES (1,{rev},0,50,1000,'hello')")
        query = "SELECT body,start_ms FROM active_cue WHERE channel_id='one' ORDER BY ordinal"
        switch = f"UPDATE caption_track SET active_revision={int(rev)} WHERE track_id=1 AND active_revision=1"
        sql(f"BEGIN; {switch}; ROLLBACK")
        assert sql(query) == "hello|0\nold|1000"
        sql(switch)
        assert sql(query) == "hello|50"
        assert sql(switch + " RETURNING track_id") == ""
        assert sql("SELECT body FROM active_cue WHERE channel_id='two'") == "other"
        sql("""
            DO $$ BEGIN
              BEGIN
                UPDATE caption_track SET active_revision=2 WHERE track_id=1;
                RAISE EXCEPTION 'Cross-track revision accepted';
              EXCEPTION WHEN foreign_key_violation THEN NULL;
              END;
              BEGIN
                INSERT INTO caption_cue VALUES (1,1,2,900,200,'invalid');
                RAISE EXCEPTION 'Invalid timing accepted';
              EXCEPTION WHEN check_violation THEN NULL;
              END;
            END $$;
        """)
        sql(SCHEMA.with_name("import_runs.sql").read_text())
        check_import(env, folder)
        sql(SCHEMA.with_name("youtube_discovery.sql").read_text())
        check_discovery(env)
        if live_channel:
            subprocess.run(
                [
                    sys.executable,
                    str(SCHEMA.parents[1] / "discover_channel.py"),
                    "--channel",
                    live_channel,
                ],
                env=env,
                check=True,
            )
            assert (
                sql(
                    "SELECT count(*) FROM youtube_discovery WHERE status='complete' AND listed=(SELECT count(*) FROM youtube_inventory v WHERE v.run_id=youtube_discovery.run_id) AND run_id=(SELECT max(run_id) FROM youtube_discovery)"
                )
                == "1"
            )
        snapshot = folder + "/snapshot"
        run("pg_dump", "-Fc", "-f", snapshot, "postgres")
        run("createdb", "restored")
        run("pg_restore", "--exit-on-error", "-d", "restored", snapshot)
        compare = [
            f"SELECT * FROM {name} ORDER BY {order}"
            for name, order in [
                ("caption_track", "track_id"),
                ("caption_revision", "track_id,revision_id"),
                ("caption_cue", "track_id,revision_id,ordinal"),
                ("active_cue", "track_id,ordinal"),
                ("caption_import", "run_id"),
                ("caption_import_item", "run_id,track_id"),
                ("youtube_discovery", "run_id"),
                ("youtube_inventory", "run_id,video_id"),
            ]
        ]
        before = [sql(q) for q in compare]
        env["PGDATABASE"] = "restored"
        assert before == [sql(q) for q in compare]
        print("PASS: replay, rollback, revisions, stale update, isolation, timing, dump/restore")
    finally:
        run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O to enable checks")
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-channel", help="Also test one real channel using YouTube API quota")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        check(folder, args.live_channel)
