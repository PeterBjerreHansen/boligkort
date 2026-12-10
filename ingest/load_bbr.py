"""Load BBR (Bygnings- og Boligregistret) buildings and units into raw.* (DuckDB).

Usage:  .venv/bin/python -I ingest/load_bbr.py [--kommune 0751 ...] [--db warehouse/boligkort.duckdb]

Writes, per municipality (delete + insert, so re-running a municipality is idempotent):
  raw.bbr__bygning   one row per building:  id, kommunekode, the node as JSON, snapshot time, _loaded_at
  raw.bbr__enhed     one row per unit (home, shop, office ...), same layout

The full GraphQL node is kept as JSON ("as delivered"); dbt staging picks and types the fields,
so a new field needs no reload logic, only a staging change. Data is a snapshot: registrerings-
and virkningstid are both set to the load time.
Needs DATAFORDELER_API_KEY (.env). Default municipality: 0751 Aarhus.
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

ENTITIES = {
    "bygning": ("BBR_Bygning", """id_lokalId status kommunekode virkningFra registreringFra
        byg021BygningensAnvendelse byg024AntalLejlighederMedKoekken byg025AntalLejlighederUdenKoekken
        byg026Opfoerelsesaar byg027OmTilbygningsaar byg038SamletBygningsareal
        byg039BygningensSamledeBoligAreal byg041BebyggetAreal byg054AntalEtager
        byg056Varmeinstallation byg057Opvarmningsmiddel byg404Koordinat { wkt } byg406Koordinatsystem
        husnummer grund jordstykke"""),
    "enhed": ("BBR_Enhed", """id_lokalId status kommunekode virkningFra registreringFra bygning
        adresseIdentificerer enh020EnhedensAnvendelse enh023Boligtype enh026EnhedensSamledeAreal
        enh027ArealTilBeboelse enh031AntalVaerelser enh045Udlejningsforhold"""),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kommune", nargs="+", default=["0751"])
    ap.add_argument("--db", default=os.environ.get("BOLIGKORT_DUCKDB", "warehouse/boligkort.duckdb"))
    args = ap.parse_args()

    client = Client("BBR", "v2")
    loaded_at = datetime.now(timezone.utc)
    snapshot = loaded_at.strftime("%Y-%m-%dT%H:%M:%SZ")

    os.makedirs(os.path.dirname(args.db) or ".", exist_ok=True)
    con = duckdb.connect(args.db)
    con.execute("create schema if not exists raw")
    for name in ENTITIES:
        con.execute(f"""create table if not exists raw.bbr__{name} (
            id_lokal_id varchar, kommunekode varchar, payload json, snapshot_time timestamptz,
            _loaded_at timestamptz)""")

    for kommune in args.kommune:
        for name, (entity, fields) in ENTITIES.items():
            t0 = time.time()
            n_rows = 0
            # Stream pages to newline-delimited JSON, then bulk-load it (row-by-row inserts are slow).
            with tempfile.NamedTemporaryFile("w", suffix=".ndjson", delete=False, encoding="utf-8") as f:
                for node in client.paginate(entity, fields, f'{{ kommunekode: {{ eq: "{kommune}" }} }}', snapshot):
                    f.write(json.dumps({"id": node["id_lokalId"], "kommune": node.get("kommunekode"),
                                        "payload": node}, ensure_ascii=False) + "\n")
                    n_rows += 1
                    if n_rows % 20000 == 0:
                        print(f"  {entity} {kommune}: {n_rows} rows ...", flush=True)
            try:
                con.execute("begin")
                con.execute(f"delete from raw.bbr__{name} where kommunekode = ?", [kommune])
                con.execute(f"""insert into raw.bbr__{name}
                    select id, kommune, to_json(payload), ?::timestamptz, ?::timestamptz
                    from read_json(?, format = 'newline_delimited',
                                   columns = {{id: 'varchar', kommune: 'varchar', payload: 'json'}})""",
                            [loaded_at, loaded_at, f.name])
                con.execute("commit")
            finally:
                os.unlink(f.name)
            print(f"{entity} kommune {kommune}: {n_rows} rows in {time.time() - t0:.0f}s", flush=True)
    con.close()


if __name__ == "__main__":
    sys.exit(main())
