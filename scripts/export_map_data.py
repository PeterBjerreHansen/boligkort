"""Export the dbt marts as the map's inputs: one feature per residential building, the points the
price surface is rendered from, and the accuracy figures the page shows.

Usage: .venv/bin/python -I scripts/export_map_data.py [warehouse/boligkort.duckdb] [build/map]

Writes:
  build/map/homes.geojsonseq     one feature per building (tippecanoe -> site/tiles/homes)
  build/map/surface_input.npz    one point per home with its estimated kr/m² (render_tiles.py)
  site/data/accuracy.json        held-out accuracy and DST check, shown in the page's "About" box

Addresses: BBR's husnummer is the id of the address in Danmarks Adresseregister, which OSM's
Danish addresses were imported with (osak:identifier), so labels come from the OSM extract by
exact id. Buildings without a match keep a generic label.
"""
import json
import math
import os
import sys

import duckdb
import numpy as np

KIND_CODE = {"house": 0, "other_dwelling": 0, "townhouse": 1, "apartment": 2, "dorm": 2,
             "institution": 2, "cottage": 3}
ADDRESSES = "raw/dk/addresses.geojsonseq"


def utm32_to_wgs84(x, y):
    """Inverse transverse Mercator (Krüger series), zone 32N; vectorised. Sub-metre accuracy."""
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    mu = (y / k0) / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    phi1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * np.sin(2 * mu)
            + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * np.sin(4 * mu)
            + (151 * e1 ** 3 / 96) * np.sin(6 * mu) + (1097 * e1 ** 4 / 512) * np.sin(8 * mu))
    n1 = a / np.sqrt(1 - e2 * np.sin(phi1) ** 2)
    t1 = np.tan(phi1) ** 2
    c1 = ep2 * np.cos(phi1) ** 2
    r1 = a * (1 - e2) / (1 - e2 * np.sin(phi1) ** 2) ** 1.5
    d = (x - 500000) / (n1 * k0)
    lat = phi1 - (n1 * np.tan(phi1) / r1) * (
        d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6
           + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / np.cos(phi1)
    return np.degrees(lat), 9 + np.degrees(lon)


def mercator(lat, lon):
    R = 6378137.0
    return R * np.radians(lon), R * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))


def address_labels():
    labels = {}
    if not os.path.exists(ADDRESSES):
        return labels
    with open(ADDRESSES, encoding="utf-8") as f:
        for line in f:
            p = json.loads(line.lstrip("\x1e"))["properties"]
            osak = p.get("osak:identifier")
            if osak:
                labels[osak] = (f'{p.get("addr:street", "")} {p.get("addr:housenumber", "")}'.strip(),
                                f'{p.get("addr:postcode", "")} {p.get("addr:city", "")}'.strip())
    return labels


