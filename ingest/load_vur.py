"""Load public property valuations (VUR) and the BBR links that tie them to homes.

Usage:
  .venv/bin/python -I ingest/load_vur.py valuations [--min-year 2020]      # whole country
  .venv/bin/python -I ingest/load_vur.py links --kommune 0751 [0101 ...]   # per municipality

How a valuation reaches a home:

  BBR building --grund--> BBR_Grund --bestemtFastEjendom--> BBR_Ejendomsrelation (BFE number)
  BBR unit --BBR_EnhedEjendomsrelation--> BBR_Ejendomsrelation (owner-occupied flat's own BFE)
  BBR building --BBR_BygningEjendomsrelation--> BBR_Ejendomsrelation (building on leased land)
  BFE number --VUR_BFEKrydsreference--> VUR_Ejendomsvurdering (one row per valuation year)

Why two commands: VUR cannot be filtered by municipality or valuation type, and its `in`
filter takes at most 100 values. Fetching valuations by id per municipality would take
hours; scanning every new-system valuation from --min-year onwards, in parallel id ranges,
is much faster.
The cross-reference, on the other hand, *can* be fetched by BFE number, so it is loaded per
municipality for the BFE numbers BBR knows there.

Tables (all keep the record as delivered, as JSON, so dbt picks the fields):
  raw.vur__ejendomsvurdering         one row per valuation
  raw.vur__bfe_krydsreference        BFE number <-> valuation id, tagged with the municipality
  raw.bbr__ejendomsrelation          BBR's view of each property (BFE), per municipality
  raw.bbr__grund                     plots, linking buildings to properties
  raw.bbr__enhed_ejendomsrelation    units in owner-occupied flats -> their property
  raw.bbr__bygning_ejendomsrelation  buildings on leased land -> their property
"""
import argparse
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone

import duckdb

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from datafordeler import Client  # noqa: E402

VALUATION_FIELDS = """id fkVurderingsejendomID aar aendringDato aendringKode ajourfoeringDato
    ejendomvaerdiBeloeb grundvaerdiBeloeb benyttelseKode vurderetAreal antalMedvurderedeLejligheder
    juridiskKategoriKode juridiskKategoriTekst juridiskUnderkategoriKode juridiskUnderkategoriTekst
    vurderingskredsKode fkModerejendomID fkVurderetUnderID"""

BBR_LINKS = {
    "ejendomsrelation": ("BBR_Ejendomsrelation", """id_lokalId status kommunekode virkningFra bfeNummer
        ejendomstype ejendommensEjerforholdskode samletFastEjendom ejerlejlighed bygningPaaFremmedGrund
        ejerlejlighedsnummer ejendomsnummer vurderingsejendomsnummer tinglystAreal"""),
    "grund": ("BBR_Grund", "id_lokalId status kommunekode virkningFra bestemtFastEjendom husnummer"),
    "enhed_ejendomsrelation": ("BBR_EnhedEjendomsrelation",
                               "id_lokalId status kommunekode virkningFra enhed ejerlejlighed"),
    "bygning_ejendomsrelation": ("BBR_BygningEjendomsrelation",
                                 "id_lokalId status kommunekode virkningFra bygning bygningPaaFremmedGrund"),
}

IN_LIMIT = 100  # VUR's `in` filter accepts at most 100 values


def bulk_load(con, table, rows_path, delete_sql, delete_args, loaded_at, snapshot=None):
    """Replace a slice of `table` with the NDJSON rows in `rows_path`, in one transaction."""
    con.execute("begin")
    con.execute(delete_sql, delete_args)
    con.execute(f"""insert into {table}
        select id, kommune, to_json(payload), ?::timestamptz, ?::timestamptz
        from read_json(?, format = 'newline_delimited',
                       columns = {{id: 'varchar', kommune: 'varchar', payload: 'json'}})""",
                [snapshot or loaded_at, loaded_at, rows_path])
    con.execute("commit")


def ensure_table(con, table):
    # BBR objects are keyed by their local id (id_lokal_id, as in load_bbr.py); VUR rows by `id`.
    key = "id_lokal_id" if table.startswith("raw.bbr__") else "id"
    con.execute("create schema if not exists raw")
    con.execute(f"""create table if not exists {table} (
        {key} varchar, kommunekode varchar, payload json, snapshot_time timestamptz, _loaded_at timestamptz)""")


# New-system valuations (2020 onwards) have ids from 1e14; the old system's frozen values sit
# below. The register returns rows ordered by id, so the new ones are fetched as id ranges in
# parallel threads (each range is one paginated scan).
NEW_SYSTEM_MIN_ID = 100_000_000_000_000
ID_RANGES = [(int(a * 1e14), int(b * 1e14)) for a, b in
             [(1, 1.5), (1.5, 2), (2, 2.25), (2.25, 2.5), (2.5, 2.75), (2.75, 3), (3, 4), (4, 5), (5, 6),
              (6, 7), (7, 9), (9, 9.25), (9.25, 9.5), (9.5, 9.75), (9.75, 100)]]


