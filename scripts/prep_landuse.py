"""Prepare OSM land-use polygons for the renderer and the simulation.

Usage: .venv/bin/python -I scripts/prep_landuse.py raw/dk/landuse_all.geojsonseq build/dk

Outputs:
  landuse.pkl         polygons in Web Mercator metres, split into
                        pos: where homes are drawn (landuse=residential, farmyard)
                        neg: green/open land use (parks, forest, fields, cemeteries, ...), where
                             homes are never coloured outside the residential areas
  landuse_raster.npz  coarse lookup raster (lon/lat grid) of land-use class per cell, for build_dk.py:
                        0 none, 1 residential, 2 farmyard, 3 industrial-type, 4 other (green etc.),
                        5 commercial/retail (city centres: shops with flats above)
"""
import json
import math
import os
import pickle
import sys

import numpy as np
from PIL import Image, ImageDraw

R = 6378137.0
POS = {"residential": 1, "farmyard": 2}
WORK = {"industrial", "port", "railway", "military", "quarry", "landfill", "construction", "brownfield"}
MIXED = {"commercial", "retail"}
GRID = dict(W0=7.9, S0=54.5, E0=15.3, N0=57.8, res=0.0005)


def merc(ring):
    a = np.asarray(ring, dtype=np.float64)
    x = R * np.radians(a[:, 0])
    y = R * np.log(np.tan(math.pi / 4 + np.radians(a[:, 1]) / 2))
    return np.stack([x, y], axis=1)


def main(src, out):
    pos, neg = [], []
    g = GRID
    W = int((g["E0"] - g["W0"]) / g["res"]); H = int((g["N0"] - g["S0"]) / (g["res"] * 0.56))
    lut = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(lut)
    feats = []
    for line in open(src):
        f = json.loads(line.lstrip("\x1e"))
        lu = f["properties"].get("landuse")
        if not lu:
            continue  # place=* polygons etc.
        feats.append((lu, f["geometry"]))
    # Draw big/other classes first so residential/farmyard win where they overlap.
    rank = lambda lu: 2 if lu in POS else (1 if lu in WORK or lu in MIXED else 0)
    for lu, geom in sorted(feats, key=lambda kv: rank(kv[0])):
        code = POS.get(lu) or (3 if lu in WORK else 5 if lu in MIXED else 4)
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        for poly in polys:
            if len(poly[0]) < 4:
                continue
            rings = [merc(r) for r in poly if len(r) >= 4]
            outer = rings[0]
            bbox = (outer[:, 0].min(), outer[:, 1].min(), outer[:, 0].max(), outer[:, 1].max())
            if lu in POS:
                pos.append((bbox, rings))
            elif lu not in WORK and lu not in MIXED:
                neg.append((bbox, rings))
            xy = [((c[0] - g["W0"]) / g["res"], (g["N0"] - c[1]) / (g["res"] * 0.56)) for c in poly[0]]
            draw.polygon(xy, fill=code)
            for hole in poly[1:]:
                if len(hole) >= 4:
                    draw.polygon([((c[0] - g["W0"]) / g["res"], (g["N0"] - c[1]) / (g["res"] * 0.56))
                                  for c in hole], fill=0)

    def pack(lst):
        return {"bbox": np.array([b for b, _ in lst], dtype=np.float64), "rings": [r for _, r in lst]}

    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "landuse.pkl"), "wb") as fo:
        pickle.dump({"pos": pack(pos), "neg": pack(neg)}, fo, protocol=5)
    np.savez_compressed(os.path.join(out, "landuse_raster.npz"), lut=np.array(lut), **{k: np.float64(v) for k, v in g.items()})
    print(f"{len(pos)} residential/farmyard polygons, {len(neg)} green/open land-use polygons")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