def main(db="warehouse/boligkort.duckdb", out="build/map"):
    os.makedirs(out, exist_ok=True)
    os.makedirs("site/data", exist_ok=True)
    con = duckdb.connect(db, read_only=True)

    # --- Surface points: every home with an estimate ---------------------------------------
    pts = con.execute("""
        select utm32_x, utm32_y, estimated_krm2, home_kind
        from marts.fct_home_value
        where estimated_krm2 is not null and utm32_x is not null""").fetchnumpy()
    lat, lon = utm32_to_wgs84(pts["utm32_x"].astype(float), pts["utm32_y"].astype(float))
    sx, sy = mercator(lat, lon)
    kinds = np.array([KIND_CODE.get(k, 0) for k in pts["home_kind"]], dtype=np.int8)
    # The renderer's types: 2 = flats, everything else counts as houses.
    surface_t = np.where(kinds == 2, 2, 0).astype(np.int8)

    # --- Buildings ----------------------------------------------------------------------------
    rows = con.execute("""
        with homes as (
            select * from marts.fct_home_value where utm32_x is not null
        ),
        history as (
            select bfe_number, list(struct_pack(y := valuation_year, v := property_value_dkk)
                                    order by valuation_year) as history
            from marts.fct_property_valuations
            group by bfe_number
        )
        select
            homes.building_id,
            any_value(homes.utm32_x) as x,
            any_value(homes.utm32_y) as y,
            any_value(homes.address_access_id) as address_id,
            any_value(homes.municipality_code) as municipality_code,
            mode(homes.home_kind) as home_kind,
            count(*) as homes,
            sum(homes.unit_area_m2) as area_m2,
            any_value(homes.year_built) as year_built,
            median(homes.estimated_krm2) as krm2,
            min(homes.estimated_krm2) as krm2_min,
            max(homes.estimated_krm2) as krm2_max,
            sum(homes.estimated_value_dkk) as value_dkk,
            count(*) filter (where homes.estimate_source = 'own_valuation') as homes_valued,
            count(distinct homes.bfe_number) as properties,
            any_value(homes.valuation_year) filter (where homes.estimate_source = 'own_valuation') as valuation_year,
            -- Valuation history only where the building is one property with one home.
            case when count(*) = 1 then any_value(history.history) end as history
        from homes
        left join history on homes.bfe_number = history.bfe_number
        group by homes.building_id""").fetchall()
    cols = [d[0] for d in con.description]
    labels = address_labels()

    n_feat = 0
    bx = np.array([r[cols.index("x")] for r in rows], float)
    by = np.array([r[cols.index("y")] for r in rows], float)
    blat, blon = utm32_to_wgs84(bx, by)
    with open(os.path.join(out, "homes.geojsonseq"), "w", encoding="utf-8") as fo:
        for r, la, lo in zip(rows, blat, blon):
            d = dict(zip(cols, r))
            label, place = labels.get(d["address_id"], ("Residential building", ""))
            props = {"a": label, "pc": place, "t": KIND_CODE.get(d["home_kind"], 0), "u": d["homes"]}
            if d["krm2"]:
                props["v"] = round(d["krm2"])
                if d["homes"] > 1:
                    props["vmin"], props["vmax"] = round(d["krm2_min"]), round(d["krm2_max"])
            if d["value_dkk"]:
                props["val"] = round(d["value_dkk"], -4)
            if d["area_m2"]:
                props["m"] = int(d["area_m2"])
            if d["year_built"]:
                props["y"] = d["year_built"]
            props["own"] = d["homes_valued"]
            if d["valuation_year"]:
                props["vy"] = d["valuation_year"]
            if d["history"]:
                props["h"] = json.dumps([[h["y"], h["v"]] for h in d["history"]], separators=(",", ":"))
            fo.write(json.dumps({"type": "Feature", "properties": props,
                                 "geometry": {"type": "Point", "coordinates": [round(lo, 6), round(la, 6)]}},
                                ensure_ascii=False, separators=(",", ":")) + "\n")
            n_feat += 1

    hx, hy = mercator(blat, blon)
    home_t = np.array([2 if KIND_CODE.get(dict(zip(cols, r))["home_kind"], 0) == 2 else 0 for r in rows], np.int8)
    np.savez_compressed(os.path.join(out, "surface_input.npz"),
                        sale_x=sx, sale_y=sy, sale_v=pts["estimated_krm2"].astype(np.float32), sale_t=surface_t,
                        addr_x=hx, addr_y=hy, home_x=hx, home_y=hy, home_t=home_t)

    # --- Accuracy figures for the page ----------------------------------------------------------
    def table(sql):
        res = con.execute(sql)
        names = [d[0] for d in res.description]
        return [dict(zip(names, [v.isoformat() if hasattr(v, "isoformat") else v for v in row]))
                for row in res.fetchall()]

    accuracy = {
        "nearby_holdout": table("select * from evaluation.eval_nearby_holdout where province_code = 'all'"),
        "index_rollforward": table("select * from evaluation.eval_index_rollforward where province_code = 'all'"),
        "dst_sale_level": table("""
            select property_type, count(*) as provinces, sum(dst_sales) as sales,
                   min(ratio_to_dst) as min_ratio, max(ratio_to_dst) as max_ratio,
                   sum(dst_sales * ratio_to_dst) / sum(dst_sales) as weighted_ratio
            from evaluation.eval_dst_sale_prices
            where property_type in ('house', 'flat') and dst_sales >= 100
            group by 1 order by 1 desc"""),
        "coverage": table("""select estimate_source, count(*) as homes from marts.fct_home_value group by 1"""),
        "latest_index_quarter": table("select max(latest_quarter) as q from marts.fct_price_index_quarterly")[0]["q"],
    }
    json.dump(accuracy, open("site/data/accuracy.json", "w"), indent=1, default=float)
    print(f"{n_feat} buildings, {len(sx)} homes with an estimate -> {out}; accuracy -> site/data/accuracy.json")


if __name__ == "__main__":
    main(*sys.argv[1:])
