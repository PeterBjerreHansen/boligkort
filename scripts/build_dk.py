"""Denmark-wide demo data: real OSM residential buildings + addresses, SIMULATED sales.

Usage: .venv/bin/python -I scripts/build_dk.py raw/dk build/dk

If build/dk/bbr_homes.csv exists (scripts/export_bbr_homes.py, from the dbt mart), the municipalities
it covers use BBR's real residential buildings (type, dwelling units, residential area, year built)
instead of homes guessed from OSM. Sales stay simulated everywhere.

Outputs (in build/dk):
  homes.geojsonseq  one point per building with its simulated sales (input for tippecanoe)
  surface_input.npz sale points + address points in Web Mercator metres (input for render_tiles.py)
"""
import csv
import json
import math
import os
import random
import sys

import numpy as np

random.seed(42)

# Rough price index, 2026 = 1.0 (simulated).
INDEX = {2008: .50, 2009: .43, 2010: .44, 2011: .42, 2012: .41, 2013: .45, 2014: .50,
         2015: .56, 2016: .62, 2017: .68, 2018: .71, 2019: .73, 2020: .78, 2021: .90,
         2022: .88, 2023: .85, 2024: .89, 2025: .95, 2026: 1.0}
YEARS = sorted(INDEX)
SURFACE_YEARS = (2021, 2026)  # the pre-rendered surface uses sales in this period

TYPE = {"detached": 0, "house": 0, "villa": 0, "bungalow": 0, "farm": 0,
        "semidetached_house": 1, "terrace": 1, "apartments": 2, "residential": 2}

# BBR home kind (seed bbr_anvendelse) -> map type: 0 house, 1 terraced, 2 flats.
BBR_KIND = {"house": 0, "cottage": 0, "other_dwelling": 0, "townhouse": 1,
            "apartment": 2, "dorm": 2, "institution": 2}

CPH = (55.6795, 12.5850)
HOTSPOTS = [  # lat, lon, strength 0..1, radius km  (soft "expensive" areas)
    (55.6785, 12.5300, 0.85, 1.6), (55.6810, 12.5830, 0.80, 1.4), (55.7000, 12.5800, 0.75, 1.8),
    (55.7300, 12.5750, 0.70, 2.2), (55.6650, 12.5800, 0.55, 1.2),          # Copenhagen
    (55.8300, 12.5600, 0.60, 5.0), (55.9300, 12.5000, 0.50, 5.0),          # North Zealand coast
    (56.1570, 10.2110, 0.60, 3.0), (56.1900, 10.2300, 0.50, 2.5),          # Aarhus
    (55.3960, 10.3880, 0.38, 3.0),                                         # Odense
    (57.0480, 9.9190, 0.35, 3.0),                                          # Aalborg
    (55.6420, 12.0800, 0.30, 3.0),                                         # Roskilde
    (55.7090, 9.5360, 0.28, 2.5), (55.4900, 9.4720, 0.25, 2.5),            # Vejle, Kolding
    (55.8610, 9.8500, 0.25, 2.5), (56.1690, 9.5450, 0.25, 2.5),            # Horsens, Silkeborg
    (55.4760, 8.4590, 0.22, 2.5), (56.4600, 10.0360, 0.20, 2.5),           # Esbjerg, Randers
    (56.0390, 12.6130, 0.30, 3.0), (55.9560, 12.2650, 0.22, 3.0),          # Helsingør, Hillerød
    (56.9600, 10.6000, 0.20, 6.0), (57.7250, 10.5850, 0.35, 3.0),          # Kattegat coast, Skagen
]
# Wider, weaker "halo" around each hotspot: suburbs of big cities are pricier than the countryside.
HOTSPOTS += [(la, lo, p * 0.55, r * 3.5) for la, lo, p, r in HOTSPOTS]
_rng = random.Random(3)
WAVES = [(_rng.uniform(0, math.pi), _rng.uniform(4, 25), _rng.uniform(0, 2 * math.pi))
         for _ in range(8)]  # direction, wavelength km, phase


def dist_km(lat1, lon1, lat2, lon2):
    dlat = (lat1 - lat2) * 111.2
    dlon = (lon1 - lon2) * 111.2 * math.cos(math.radians(lat1))
    return math.hypot(dlat, dlon)


