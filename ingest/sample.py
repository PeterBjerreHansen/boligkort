"""A small, committed sample of the Datafordeler raw tables, so CI can run the whole dbt project
without an API key (personal Datafordeler keys expire every 14 days).

Usage:
  .venv/bin/python -I ingest/sample.py export [--kommune 0175]   full warehouse -> ci/sample/*.parquet
  .venv/bin/python -I ingest/sample.py load                      ci/sample/*.parquet -> raw.* in $BOLIGKORT_DUCKDB

The sample is one municipality (Rødovre: ~21,500 homes, flats and houses) with exactly the rows the
pipeline would have loaded for it: BBR buildings, units, properties, plots and links, the valuation
cross-references of its properties, and the valuations those point to. Danmarks Statistik tables
are not in the sample: CI loads them live (open API), so the recency tests stay meaningful.
"""
import argparse
import os

import duckdb

SAMPLE_DIR = "ci/sample"
BY_MUNICIPALITY = ["bbr__bygning", "bbr__enhed", "bbr__ejendomsrelation", "bbr__grund",
                   "bbr__enhed_ejendomsrelation", "bbr__bygning_ejendomsrelation", "vur__bfe_krydsreference"]


def export(db, kommune):
    os.makedirs(SAMPLE_DIR, exist_ok=True)
    con = duckdb.connect(db, read_only=True)
    opts = "(format parquet, compression zstd, compression_level 19)"
    for table in BY_MUNICIPALITY:
        path = f"{SAMPLE_DIR}/{table}.parquet"
        con.execute(f"copy (select * from raw.{table} where kommunekode = ? order by 1) to '{path}' {opts}", [kommune])
    # Valuations have no municipality: take those the sample's cross-references point to.
    con.execute(f"""
        copy (
            select v.* from raw.vur__ejendomsvurdering as v
            where v.id in (
                select payload ->> '$.fkEjendomsvurderingID'
                from read_parquet('{SAMPLE_DIR}/vur__bfe_krydsreference.parquet')
            )
            order by v.id
        ) to '{SAMPLE_DIR}/vur__ejendomsvurdering.parquet' {opts}""")
    for name in sorted(os.listdir(SAMPLE_DIR)):
        path = os.path.join(SAMPLE_DIR, name)
        rows = con.execute(f"select count(*) from read_parquet('{path}')").fetchone()[0]
        print(f"{path}: {rows:,} rows, {os.path.getsize(path) / 1e6:.1f} MB")


def load(db):
    con = duckdb.connect(db)
    con.execute("create schema if not exists raw")
    for name in sorted(os.listdir(SAMPLE_DIR)):
        if not name.endswith(".parquet"):
            continue
        table = name.removesuffix(".parquet")
        # _loaded_at = now: the sample stands in for a fresh load.
        con.execute(f"""create or replace table raw.{table} as
                        select * replace (now() as _loaded_at) from read_parquet('{SAMPLE_DIR}/{name}')""")
        print(f"raw.{table}: {con.execute(f'select count(*) from raw.{table}').fetchone()[0]:,} rows")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["export", "load"])
    ap.add_argument("--db", default=os.environ.get("BOLIGKORT_DUCKDB", "warehouse/boligkort.duckdb"))
    ap.add_argument("--kommune", default="0175")
    args = ap.parse_args()
    export(args.db, args.kommune) if args.command == "export" else load(args.db)


if __name__ == "__main__":
    main()
