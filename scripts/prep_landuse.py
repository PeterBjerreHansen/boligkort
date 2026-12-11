"""Prepare OSM land-use polygons for the tile renderer.

Usage: .venv/bin/python -I scripts/prep_landuse.py raw/dk/landuse_all.geojsonseq build/map

Output: landuse.pkl, polygons in Web Mercator metres, split into
  pos: where homes are drawn with sharp edges (landuse=residential, farmyard)
  neg: green/open land use (parks, forest, fields, cemeteries, ...), where isolated homes outside
       residential areas only get a small plot of colour
Industrial and commercial areas are in neither: city centres mapped as retail still get colour
around the homes BBR has there.
"""
import json
import math
import os
import pickle
import sys

import numpy as np

R = 6378137.0
POS = {"residential", "farmyard"}
WORK = {"industrial", "port", "railway", "military", "quarry", "landfill", "construction", "brownfield"}
MIXED = {"commercial", "retail"}


def merc(ring):
    a = np.asarray(ring, dtype=np.float64)
    x = R * np.radians(a[:, 0])
    y = R * np.log(np.tan(math.pi / 4 + np.radians(a[:, 1]) / 2))
    return np.stack([x, y], axis=1)


def main(src, out):
    pos, neg = [], []
    for line in open(src, encoding="utf-8"):
        f = json.loads(line.lstrip("\x1e"))
        lu = f["properties"].get("landuse")
        if not lu or lu in WORK or lu in MIXED:
            continue
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        for poly in polys:
            rings = [merc(r) for r in poly if len(r) >= 4]
            if not rings:
                continue
            outer = rings[0]
            bbox = (outer[:, 0].min(), outer[:, 1].min(), outer[:, 0].max(), outer[:, 1].max())
            (pos if lu in POS else neg).append((bbox, rings))

    def pack(lst):
        return {"bbox": np.array([b for b, _ in lst], dtype=np.float64), "rings": [r for _, r in lst]}

    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "landuse.pkl"), "wb") as fo:
        pickle.dump({"pos": pack(pos), "neg": pack(neg)}, fo, protocol=5)
    print(f"{len(pos)} residential/farmyard polygons, {len(neg)} green/open land-use polygons")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
