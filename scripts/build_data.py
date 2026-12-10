"""Build the demo dataset: real OSM buildings/addresses in Copenhagen + SIMULATED sales.

Usage: python3 -I scripts/build_data.py raw/osm_buildings.json raw/osm_addresses.json site/data.json

Everything about prices here is made up: a smooth, continuous price field (see price_field)
plus per-sale noise. Swap this script for a real pipeline once real sales data is available.
"""
import json
import math
import random
import sys
from collections import defaultdict

random.seed(42)

# Rough price index, 2026 = 1.0 (simulated, loosely shaped like the Copenhagen market).
INDEX = {2008: .50, 2009: .43, 2010: .44, 2011: .42, 2012: .41, 2013: .45, 2014: .50,
         2015: .56, 2016: .62, 2017: .68, 2018: .71, 2019: .73, 2020: .78, 2021: .90,
         2022: .88, 2023: .85, 2024: .89, 2025: .95, 2026: 1.0}
YEARS = sorted(INDEX)

CENTER = (55.6795, 12.5850)  # Kongens Nytorv
TYPE = {"detached": 0, "house": 0, "villa": 0, "bungalow": 0, "semidetached_house": 1,
        "terrace": 1, "apartments": 2, "residential": 2}


def dist_km(a, b):
    dlat = (a[0] - b[0]) * 111.2
    dlon = (a[1] - b[1]) * 111.2 * math.cos(math.radians(a[0]))
    return math.hypot(dlat, dlon)


# Continuous price field (kr/m², 2026). No municipality steps, no grid-based noise:
# soft "hotspots" + a broad centre gradient + a few smooth waves in random directions.
HOTSPOTS = [  # lat, lon, strength 0..1, radius km
    (55.6785, 12.5300, 0.85, 1.6),   # Frederiksberg
    (55.6810, 12.5830, 0.80, 1.4),   # Indre By
    (55.7000, 12.5800, 0.75, 1.8),   # Østerbro
    (55.7300, 12.5750, 0.70, 2.2),   # Hellerup coast
    (55.6650, 12.5800, 0.55, 1.2),   # Islands Brygge / Christianshavn
]
_rng = random.Random(3)
WAVES = [(_rng.uniform(0, math.pi), _rng.uniform(1.5, 5.0), _rng.uniform(0, 2 * math.pi))
         for _ in range(6)]  # direction, wavelength km, phase


def price_field(lat, lon):
    x = (lon - CENTER[1]) * 111.2 * math.cos(math.radians(CENTER[0]))
    y = (lat - CENTER[0]) * 111.2
    keep = 1.0
    for hlat, hlon, p, r in HOTSPOTS:
        d = dist_km((lat, lon), (hlat, hlon))
        keep *= 1 - p * math.exp(-(d / r) ** 2)
    hot = 1 - keep                                   # 0..~1, soft union of hotspots
    d_center = math.hypot(x, y)
    level = 30000 + 52000 * hot + 15000 * math.exp(-d_center / 6)
    wave = sum(math.sin((x * math.cos(a) + y * math.sin(a)) * 2 * math.pi / wl + ph)
               for a, wl, ph in WAVES) / len(WAVES)
    return level * (1 + 0.25 * wave)


def main(buildings_path, addresses_path, out_path):
    buildings = json.load(open(buildings_path))["elements"]
    addresses = json.load(open(addresses_path))["elements"]

    # Grid index of address points for nearest-address lookup.
    grid = defaultdict(list)
    for a in addresses:
        grid[(round(a["lat"] / 0.0005), round(a["lon"] / 0.0008))].append(a)

    def nearest_address(lat, lon):
        gx, gy = round(lat / 0.0005), round(lon / 0.0008)
        best, best_d = None, 0.06  # max 60 m
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for a in grid.get((gx + dx, gy + dy), ()):
                    d = dist_km((lat, lon), (a["lat"], a["lon"]))
                    if d < best_d:
                        best, best_d = a, d
        return best

    out, n_sales = [], 0
    for b in buildings:
        lat, lon = b["center"]["lat"], b["center"]["lon"]
        tags = b["tags"]
        t = TYPE.get(tags.get("building"), 0)
        addr = nearest_address(lat, lon)
        if addr is None:
            continue  # keep the demo clean: only buildings we can label
        at = addr["tags"]
        label = f'{at["addr:street"]} {at["addr:housenumber"]}'
        postcode = f'{at.get("addr:postcode", "")} {at.get("addr:city", "")}'.strip()

        base = price_field(lat, lon) * (1.05 if t == 2 else 0.92)

        sales = []
        if t == 2:  # apartment building: several units
            try:
                levels = max(1, min(12, int(float(tags.get("building:levels", 4)))))
            except ValueError:
                levels = 4
            units = max(4, min(48, levels * random.randint(2, 6)))
            n = max(1, int(units * random.uniform(0.5, 1.1)))
            for _ in range(n):
                m2 = int(random.triangular(38, 160, 75))
                floor = random.randint(0, max(0, levels - 1))
                sales.append((m2, floor))
        else:
            m2 = int(random.triangular(70, 260, 140 if t == 0 else 110))
            n = random.choices([1, 2, 3, 4], weights=[45, 35, 15, 5])[0]
            sales = [(m2, None)] * n

        recs = []
        for m2, floor in sales:
            y = random.choice(YEARS)
            mo = random.randint(1, 12 if y < 2026 else 11)
            unit = 1 + (0.03 * floor if floor else 0)
            ppm2 = base * INDEX[y] * unit * random.gauss(1, 0.08)
            price = int(round(ppm2 * m2, -4))
            recs.append([y, mo, price, m2] + ([floor] if floor is not None else []))
        recs.sort()
        n_sales += len(recs)
        out.append([round(lat, 6), round(lon, 6), t, label, postcode, recs])

    # Address points (rounded to ~1 m, delta from a base) mark where buildings are; used as the
    # map's "only colour where homes are" mask. Flat list: [dlat0, dlon0, dlat1, dlon1, ...].
    base = (55.0, 12.0)
    mask = []
    for a in addresses:
        mask += [round((a["lat"] - base[0]) * 1e5), round((a["lon"] - base[1]) * 1e5)]

    json.dump({"note": "Buildings and addresses: (c) OpenStreetMap contributors, ODbL. "
                       "ALL SALES AND PRICES ARE SIMULATED.",
               "years": [YEARS[0], YEARS[-1]], "b": out,
               "maskBase": base, "mask": mask},
              open(out_path, "w"), separators=(",", ":"), ensure_ascii=False)
    print(f"{len(out)} buildings, {n_sales} simulated sales -> {out_path}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
