"""Run a per-municipality load for every municipality in Denmark, several at a time.

Usage:  .venv/bin/python -I ingest/load_bbr_all.py [--job bbr|links] [--workers 4] [--max-age-days 7]

  --job bbr     buildings and units (ingest/load_bbr.py)
  --job links   property links and valuation cross-references (ingest/load_vur.py links)

Datafordeleren delivers roughly 300 BBR rows a second per connection, so loading one
municipality after another takes most of a day. This runner loads up to --workers
municipalities at once, each in its own process and into its own small DuckDB file under
warehouse/parts/ (DuckDB allows one writer per file). As each finishes, the runner merges it
into the warehouse in one transaction per table and deletes the part file.

Resumable: a municipality whose tables were all loaded within --max-age-days is skipped, so
the runner can simply be started again after a crash, a sleeping Mac or an expired API key.
A part file left over from an interrupted run is ignored and overwritten.

The municipality list comes from Danmarks Statistik's BOL101 table already in the warehouse.
"""
import argparse
import os
import subprocess
import sys
import time

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
REGIONS = {"081", "082", "083", "084", "085"}
JOBS = {
    "bbr": (["load_bbr.py"], ["raw.bbr__bygning", "raw.bbr__enhed"]),
    "links": (["load_vur.py", "links"], ["raw.bbr__ejendomsrelation", "raw.bbr__grund",
                                         "raw.bbr__enhed_ejendomsrelation",
                                         "raw.bbr__bygning_ejendomsrelation",
                                         "raw.vur__bfe_krydsreference"]),
}


def municipality_codes(con):
    rows = con.execute("""
        select distinct omraade from raw.dst__bol101
        where length(omraade) = 3 and omraade <> '000' order by 1""").fetchall()
    return [r[0].zfill(4) for r in rows if r[0] not in REGIONS]


def recently_loaded(con, tables, max_age_days):
    done = None
    for table in tables:
        try:
            rows = con.execute(f"""
                select kommunekode from {table} group by 1
                having max(_loaded_at) > now() - interval '{int(max_age_days)} days'""").fetchall()
        except duckdb.CatalogException:
            return set()
        codes = {r[0] for r in rows}
        done = codes if done is None else done & codes
    return done or set()


def connect_with_retry(db, attempts=60):
    """Open the warehouse for writing, waiting while another process (e.g. dbt) holds its lock."""
    for attempt in range(attempts):
        try:
            return duckdb.connect(db)
        except duckdb.IOException:
            if attempt == attempts - 1:
                raise
            time.sleep(10)


def merge(db, part, code, tables):
    """Move one municipality from its part file into the warehouse, replacing what was there."""
    con = connect_with_retry(db)
    try:
        con.execute(f"attach '{part}' as part (read_only)")
        con.execute("create schema if not exists raw")
        for table in tables:
            con.execute(f"create table if not exists {table} as select * from part.{table} limit 0")
            con.execute("begin")
            con.execute(f"delete from {table} where kommunekode = ?", [code])
            con.execute(f"insert into {table} by name select * from part.{table}")
            con.execute("commit")
        con.execute("detach part")
    finally:
        con.close()
    os.unlink(part)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", choices=JOBS, default="bbr")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-age-days", type=int, default=7)
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--db", default=os.environ.get("BOLIGKORT_DUCKDB", "warehouse/boligkort.duckdb"))
    args = ap.parse_args()
    script, tables = JOBS[args.job]
    parts_dir = os.path.join(os.path.dirname(args.db) or ".", "parts")
    os.makedirs(parts_dir, exist_ok=True)

    con = duckdb.connect(args.db, read_only=True)
    codes = municipality_codes(con)
    done = recently_loaded(con, tables, args.max_age_days)
    con.close()
    queue = [(c, 1) for c in codes if c not in done]
    print(f"[{args.job}] {len(codes)} municipalities; {len(codes) - len(queue)} already loaded; "
          f"{len(queue)} to load with {args.workers} workers", flush=True)

    running = {}   # code -> (process, attempt, start time, part path, log file)
    failed, finished = [], 0
    total = len(queue)
    t_start = time.time()
    while queue or running:
        while queue and len(running) < args.workers:
            code, attempt = queue.pop(0)
            part = os.path.join(parts_dir, f"{args.job}_{code}.duckdb")
            for leftover in (part, part + ".wal"):
                if os.path.exists(leftover):
                    os.unlink(leftover)
            log = open(os.path.join(parts_dir, f"{args.job}_{code}.log"), "w")
            cmd = [sys.executable, "-I", os.path.join(HERE, script[0]), *script[1:],
                   "--kommune", code, "--db", part]
            running[code] = (subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT),
                             attempt, time.time(), part, log)
        time.sleep(2)
        for code in list(running):
            proc, attempt, t0, part, log = running[code]
            rc = proc.poll()
            if rc is None:
                continue
            log.close()
            del running[code]
            if rc == 0:
                merge(args.db, part, code, tables)
                os.unlink(log.name)
                finished += 1
                print(f"[{args.job}] {finished}/{total} municipality {code} done in {time.time() - t0:.0f}s "
                      f"(total {(time.time() - t_start) / 60:.0f} min)", flush=True)
            elif attempt <= args.retries:
                print(f"[{args.job}] municipality {code} failed (exit {rc}, see {log.name}); retrying", flush=True)
                queue.append((code, attempt + 1))
            else:
                print(f"[{args.job}] municipality {code} FAILED after {attempt} attempts; see {log.name}", flush=True)
                failed.append(code)

    if failed:
        print(f"[{args.job}] FAILED municipalities ({len(failed)}): {' '.join(failed)} -- re-run to retry", flush=True)
        sys.exit(1)
    print(f"[{args.job}] all municipalities loaded in {(time.time() - t_start) / 60:.0f} min", flush=True)


if __name__ == "__main__":
    main()
