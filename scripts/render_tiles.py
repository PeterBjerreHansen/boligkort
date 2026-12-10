"""Pre-render the smoothed price surface as map tiles (WebP, XYZ scheme) for all of Denmark.

Usage: .venv/bin/python -I scripts/render_tiles.py build/dk/surface_input.npz site/tiles/price [zmin] [zmax] [type]
  type: all | house | apt   (default all)

Same method as the browser version:
  * multi-scale kernel average of kr/m² (wide scales first, finer detail only where enough sales)
  * zoom <= 10: soft mask from address points
  * zoom >= 11: sharp edges from OSM residential/farmyard areas, plus clusters of homes outside them
    (never on parks, industry, forest or fields)
"""
import math
import os
import shutil
import sys
import pickle
from multiprocessing import get_context

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt

R = 6378137.0
WORLD = 2 * math.pi * R
TILE = 256
BLOCK = 8                      # tiles per block side
SIGMA_BY_Z = {10: 300, 11: 210, 12: 130, 13: 80, 14: 60}   # metres; zooms <= 10 use 300
CRISP_FROM_Z = 6              # from this zoom: sharp edges from OSM residential areas
SS = 2                         # supersampling for anti-aliased polygon edges
FALLBACK_M = 30                # kernel for 'there is a home here' outside residential areas
# Continuous colour scale (kr/m²), interpolated in log space between these anchors — must match site/index.html
ANCHORS = np.array([8000, 10000, 12500, 15000, 17500, 20000, 23000, 26000, 30000, 35000, 40000, 47000, 55000, 65000, 80000])
LOG_ANCHORS = np.log(ANCHORS)
COLORS = np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in
                   ['#5e3c99', '#3f4fb0', '#2f7ec2', '#2aa0b8', '#3fb59a', '#7cc98a', '#b9df8b', '#e8f19a',
                    '#fde58b', '#fdc26a', '#f99a55', '#ef6a4a', '#d83f4a', '#b2254f', '#7d1450']], dtype=np.float32)
ALPHA = 235                    # nearly opaque (dark basemap, Housemetric-style)
VORONOI_FROM_Z = 12            # from this zoom: each pixel takes the value of the nearest home (flat patches)

D = {}
LU = {}   # land-use polygons (prep_landuse.py), loaded in the parent and shared with forked workers


def poly_mask(kind, X0, Y0, S, z):
    """Anti-aliased coverage (0..1) of land-use polygons over an S×S pixel window at (X0, Y0)."""
    L = LU[kind]
    scale = TILE * 2 ** z / WORLD
    xmin, xmax = X0 / scale - WORLD / 2, (X0 + S) / scale - WORLD / 2
    ymax, ymin = WORLD / 2 - Y0 / scale, WORLD / 2 - (Y0 + S) / scale
    bb = L["bbox"]
    idx = np.nonzero((bb[:, 2] >= xmin) & (bb[:, 0] <= xmax) & (bb[:, 3] >= ymin) & (bb[:, 1] <= ymax))[0]
    img = Image.new("L", (S * SS, S * SS), 0)
    if len(idx) == 0:
        return np.zeros((S, S), np.float32)
    draw = ImageDraw.Draw(img)
    for i in idx:
        for k, r in enumerate(L["rings"][i]):
            px = ((r[:, 0] + WORLD / 2) * scale - X0) * SS
            py = ((WORLD / 2 - r[:, 1]) * scale - Y0) * SS
            draw.polygon(list(zip(px.tolist(), py.tolist())), fill=255 if k == 0 else 0)
    img = img.resize((S, S), Image.BOX)
    return np.asarray(img, np.float32) / 255


def init(npz_path, type_):
    d = np.load(npz_path)
    keep = np.ones(len(d["sale_v"]), bool)
    if type_ == "house":
        keep = d["sale_t"] != 2
    elif type_ == "apt":
        keep = d["sale_t"] == 2
    hk = np.ones(len(d["home_t"]), bool)
    if type_ == "house":
        hk = d["home_t"] != 2
    elif type_ == "apt":
        hk = d["home_t"] == 2
    D.update(sx=d["sale_x"][keep], sy=d["sale_y"][keep], sv=d["sale_v"][keep],
             ax=d["addr_x"], ay=d["addr_y"], hx=d["home_x"][hk], hy=d["home_y"][hk])