def price_field(lat, lon):
    keep = 1.0
    for hlat, hlon, p, r in HOTSPOTS:
        if abs(lat - hlat) > 0.4 or abs(lon - hlon) > 0.7:
            continue
        keep *= 1 - p * math.exp(-(dist_km(lat, lon, hlat, hlon) / r) ** 2)
    hot = 1 - keep
    d_cph = dist_km(lat, lon, *CPH)
    level = 10000 + 24000 * math.exp(-d_cph / 14) + 48000 * hot
    x = lon * 111.2 * math.cos(math.radians(56)); y = lat * 111.2
    wave = sum(math.sin((x * math.cos(a) + y * math.sin(a)) * 2 * math.pi / wl + ph)
               for a, wl, ph in WAVES) / len(WAVES)
    return level * (1 + 0.35 * wave)


def merc(lat, lon):
    R = 6378137.0
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def ring_of(geom):
    coords = geom["coordinates"]
    return coords[0][0] if geom["type"] == "MultiPolygon" else coords[0]


def area_m2(ring):
    """Shoelace area in m² (local equirectangular projection; fine for building footprints)."""
    if len(ring) < 4:
        return 0.0
    lat0 = math.radians(ring[0][1])
    pts = [(p[0] * 111320 * math.cos(lat0), p[1] * 110950) for p in ring]
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:]))) / 2


def centroid(geom):
    coords = geom["coordinates"]
    ring = coords[0][0] if geom["type"] == "MultiPolygon" else coords[0]
    xs = [p[0] for p in ring[:-1]] or [ring[0][0]]
    ys = [p[1] for p in ring[:-1]] or [ring[0][1]]
    return sum(ys) / len(ys), sum(xs) / len(xs)


# Municipality -> DST province (landsdel), and province -> region.
PROVINCES = {
    "Province Byen København": "København Frederiksberg Dragør Tårnby",
    "Province Københavns omegn": "Albertslund Ballerup Brøndby Gentofte Gladsaxe Glostrup Herlev Hvidovre "
                                 "Høje-Taastrup Ishøj Lyngby-Taarbæk Rødovre Vallensbæk",
    "Province Nordsjælland": "Allerød Egedal Fredensborg Frederikssund Furesø Gribskov Halsnæs Helsingør "
                             "Hillerød Hørsholm Rudersdal",
    "Province Bornholm": "Bornholm Christiansø",
    "Province Østsjælland": "Greve Køge Lejre Roskilde Solrød",
    "Province Vest- og Sydsjælland": "Faxe Guldborgsund Holbæk Kalundborg Lolland Næstved Odsherred Ringsted "
                                     "Slagelse Sorø Stevns Vordingborg",
    "Province Fyn": "Assens Faaborg-Midtfyn Kerteminde Langeland Middelfart Nordfyn Nyborg Odense Svendborg Ærø",
    "Province Sydjylland": "Billund Esbjerg Fanø Fredericia Haderslev Kolding Sønderborg Tønder Varde Vejen "
                           "Vejle Aabenraa",
    "Province Østjylland": "Favrskov Hedensted Horsens Norddjurs Odder Randers Samsø Silkeborg Skanderborg "
                           "Syddjurs Aarhus",
    "Province Vestjylland": "Herning Holstebro Ikast-Brande Lemvig Ringkøbing-Skjern Skive Struer Viborg",
    "Province Nordjylland": "Brønderslev Frederikshavn Hjørring Jammerbugt Læsø Mariagerfjord Morsø Rebild "
                            "Thisted Vesthimmerland Aalborg",
}
MUNI_PROVINCE = {m: prov for prov, ms in PROVINCES.items() for m in ms.split()}
PROVINCE_REGION = {
    "Province Byen København": "Region Hovedstaden", "Province Københavns omegn": "Region Hovedstaden",
    "Province Nordsjælland": "Region Hovedstaden", "Province Bornholm": "Region Hovedstaden",
    "Province Østsjælland": "Region Sjælland", "Province Vest- og Sydsjælland": "Region Sjælland",
    "Province Fyn": "Region Syddanmark", "Province Sydjylland": "Region Syddanmark",
    "Province Østjylland": "Region Midtjylland", "Province Vestjylland": "Region Midtjylland",
    "Province Nordjylland": "Region Nordjylland",
}
NATIONAL_HOUSE_KRM2 = 18600   # Finans Danmark via Bolius, Q1 2026 (national avg, one-family houses)
CPH_CITY_FLAT_KRM2 = 62000    # approx. level for owner-occupied flats in Byen København (assumption)


