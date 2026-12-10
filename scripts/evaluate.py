"""Holdout test of the smoothed price estimate.

Hide 10 % of the 2021–26 sales, estimate kr/m² at their locations from the remaining 90 % with the
same multi-scale smoothing as the map, and report the error. Lets us tune the smoothing.

Usage: .venv/bin/python -I scripts/evaluate.py build/dk/surface_input.npz
"""
import math
import sys

import numpy as np

sys.path.insert(0, "scripts")
from render_tiles import gauss, grid_sum, to_px, WORLD, TILE  # noqa: E402

AREAS = {  # lon/lat boxes with a mix of city and suburb
    "Copenhagen": (12.40, 55.60, 12.65, 55.80),
    "Aarhus": (10.05, 56.08, 10.30, 56.25),
    "Odense": (10.25, 55.33, 10.50, 55.45),
    "Rural Vestjylland": (8.30, 56.00, 9.00, 56.40),
}


def estimate(px_tr, py_tr, v_tr, px_te, py_te, z, sigma_m, conf_k, multiscale=True):
    m_per_px = WORLD * math.cos(math.radians(56)) / (TILE * 2 ** z)
    scales = [min(sigma_m * f, 1600) for f in (8, 4, 2, 1)] if multiscale else [sigma_m]
    margin = int(3 * max(scales) / m_per_px) + 2
    X0, Y0 = min(px_tr.min(), px_te.min()) - margin, min(py_tr.min(), py_te.min()) - margin
    S = int(max(px_tr.max(), px_te.max()) - X0 + margin)
    S = max(S, int(max(py_tr.max(), py_te.max()) - Y0 + margin))
    total = grid_sum(px_tr, py_tr, v_tr, X0, Y0, S)
    count = grid_sum(px_tr, py_tr, None, X0, Y0, S)
    avg = None
    for sc in scales:
        sp = sc / m_per_px
        s, c = gauss(total, sp), gauss(count, sp)
        valid = c > 1e-9
        v = np.where(valid, s / np.where(valid, c, 1), np.nan)
        if avg is None:
            avg = v
        else:
            e = c * 2 * math.pi * sp * sp
            conf = e / (e + conf_k)
            avg = np.where(valid & ~np.isnan(avg), avg + conf * (v - avg), np.where(valid, v, avg))
    ix = np.clip((px_te - X0).astype(int), 0, S - 1)
    iy = np.clip((py_te - Y0).astype(int), 0, S - 1)
    return avg[iy, ix]


def main(npz):
    d = np.load(npz)
    lon = np.degrees(d["sale_x"] / 6378137.0)
    lat = np.degrees(2 * np.arctan(np.exp(d["sale_y"] / 6378137.0)) - math.pi / 2)
    rng = np.random.default_rng(0)
    configs = [("single σ=110", dict(sigma_m=110, conf_k=6, multiscale=False)),
               ("single σ=300", dict(sigma_m=300, conf_k=6, multiscale=False)),
               ("multi σ=110 k=3", dict(sigma_m=110, conf_k=3)),
               ("multi σ=110 k=6 (map)", dict(sigma_m=110, conf_k=6)),
               ("multi σ=110 k=12", dict(sigma_m=110, conf_k=12)),
               ("multi σ=70 k=6", dict(sigma_m=70, conf_k=6)),
               ("multi σ=170 k=6", dict(sigma_m=170, conf_k=6))]
    print(f"{'area':<18}{'config':<24}{'median abs err':>15}{'p90 abs err':>13}{'n test':>8}")
    for name, (x0, y0, x1, y1) in AREAS.items():
        sel = (lon >= x0) & (lon <= x1) & (lat >= y0) & (lat <= y1)
        x, y, v = d["sale_x"][sel], d["sale_y"][sel], d["sale_v"][sel]
        test = rng.random(len(v)) < 0.1
        px, py = to_px(x, y, 13)
        for label, cfg in configs:
            est = estimate(px[~test], py[~test], v[~test], px[test], py[test], 13, **cfg)
            err = np.abs(est / v[test] - 1)
            err = err[~np.isnan(err)]
            print(f"{name:<18}{label:<24}{np.median(err) * 100:>14.1f}%{np.percentile(err, 90) * 100:>12.1f}%{len(err):>8}")
        print()


if __name__ == "__main__":
    main(sys.argv[1])
