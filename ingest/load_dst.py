"""Load Danmarks Statistik tables into the warehouse's `raw` schema (DuckDB).

Usage:  .venv/bin/python -I ingest/load_dst.py [--db warehouse/boligkort.duckdb] [TABLE ...]

For each table it writes, as a full refresh:
  raw.dst__<table>            the data, one row per cell, values exactly as delivered (all text)
  raw.dst_tables              table metadata (title, unit, DST's own "updated" timestamp)
  raw.dst_dimension_values    code -> label for every variable, so staging can work with codes

Adding a table = adding it to TABLES below (or passing it on the command line).
No API key is needed: https://api.statbank.dk/v1
"""
import argparse
import json
import tempfile
import os
import re
import sys
import time
import unicodedata
import urllib.request
from datetime import datetime, timezone

import duckdb

API = "https://api.statbank.dk/v1"
# table id -> optional value filters per variable (default: all values). A filter of None leaves the
# variable out of the request, so DST returns totals over it (only for variables DST allows to drop).
TABLES = {
    "EJ56": {},  # Price index for sales of property, quarterly, by province/region x property category
    # Sales of real property, quarterly, by province: number of sales, average price, price per m².
    # (Replaces EJ131, which DST stopped updating after 2025M09.)
    "EJEN77": {"EJENDOMSKATE": ["0111", "2103", "0801"]},
    # Dwellings by municipality and use, latest year: used to reconcile BBR-based home counts.
    "BOL101": {"UDLFORH": None, "EJER": None, "OPFØRELSESÅR": None, "Tid": ["(1)"]},
}


def http_json(url, payload=None, retries=3):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read().decode("utf-8-sig")
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)


def column_name(variable_id):
    """'OMRÅDE' -> 'omraade', 'BNØGLE' -> 'bnoegle', 'Tid' -> 'tid' (Danish letters spelled out)."""
    s = variable_id.lower().replace("å", "aa").replace("ø", "oe").replace("æ", "ae")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def load_table(con, table_id, loaded_at, filters=None):
    info = json.loads(http_json(f"{API}/tableinfo/{table_id}?format=JSON&lang=en"))
    variables = info["variables"]

    con.execute("delete from raw.dst_tables where table_id = ?", [table_id])
    con.execute("insert into raw.dst_tables values (?, ?, ?, ?, ?, ?)",
                [table_id, info["text"], info.get("unit"), info["updated"], json.dumps(info), loaded_at])
    con.execute("delete from raw.dst_dimension_values where table_id = ?", [table_id])
    con.executemany("insert into raw.dst_dimension_values values (?, ?, ?, ?, ?, ?, ?)",
                    [[table_id, v["id"], column_name(v["id"]), v["text"], x["id"], x["text"], loaded_at]
                     for v in variables for x in v["values"]])

    # BULK is fastest but cannot total over (eliminate) variables; CSV can, with the same layout.
    eliminates = any(value is None for value in (filters or {}).values())
    body = http_json(f"{API}/data", {
        "table": table_id, "format": "CSV" if eliminates else "BULK", "lang": "en", "valuePresentation": "Code",
        "variables": [{"code": v["id"], "values": (filters or {}).get(v["id"], ["*"])} for v in variables
                      if (filters or {}).get(v["id"], ["*"]) is not None],
    })
    header, _, rest = body.lstrip("\ufeff").replace("\r\n", "\n").partition("\n")
    header = ";".join(column_name(h) for h in header.split(";"))
    target = f"raw.dst__{table_id.lower()}"
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
        f.write(header + "\n" + rest)
    try:
        # Bulk load; every column as text, exactly as delivered (typing happens in dbt staging).
        con.execute(f"""create or replace table {target} as
            select *, ?::timestamptz as _loaded_at
            from read_csv(?, delim = ';', header = true, all_varchar = true)""", [loaded_at, f.name])
    finally:
        os.unlink(f.name)
    n = con.execute(f"select count(*) from {target}").fetchone()[0]
    return n, info["updated"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tables", nargs="*", default=list(TABLES))
    ap.add_argument("--db", default=os.environ.get("BOLIGKORT_DUCKDB", "warehouse/boligkort.duckdb"))
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.db) or ".", exist_ok=True)
    con = duckdb.connect(args.db)
    con.execute("create schema if not exists raw")
    con.execute("""create table if not exists raw.dst_tables (
        table_id varchar, title varchar, unit varchar, dst_updated varchar, tableinfo_json varchar,
        _loaded_at timestamptz)""")
    con.execute("""create table if not exists raw.dst_dimension_values (
        table_id varchar, variable_id varchar, column_name varchar, variable_text varchar,
        value_code varchar, value_text varchar, _loaded_at timestamptz)""")

    loaded_at = datetime.now(timezone.utc)
    for t in args.tables:
        n, updated = load_table(con, t.upper(), loaded_at, TABLES.get(t.upper()))
        print(f"{t.upper()}: {n} rows (DST updated {updated})")
    con.close()


if __name__ == "__main__":
    sys.exit(main())