def smooth_factor(lat, lon, f, sigma_km=15.0, cell_km=2.0):
    """Spatially smooth per-building factors so region borders don't create steps."""
    lat, lon, f = map(np.asarray, (lat, lon, f))
    x = (lon - 7.5) * 111.2 * math.cos(math.radians(56)) / cell_km
    y = (lat - 54.3) * 111.2 / cell_km
    ix, iy = x.astype(int), y.astype(int)
    W, H = ix.max() + 2, iy.max() + 2
    s = np.zeros((H, W)); c = np.zeros((H, W))
    np.add.at(s, (iy, ix), f); np.add.at(c, (iy, ix), 1)
    from scipy.ndimage import gaussian_filter
    sg = sigma_km / cell_km
    s, c = gaussian_filter(s, sg), gaussian_filter(c, sg)
    return np.where(c[iy, ix] > 0, s[iy, ix] / np.maximum(c[iy, ix], 1e-12), 1.0)


def main(raw, out, calib_path="raw/dst/calibration.json"):
    os.makedirs(out, exist_ok=True)
    calib = json.load(open(calib_path))
    INDEX_BY = calib["index"]

    # Addresses: for labels, municipality and the "only where homes are" mask.
    addr_lat, addr_lon, addr_meta = [], [], []
    with open(os.path.join(raw, "addresses.geojsonseq")) as f:
        for line in f:
            f_ = json.loads(line.lstrip("\x1e"))
            p = f_["properties"]
            if "addr:street" not in p:
                continue
            lon, lat = f_["geometry"]["coordinates"]
            addr_lat.append(lat); addr_lon.append(lon)
            addr_meta.append((f'{p["addr:street"]} {p["addr:housenumber"]}',
                              f'{p.get("addr:postcode", "")} {p.get("addr:city", "")}'.strip(),
                              p.get("addr:municipality", ""), p.get("osak:identifier")))
    print(f"{len(addr_lat)} addresses")

    grid = {}
    for i, (la, lo) in enumerate(zip(addr_lat, addr_lon)):
        grid.setdefault((round(la / 0.0005), round(lo / 0.0008)), []).append(i)

    def nearest_address(lat, lon, max_km=0.06):
        gx, gy = round(lat / 0.0005), round(lon / 0.0008)
        best, best_d = None, max_km
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in grid.get((gx + dx, gy + dy), ()):
                    d = dist_km(lat, lon, addr_lat[i], addr_lon[i])
                    if d < best_d:
                        best, best_d = i, d
        return best

    # Land-use lookup (from prep_landuse.py) to avoid counting factories / farm buildings as homes.
    lu = np.load(os.path.join(out, "landuse_raster.npz"))
    LUT, LW0, LN0, LRES = lu["lut"], float(lu["W0"]), float(lu["N0"]), float(lu["res"])

    def landuse_at(lat, lon):
        x, y = int((lon - LW0) / LRES), int((LN0 - lat) / (LRES * 0.56))
        return int(LUT[y, x]) if 0 <= y < LUT.shape[0] and 0 <= x < LUT.shape[1] else 0

    # Real homes from BBR, where loaded (municipality names as in OSM's addr:municipality).
    bbr_path = os.path.join(out, "bbr_homes.csv")
    bbr = list(csv.DictReader(open(bbr_path, encoding="utf-8"))) if os.path.exists(bbr_path) else []
    bbr_munis = {r["municipality_name"] for r in bbr}
    print(f"{len(bbr)} BBR homes replace OSM guesses in: {sorted(bbr_munis) or 'none'}")

    # ---- Pass 1: place buildings, model price level -------------------------------------------
    B = []  # (lat, lon, t, levels, label, pc, province, base, real BBR facts or None)
    n_inferred = n_replaced = 0
    with open(os.path.join(raw, "res_buildings.geojsonseq")) as f:
        for line in f:
            f_ = json.loads(line.lstrip("\x1e"))
            tags = f_["properties"]
            kind = tags.get("building")
            try:
                lat, lon = centroid(f_["geometry"])
            except (IndexError, KeyError, ZeroDivisionError, TypeError):
                continue
            if kind == "yes":
                # Untyped building: treat as a home only if it has an address right at it and a
                # plausible footprint. Small -> house, large -> apartment building. (Inferred!)
                if tags.get("amenity") or tags.get("shop") or tags.get("office"):
                    continue
                a = area_m2(ring_of(f_["geometry"]))
                if not 50 <= a <= 3000:
                    continue
                code = landuse_at(lat, lon)
                if code == 3 or (code == 2 and a >= 350):
                    continue  # industrial area, or a large building on a farm (barn)
                # Long terraces / blocks: the door can be far from the centre, so allow more distance
                # for bigger footprints (12 m + half the building's width).
                ai = nearest_address(lat, lon, max_km=0.012 + 0.0005 * math.sqrt(a))
                if ai is None:
                    continue
                t = 0 if a < 350 else 2
                n_inferred += 1
            else:
                t = TYPE.get(kind, 0)
                ai = nearest_address(lat, lon)
                if ai is None:
                    continue
            label, pc, muni, _ = addr_meta[ai]
            if muni in bbr_munis:
                n_replaced += 1
                continue  # BBR has the real homes here
            try:
                levels = max(1, min(12, int(float(tags.get("building:levels", 4)))))
            except ValueError:
                levels = 4
            B.append((lat, lon, t, levels, label, pc, MUNI_PROVINCE.get(muni), price_field(lat, lon), None))
    if bbr:
        by_osak = {m[3]: i for i, m in enumerate(addr_meta) if m[2] in bbr_munis and m[3]}
        n_labelled = 0
        for r in bbr:
            lat, lon = float(r["lat"]), float(r["lon"])
            ai = by_osak.get(r["address_access_id"])  # BBR's husnummer = the DAR id OSM imported
            if ai is None:
                ai = nearest_address(lat, lon, max_km=0.1)
            if ai is None:
                label, pc = "Address unknown", ""
            else:
                label, pc = addr_meta[ai][0], addr_meta[ai][1]
                n_labelled += 1
            facts = {"units": max(1, int(r["dwelling_units"] or 1)), "m2": int(r["residential_area_m2"] or 0),
                     "year": int(r["year_built"]) if r["year_built"] else None}
            # Buildings with another main use (e.g. shops below flats) have no home kind: go by units.
            t = BBR_KIND.get(r["home_kind"], 2 if facts["units"] > 2 else 0)
            levels = max(1, min(12, int(r["floors"] or (4 if t == 2 else 1))))
            B.append((lat, lon, t, levels, label, pc, MUNI_PROVINCE.get(r["municipality_name"]),
                      price_field(lat, lon), facts))
        print(f"  BBR: {len(bbr)} homes added ({n_labelled} with address), {n_replaced} OSM buildings dropped")
    print(f"{len(B)} buildings placed ({n_inferred} inferred from building=yes); "
          f"{sum(b[6] is None for b in B)} without known municipality")

    # ---- Calibration to DST ---------------------------------------------------------------------
    lat = np.array([b[0] for b in B]); lon = np.array([b[1] for b in B])
    t_arr = np.array([b[2] for b in B]); base = np.array([b[7] for b in B])
    region = np.array([PROVINCE_REGION.get(b[6], "") for b in B])
    house = t_arr != 2
    # Region factor (houses): match DST's ratio of regional to national average sale price.
    avg = calib["avg_price_k"]
    nat_model = base[house].mean()
    factor = np.ones(len(B))
    for reg in set(region) - {""}:
        target = avg.get(f"{reg}|house")
        sel = house & (region == reg)
        if target and sel.any():
            factor[region == reg] = (target / avg["All Denmark|house"]) / (base[sel].mean() / nat_model)
    factor = smooth_factor(lat, lon, factor)
    level = base * factor
    # Absolute anchors.
    level[house] *= NATIONAL_HOUSE_KRM2 / level[house].mean()
    prov = np.array([b[6] or "" for b in B])
    cph_flats = (~house) & (prov == "Province Byen København")
    flat_scale = CPH_CITY_FLAT_KRM2 / level[cph_flats].mean() if cph_flats.any() else 1.0
    level[~house] *= flat_scale
    for reg in sorted(set(region) - {""}):
        sel = house & (region == reg)
        print(f"  {reg}: houses {int(level[sel].mean())} kr/m² (n={sel.sum()}), "
              f"factor {factor[region == reg].mean():.2f}")

    # ---- Pass 2: simulate sales with the real provincial price index -----------------------------
    sale_x, sale_y, sale_v, sale_t = [], [], [], []
    home_x, home_y, home_t = [], [], []   # every home, sold recently or not (for where colour goes)
    n_s = 0
    with open(os.path.join(out, "homes.geojsonseq"), "w") as fo:
        for k, (la, lo, t, levels, label, pc, province, _, facts) in enumerate(B):
            idx = INDEX_BY.get(province or "All Denmark", INDEX_BY["All Denmark"])
            idx = idx.get("flat" if t == 2 else "house") or INDEX_BY["All Denmark"]["flat" if t == 2 else "house"]
            if t == 2:
                if facts:  # real number of flats and average flat size from BBR
                    units = max(1, min(60, facts["units"]))
                    avg_m2 = facts["m2"] / facts["units"] if facts["m2"] else 75
                    sizes = lambda: int(max(20, random.gauss(avg_m2, avg_m2 * 0.2)))
                else:
                    units = max(4, min(48, levels * random.randint(2, 6)))
                    sizes = lambda: int(random.triangular(38, 160, 75))
                specs = [(sizes(), random.randint(0, levels - 1))
                         for _ in range(max(1, int(units * random.uniform(0.5, 1.1))))]
            else:
                m2 = (facts["m2"] if facts and 20 <= facts["m2"] <= 1000
                      else int(random.triangular(70, 260, 140 if t == 0 else 110)))
                specs = [(m2, None)] * random.choices([1, 2, 3, 4], weights=[45, 35, 15, 5])[0]
            recs = []
            for m2, floor in specs:
                y = random.choice(YEARS)
                mo = random.randint(1, 12 if y < 2026 else 11)
                yi = idx.get(str(y), INDEX[y])
                ppm2 = level[k] * yi * (1 + 0.03 * floor if floor else 1) * random.gauss(1, 0.08)
                recs.append([y, mo, int(round(ppm2 * m2, -4)), m2] + ([floor] if floor is not None else []))
            recs.sort()
            x, yv = merc(la, lo)
            home_x.append(x); home_y.append(yv); home_t.append(t)
            # Surface + dot colour use sales from SURFACE_YEARS, converted to 2026 price level with the
            # province's DST index, so a 2021 sale in Copenhagen isn't read as today's price.
            recent = [r[2] / r[3] / idx.get(str(r[0]), INDEX[r[0]])
                      for r in recs if SURFACE_YEARS[0] <= r[0] <= SURFACE_YEARS[1]]
            for v in recent:
                sale_x.append(x); sale_y.append(yv); sale_v.append(v); sale_t.append(t)
            props = {"t": t, "a": label, "pc": pc, "s": json.dumps(recs, separators=(",", ":")),
                     "n": len(recs)}
            if facts:  # real building facts from BBR
                props.update({"src": "BBR", "u": facts["units"], "m": facts["m2"]})
                if facts["year"]:
                    props["y"] = facts["year"]
            if recent:
                props["v"] = int(sum(recent) / len(recent))
            fo.write(json.dumps({"type": "Feature", "properties": props,
                                 "geometry": {"type": "Point", "coordinates": [round(lo, 6), round(la, 6)]}},
                                ensure_ascii=False, separators=(",", ":")) + "\n")
            n_s += len(recs)

    ax, ay = zip(*(merc(la, lo) for la, lo in zip(addr_lat, addr_lon)))
    np.savez_compressed(os.path.join(out, "surface_input.npz"),
                        sale_x=np.array(sale_x), sale_y=np.array(sale_y),
                        sale_v=np.array(sale_v, dtype=np.float32), sale_t=np.array(sale_t, dtype=np.int8),
                        addr_x=np.array(ax), addr_y=np.array(ay),
                        home_x=np.array(home_x), home_y=np.array(home_y), home_t=np.array(home_t, dtype=np.int8))
    print(f"{len(B)} buildings, {n_s} simulated sales ({len(sale_v)} in {SURFACE_YEARS})")


if __name__ == "__main__":
    main(*sys.argv[1:])
