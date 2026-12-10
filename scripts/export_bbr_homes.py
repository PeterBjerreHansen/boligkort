"""Export BBR residential buildings (dbt mart dim_residential_building) for the map build.

Usage: .venv/bin/python -I scripts/export_bbr_homes.py [warehouse/boligkort.duckdb] [build/dk/bbr_homes.csv]

Converts BBR's UTM 32N coordinates (EPSG:25832) to longitude/latitude and adds the municipality's
name (from Danmarks Statistik's area labels), which build_dk.py uses to know which municipalities
BBR covers: there, OSM-guessed homes are replaced by these real ones.
"""
import csv
import math
import sys

import duckdb


def utm32_to_wgs84(x, y):
    """Inverse transverse Mercator (Krüger series), zone 32N on ETRS89/WGS84; sub-metre accuracy."""
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    phi1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
            + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
            + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    n1 = a / math.sqrt(1 - e2 * math.sin(phi1) ** 2)
    t1 = math.tan(phi1) ** 2
    c1 = ep2 * math.cos(phi1) ** 2
    r1 = a * (1 - e2) / (1 - e2 * math.sin(phi1) ** 2) ** 1.5
    d = (x - 500000) / (n1 * k0)
    lat = phi1 - (n1 * math.tan(phi1) / r1) * (
        d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6
           + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(phi1)
    return math.degrees(lat), 9 + math.degrees(lon)


def main(db="warehouse/boligkort.duckdb", out="build/dk/bbr_homes.csv"):
    con = duckdb.connect(db, read_only=True)
    rows = con.execute("""
        select b.building_id, b.municipality_code, m.value_text as municipality_name, b.home_kind,
               b.dwelling_units, b.residential_area_m2, b.year_built, b.floors, b.utm32_x, b.utm32_y,
               b.address_access_id
        from marts.dim_residential_building as b
        left join raw.dst_dimension_values as m
            on m.table_id = 'BOL101' and m.column_name = 'omraade'
            and m.value_code = ltrim(b.municipality_code, '0')
        where b.utm32_x is not null
    """).fetchall()
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["building_id", "municipality_code", "municipality_name", "home_kind", "dwelling_units",
                    "residential_area_m2", "year_built", "floors", "lat", "lon", "address_access_id"])
        for r in rows:
            lat, lon = utm32_to_wgs84(r[8], r[9])
            w.writerow(list(r[:8]) + [round(lat, 6), round(lon, 6), r[10]])
    print(f"{len(rows)} BBR homes -> {out}; municipalities: {sorted({r[2] for r in rows})}")


if __name__ == "__main__":
    main(*sys.argv[1:])