def to_px(x, y, z):
    scale = TILE * 2 ** z / WORLD
    return (x + WORLD / 2) * scale, (WORLD / 2 - y) * scale


def box1d(a, r, axis):
    pad = [(0, 0), (0, 0)]
    pad[axis] = (r + 1, r)
    c = np.cumsum(np.pad(a, pad), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def gauss(a, sigma_px):
    if sigma_px < 0.6:
        return a.copy()
    r = max(1, round((math.sqrt(4 * sigma_px ** 2 + 1) - 1) / 2))
    out = a
    for _ in range(3):
        out = box1d(box1d(out, r, 1), r, 0)
    return out


def grid_sum(px, py, w, X0, Y0, S):
    ix = np.floor(px - X0).astype(np.int64)
    iy = np.floor(py - Y0).astype(np.int64)
    ok = (ix >= 0) & (ix < S) & (iy >= 0) & (iy < S)
    flat = iy[ok] * S + ix[ok]
    weights = None if w is None else w[ok]
    return np.bincount(flat, weights=weights, minlength=S * S).reshape(S, S).astype(np.float32)


def render_block(args):
    z, tx0, ty0, out_dir = args
    m_per_px = WORLD * math.cos(math.radians(56)) / (TILE * 2 ** z)
    sigma_m = max(SIGMA_BY_Z.get(z, 260 if z < 10 else 70), 1.5 * m_per_px)
    scales_m = [min(sigma_m * f, 1600) for f in (8, 4, 2, 1)]
    crisp = z >= CRISP_FROM_Z
    mask_m = 30 if crisp else max(min(90, max(35, 0.35 * sigma_m)), 0.8 * m_per_px)
    margin = int(math.ceil(3 * max(scales_m) / m_per_px)) + 2
    core = BLOCK * TILE
    S = core + 2 * margin
    X0, Y0 = tx0 * TILE - margin, ty0 * TILE - margin

    apx, apy = to_px(D["ax"], D["ay"], z)
    in_core = (apx >= X0 + margin) & (apx < X0 + margin + core) & (apy >= Y0 + margin) & (apy < Y0 + margin + core)
    if not in_core.any():
        return 0
    spx, spy = to_px(D["sx"], D["sy"], z)
    sel = (spx >= X0) & (spx < X0 + S) & (spy >= Y0) & (spy < Y0 + S)
    if not sel.any():
        return 0

    total = grid_sum(spx[sel], spy[sel], D["sv"][sel], X0, Y0, S)
    count = grid_sum(spx[sel], spy[sel], None, X0, Y0, S)
    avg = np.zeros((S, S), np.float32)
    have = np.zeros((S, S), bool)
    for sc in scales_m:
        sp = sc / m_per_px
        s, c = gauss(total, sp), gauss(count, sp)
        valid = c > 1e-9
        v = np.where(valid, s / np.where(valid, c, 1), 0)
        e = c * (2 * math.pi * sp * sp)
        if not have.any():
            avg = v; have = valid
        else:
            conf = e / (e + 6)
            upd = valid & have
            avg = np.where(upd, avg + conf * (v - avg), np.where(valid, v, avg))
            have |= valid

    hpx, hpy = to_px(D["hx"], D["hy"], z)
    hsel = (hpx >= X0) & (hpx < X0 + S) & (hpy >= Y0) & (hpy < Y0 + S)
    homes_g = grid_sum(hpx[hsel], hpy[hsel], None, X0, Y0, S)
    aselx = (apx >= X0) & (apx < X0 + S) & (apy >= Y0) & (apy < Y0 + S)
    homes = grid_sum(apx[aselx], apy[aselx], None, X0, Y0, S)
    msp = mask_m / m_per_px
    he = gauss(homes, msp) * (2 * math.pi * max(msp, 0.6) ** 2)
    if not crisp:
        a = np.clip((he - 0.15) / 1.6, 0, 1)
        a = a * a * (3 - 2 * a)
    else:
        # Sharp version: coloured inside OSM residential/farmyard areas; elsewhere (e.g. city
        # centres mapped as retail/commercial) only where homes were actually sold nearby, with a
        # hard, anti-aliased edge, and never on green/open land (parks, forest, fields).
        sl = slice(margin, margin + core)
        a = np.zeros((S, S), np.float32)
        pos = poly_mask("pos", X0 + margin, Y0 + margin, core, z)
        neg = poly_mask("neg", X0 + margin, Y0 + margin, core, z)
        # Outside mapped residential areas: a plot around every home (sold recently or not).
        # ~45 m radius normally; ~25 m on farmland/forest/parks so isolated houses don't bleed out.
        fsp = max(FALLBACK_M / m_per_px, 0.6)
        hn = gauss(homes_g, fsp)[sl, sl] * (2 * math.pi * fsp * fsp)
        # Isolated houses on farmland/forest get a tight plot; clusters of homes (e.g. estates where
        # OSM only maps lawns as grass/meadow) get the full area even on 'green' land use.
        csp = max(90 / m_per_px, 0.6)
        cluster = np.clip((gauss(homes_g, csp)[sl, sl] * (2 * math.pi * csp * csp) - 2) / 3, 0, 1)
        green = neg * (1 - cluster)
        fb = np.maximum(np.clip((hn - 0.32) / 0.12, 0, 1) * (1 - green), np.clip((hn - 0.68) / 0.12, 0, 1))
        a[sl, sl] = np.maximum(pos, fb)
    a[~have] = 0

    if z >= VORONOI_FROM_Z and (homes_g > 0).any():
        _, (iy, ix) = distance_transform_edt(homes_g == 0, return_indices=True)
        avg = avg[iy, ix]
    rgb = np.stack([np.interp(np.log(np.maximum(avg, 1)), LOG_ANCHORS, COLORS[:, k]) for k in range(3)], axis=-1)
    img = np.concatenate([rgb, (a * ALPHA)[..., None]], axis=-1)
    img = np.clip(img[margin:margin + core, margin:margin + core], 0, 255).astype(np.uint8)

    written = 0
    for j in range(BLOCK):
        for i in range(BLOCK):
            t = img[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE]
            if t[..., 3].max() == 0:
                continue
            d = os.path.join(out_dir, str(z), str(tx0 + i))
            os.makedirs(d, exist_ok=True)
            Image.fromarray(t, "RGBA").save(os.path.join(d, f"{ty0 + j}.webp"), "WEBP", quality=82, method=4)
            written += 1
    return written


def main(npz_path, out_dir, zmin=6, zmax=13, type_="all"):
    zmin, zmax = int(zmin), int(zmax)
    d = np.load(npz_path)
    ax, ay = d["addr_x"], d["addr_y"]
    # Optional BBOX=lon0,lat0,lon1,lat1: re-render only that area, in place (for quick previews).
    bbox = os.environ.get("BBOX")
    if bbox:
        lon0, lat0, lon1, lat1 = map(float, bbox.split(","))
        mx = lambda lon: R * math.radians(lon)
        my = lambda lat: R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
        sel = (ax >= mx(lon0)) & (ax <= mx(lon1)) & (ay >= my(lat0)) & (ay <= my(lat1))
        ax, ay = ax[sel], ay[sel]
    elif os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(os.path.dirname(npz_path), "landuse.pkl"), "rb") as f:
        LU.update(pickle.load(f))
    ctx = get_context("fork")  # workers share the land-use polygons without copying
    with ctx.Pool(max(1, (os.cpu_count() or 2) - 1), initializer=init, initargs=(npz_path, type_)) as pool:
        for z in range(zmin, zmax + 1):
            px, py = to_px(ax, ay, z)
            tx_min, tx_max = int(px.min() // TILE), int(px.max() // TILE)
            ty_min, ty_max = int(py.min() // TILE), int(py.max() // TILE)
            jobs = [(z, bx, by, out_dir)
                    for by in range(ty_min - ty_min % BLOCK, ty_max + 1, BLOCK)
                    for bx in range(tx_min - tx_min % BLOCK, tx_max + 1, BLOCK)]
            n = sum(pool.imap_unordered(render_block, jobs))
            print(f"z{z}: {n} tiles ({len(jobs)} blocks)", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