def load_valuations(con, client, min_year, loaded_at, workers=5):
    from concurrent.futures import ThreadPoolExecutor

    table = "raw.vur__ejendomsvurdering"
    ensure_table(con, table)
    t0 = time.time()
    counts = {}

    def scan(id_range):
        lo, hi = id_range
        n = 0
        with tempfile.NamedTemporaryFile("w", suffix=".ndjson", delete=False) as f:
            where = f"{{ aar: {{ gte: {int(min_year)} }}, id: {{ gte: {lo}, lt: {hi} }} }}"
            for node in client.paginate("VUR_Ejendomsvurdering", VALUATION_FIELDS, where):
                f.write(json.dumps({"id": str(node["id"]), "kommune": None, "payload": node}) + "\n")
                n += 1
        counts[id_range] = n
        print(f"  valuations ids {lo:.2e}-{hi:.2e}: {n} rows ({time.time() - t0:.0f}s)", flush=True)
        return f.name

    with ThreadPoolExecutor(max_workers=workers) as pool:
        paths = list(pool.map(scan, ID_RANGES))
    try:
        con.execute("begin")
        con.execute(f"delete from {table} where (payload ->> '$.aar')::int >= ?", [int(min_year)])
        for path in paths:
            con.execute(f"""insert into {table}
                select id, kommune, to_json(payload), ?::timestamptz, ?::timestamptz
                from read_json(?, format = 'newline_delimited',
                               columns = {{id: 'varchar', kommune: 'varchar', payload: 'json'}})""",
                        [loaded_at, loaded_at, path])
        con.execute("commit")
    finally:
        for path in paths:
            os.unlink(path)
    print(f"valuations from {min_year} (new system): {sum(counts.values())} rows in {time.time() - t0:.0f}s",
          flush=True)


def load_links(con, bbr, vur, kommune, loaded_at):
    snapshot = loaded_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    where = f'{{ kommunekode: {{ eq: "{kommune}" }} }}'

    # 1. BBR's property relations for the municipality (bitemporal: as of now).
    for name, (entity, fields) in BBR_LINKS.items():
        table = f"raw.bbr__{name}"
        ensure_table(con, table)
        t0 = time.time()
        n = 0
        with tempfile.NamedTemporaryFile("w", suffix=".ndjson", delete=False) as f:
            for node in bbr.paginate(entity, fields, where, snapshot):
                f.write(json.dumps({"id": node["id_lokalId"], "kommune": node.get("kommunekode"),
                                    "payload": node}) + "\n")
                n += 1
            path = f.name
        try:
            bulk_load(con, table, path, f"delete from {table} where kommunekode = ?", [kommune],
                      loaded_at, snapshot)
        finally:
            os.unlink(path)
        print(f"{entity} kommune {kommune}: {n} rows in {time.time() - t0:.0f}s", flush=True)

    # 2. Valuation cross-references for every BFE number BBR knows in the municipality.
    bfes = [r[0] for r in con.execute("""
        select distinct (payload ->> '$.bfeNummer')::bigint
        from raw.bbr__ejendomsrelation
        where kommunekode = ? and payload ->> '$.bfeNummer' is not null
        order by 1""", [kommune]).fetchall()]
    table = "raw.vur__bfe_krydsreference"
    ensure_table(con, table)
    t0 = time.time()
    n = 0
    with tempfile.NamedTemporaryFile("w", suffix=".ndjson", delete=False) as f:
        for i in range(0, len(bfes), IN_LIMIT):
            batch = ",".join(str(b) for b in bfes[i:i + IN_LIMIT])
            for node in vur.paginate("VUR_BFEKrydsreference",
                                     "BFEKrydsreferenceID BFEnummer fkEjendomsvurderingID",
                                     f"{{ BFEnummer: {{ in: [{batch}] }} }}"):
                f.write(json.dumps({"id": str(node["BFEKrydsreferenceID"]), "kommune": kommune,
                                    "payload": node}) + "\n")
                n += 1
            if (i // IN_LIMIT) % 100 == 99:
                print(f"  cross-references {kommune}: {i + IN_LIMIT}/{len(bfes)} BFEs, {n} rows ...", flush=True)
        path = f.name
    try:
        bulk_load(con, table, path, f"delete from {table} where kommunekode = ?", [kommune], loaded_at)
    finally:
        os.unlink(path)
    print(f"VUR_BFEKrydsreference kommune {kommune}: {n} rows for {len(bfes)} BFEs "
          f"in {time.time() - t0:.0f}s", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["valuations", "links"])
    ap.add_argument("--kommune", nargs="+", default=["0751"])
    ap.add_argument("--min-year", type=int, default=2020)
    ap.add_argument("--db", default=os.environ.get("BOLIGKORT_DUCKDB", "warehouse/boligkort.duckdb"))
    args = ap.parse_args()

    loaded_at = datetime.now(timezone.utc)
    os.makedirs(os.path.dirname(args.db) or ".", exist_ok=True)
    con = duckdb.connect(args.db)
    vur = Client("VUR", "v2")
    if args.command == "valuations":
        load_valuations(con, vur, args.min_year, loaded_at)
    else:
        bbr = Client("BBR", "v2")
        for kommune in args.kommune:
            load_links(con, bbr, vur, kommune, loaded_at)


if __name__ == "__main__":
    main()
