"""Write the log file of every call already made (and rebuild logs/calls.csv). New calls are written on their own
when they end; this is for calls made before that, or after deleting logs/.

    python -m scripts.export_call_logs
"""

from __future__ import annotations

from backend import calllog, db, service


def main() -> None:
    live = {c["id"]: c for c in db.all_calls() if not c.get("seeded")}
    every = {**{c["id"]: c for c in db.archived_calls()}, **live}
    done = 0
    for cid, c in every.items():
        if c.get("status") != "ended":
            continue
        calllog.write_files(service.call_view(cid) if cid in live else c)
        done += 1
    print(f"{done} call logs written to {calllog.logs_dir()} (and calls.csv)")


if __name__ == "__main__":
    main()
