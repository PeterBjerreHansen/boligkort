"""Pack each rendered tile folder into one PMTiles archive, for hosting on object storage (R2).

Usage: .venv/bin/python -I scripts/pack_tiles.py [site/tiles] [site/pmtiles]

A PMTiles file holds all tiles of a layer plus an index; the map fetches single tiles from it
with HTTP range requests, so tens of thousands of small files become four uploads. Identical
tiles (e.g. solid colour inside cities) are stored once.

  price/, price-house/, price-apt/   WebP raster   -> price.pmtiles, price-house.pmtiles, ...
  homes/                             vector (MVT)  -> homes.pmtiles (gzip, as MapLibre expects)
"""
import gzip
import json
import os
import sys
import time

from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer

BOUNDS = (7.8, 54.5, 15.3, 57.8)   # Denmark incl. Bornholm, lon/lat
CENTER = (10.9, 56.05, 7)
LAYERS = {
    "price": ("webp", TileType.WEBP, Compression.NONE),
    "price-house": ("webp", TileType.WEBP, Compression.NONE),
    "price-apt": ("webp", TileType.WEBP, Compression.NONE),
    "homes": ("pbf", TileType.MVT, Compression.GZIP),
}


def tiles_in(folder, ext):
    for z in os.listdir(folder):
        if not z.isdigit():
            continue
        for x in os.listdir(os.path.join(folder, z)):
            if not x.isdigit():
                continue
            for name in os.listdir(os.path.join(folder, z, x)):
                if name.endswith("." + ext):
                    yield int(z), int(x), int(name.split(".")[0])


def pack(src, dst, ext, tile_type, compression, version):
    t0 = time.time()
    tiles = sorted(tiles_in(src, ext), key=lambda zxy: zxy_to_tileid(*zxy))  # clustered order
    tmp = dst + ".tmp"
    with open(tmp, "wb") as f:
        writer = Writer(f)
        for z, x, y in tiles:
            data = open(os.path.join(src, str(z), str(x), f"{y}.{ext}"), "rb").read()
            if compression == Compression.GZIP and data[:2] != b"\x1f\x8b":
                data = gzip.compress(data, mtime=0)
            writer.write_tile(zxy_to_tileid(z, x, y), data)
        header = {
            "tile_type": tile_type, "tile_compression": compression,
            "min_lon_e7": int(BOUNDS[0] * 1e7), "min_lat_e7": int(BOUNDS[1] * 1e7),
            "max_lon_e7": int(BOUNDS[2] * 1e7), "max_lat_e7": int(BOUNDS[3] * 1e7),
            "center_lon_e7": int(CENTER[0] * 1e7), "center_lat_e7": int(CENTER[1] * 1e7),
            "center_zoom": CENTER[2],
        }
        metadata = {"name": f"boligkort {os.path.basename(src)}", "version": version,
                    "attribution": "BBR, Vurderingsstyrelsen, Danmarks Statistik, OpenStreetMap"}
        if tile_type == TileType.MVT:
            metadata["vector_layers"] = [{"id": "homes", "fields": {}}]
        writer.finalize(header, metadata)
    os.replace(tmp, dst)
    print(f"{dst}: {len(tiles)} tiles, {os.path.getsize(dst) / 1e6:.0f} MB, {time.time() - t0:.0f}s")


def main(src="site/tiles", out="site/pmtiles"):
    os.makedirs(out, exist_ok=True)
    version = open(os.path.join(src, "version.txt")).read().strip()
    for name, (ext, tile_type, compression) in LAYERS.items():
        pack(os.path.join(src, name), os.path.join(out, f"{name}.pmtiles"), ext, tile_type, compression, version)
    # The page reads this to bust caches after a re-render; uploaded next to the archives.
    json.dump({"version": version}, open(os.path.join(out, "version.json"), "w"))


if __name__ == "__main__":
    main(*sys.argv[1:])
