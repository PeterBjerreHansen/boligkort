"""Predict kr/m² for every home from nearby homes that have their own public valuation, and
score the method on areas it has not seen.

Method: a distance-weighted average of log(kr/m²) over the K nearest valued *buildings* of the
same kind (houses, flats or cottages), with a Gaussian kernel whose width adapts to how dense the
neighbourhood is. Buildings rather than homes, so one large block of flats does not outvote the
street around it. Where too few valued buildings of the same kind are near (e.g. a rental block
far from any owner-occupied flats), the prediction falls back to all kinds, shifted by the
province's typical price gap between the kinds.

Houses also get a size and age adjustment: a linear model of log(kr/m²) on log(area), its square
and build-decade, fitted on the training houses, removes those effects before the neighbours are
averaged and adds the house's own back afterwards (bigger houses cost less per m²). On held-out
blocks in Aarhus this cut the typical error for houses from 13% to 11%; for flats it did not
help, so they are averaged as they are. K and the bandwidth were chosen on Aarhus as well.

Output: one row per home and split.
  split = 'final'    every home, predicted from all valued buildings. Fills homes without a
                     valuation (rentals, co-ops, social housing) in fct_home_value.
  split = 'holdout'  valued homes in held-out 2 km blocks (about one block in five), predicted
                     only from buildings outside those blocks, next to a simple baseline (the
                     median kr/m² of the home's kind in its province). Holding out whole blocks
                     rather than random homes keeps a home's own neighbours out of its training
                     data, which is what the method faces when it fills a whole rental estate.
"""
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

K = 64                     # neighbouring buildings
BANDWIDTH_NEIGHBOUR = 12   # kernel width = distance to the 8th neighbour ...
MIN_BANDWIDTH_M = 150      # ... but never narrower than this
FALLBACK_DISTANCE_M = 2500 # same-kind neighbours further away than this: use all kinds instead
BLOCK_M = 2000             # held-out blocks
HOLDOUT_EVERY = 5          # one block in five is held out
KRM2_RANGE = (3000, 250000)
AREA_RANGE = (15, 1000)

KIND_GROUP = {"house": "house", "townhouse": "house", "other_dwelling": "house",
              "apartment": "flat", "dorm": "flat", "institution": "flat", "cottage": "cottage"}


def kernel_average(train_xy, train_y, query_xy, chunk=200_000):
    """Distance-weighted mean of train_y around each query point, plus the bandwidth used.
    Queries run in chunks so memory stays flat for the ~3 million homes in Denmark."""
    k = min(K, len(train_xy))
    tree = cKDTree(train_xy)
    mean = np.empty(len(query_xy))
    bandwidth = np.empty(len(query_xy))
    for start in range(0, len(query_xy), chunk):
        q = query_xy[start:start + chunk]
        dist, idx = tree.query(q, k=k, workers=-1)
        if k == 1:
            dist, idx = dist[:, None], idx[:, None]
        bw = np.maximum(dist[:, min(BANDWIDTH_NEIGHBOUR, k) - 1], MIN_BANDWIDTH_M)
        w = np.exp(-0.5 * (dist / bw[:, None]) ** 2) + 1e-12
        mean[start:start + chunk] = (w * train_y[idx]).sum(1) / w.sum(1)
        bandwidth[start:start + chunk] = bw
    return mean, bandwidth


def fit_predict(train, query):
    """train: valued buildings (x, y, group, province, log_krm2). query: homes (x, y, group, province).
    Returns predicted log kr/m² and the bandwidth (a rough measure of how local the estimate is)."""
    pred = np.full(len(query), np.nan)
    band = np.full(len(query), np.nan)
    qxy = query[["x", "y"]].to_numpy()

    # All kinds together, for the fallback.
    any_pred, any_band = kernel_average(train[["x", "y"]].to_numpy(), train["log_krm2"].to_numpy(), qxy)
    # Typical gap between a kind and the all-kinds surface, per province (from the training data).
    train_any, _ = kernel_average(train[["x", "y"]].to_numpy(), train["log_krm2"].to_numpy(),
                                  train[["x", "y"]].to_numpy())
    gap = (train.assign(gap=train["log_krm2"].to_numpy() - train_any)
                .groupby(["province_code", "group"])["gap"].median())

    groups = query["group"].to_numpy()
    for group in np.unique(groups):
        rows = np.flatnonzero(groups == group)
        same = train[train["group"] == group]
        offset = np.array([gap.get((p, group), 0.0) for p in query["province_code"].to_numpy()[rows]])
        fallback = any_pred[rows] + offset
        if len(same) < 5:
            pred[rows], band[rows] = fallback, any_band[rows]
            continue
        p, b = kernel_average(same[["x", "y"]].to_numpy(), same["log_krm2"].to_numpy(), qxy[rows])
        use_fallback = b > FALLBACK_DISTANCE_M
        pred[rows] = np.where(use_fallback, fallback, p)
        band[rows] = np.where(use_fallback, any_band[rows], b)
    return pred, band


DECADES = [1900, 1930, 1950, 1960, 1970, 1980, 1990, 2000, 2010]


def house_features(df):
    """Size and age features for the house adjustment (no intercept)."""
    log_area = np.log(df["unit_area_m2"].astype(float).clip(*AREA_RANGE).fillna(130))
    year = df["year_built"].astype(float).fillna(1970)
    return np.column_stack([log_area, log_area ** 2] + [(year >= d).astype(float) for d in DECADES])


def house_adjustment(train_homes, homes):
    """Centred size/age effect for houses (0 for other kinds), fitted on train_homes."""
    fit = train_homes[(train_homes["group"] == "house") & train_homes["log_krm2"].notna()]
    X = house_features(fit)
    mean = X.mean(axis=0)
    beta, *_ = np.linalg.lstsq(np.column_stack([np.ones(len(X)), X - mean]),
                               fit["log_krm2"].to_numpy(), rcond=None)
    adj = (house_features(homes) - mean) @ beta[1:]
    return np.where(homes["group"].to_numpy() == "house", adj, 0.0)


def model(dbt, session):
    dbt.config(materialized="table")
    homes = dbt.ref("int_home_units").df()
    valued = dbt.ref("int_home_valuation").df()[["unit_id", "home_value_today_dkk"]]

    homes = homes.merge(valued, on="unit_id", how="left")
    homes = homes[homes["utm32_x"].notna() & homes["utm32_y"].notna()].reset_index(drop=True)
    homes["x"], homes["y"] = homes["utm32_x"].astype(float), homes["utm32_y"].astype(float)
    homes["group"] = homes["home_kind"].map(KIND_GROUP).fillna("house")
    area = homes["unit_area_m2"].astype(float)
    krm2 = homes["home_value_today_dkk"].astype(float) / area
    ok = area.between(*AREA_RANGE) & krm2.between(*KRM2_RANGE)
    homes["log_krm2"] = np.where(ok, np.log(krm2.where(ok, 1.0)), np.nan)

    def buildings(df, adj):
        # Valued buildings with their size/age-adjusted mean log kr/m².
        d = df.assign(log_krm2=df["log_krm2"].to_numpy() - adj)
        return (d[d["log_krm2"].notna()]
                .groupby(["building_id", "group"], as_index=False)
                .agg(x=("x", "first"), y=("y", "first"), province_code=("province_code", "first"),
                     log_krm2=("log_krm2", "mean")))

    out = []

    # Final predictions for every home, from every valued building.
    adj = house_adjustment(homes, homes)
    pred, band = fit_predict(buildings(homes, adj), homes)
    pred = pred + adj
    out.append(pd.DataFrame({"unit_id": homes["unit_id"], "split": "final",
                             "predicted_krm2": np.exp(pred), "bandwidth_m": band,
                             "actual_krm2": np.exp(homes["log_krm2"]), "baseline_krm2": np.nan}))

    # Held-out blocks: predict valued homes there from buildings outside them only.
    bx, by = np.floor(homes["x"] / BLOCK_M).astype(np.int64), np.floor(homes["y"] / BLOCK_M).astype(np.int64)
    held_out = ((bx * 73856093) ^ (by * 19349663)) % HOLDOUT_EVERY == 0
    train_homes = homes[~held_out]
    test = homes[held_out & homes["log_krm2"].notna()]
    if len(test):
        adj_train = house_adjustment(train_homes, train_homes)
        adj_test = house_adjustment(train_homes, test)
        pred, band = fit_predict(buildings(train_homes, adj_train), test)
        pred = pred + adj_test
        baseline = (train_homes[train_homes["log_krm2"].notna()]
                    .groupby(["province_code", "group"])["log_krm2"].median())
        base = np.array([baseline.get((p, g), np.nan) for p, g in zip(test["province_code"], test["group"])])
        out.append(pd.DataFrame({"unit_id": test["unit_id"].to_numpy(), "split": "holdout",
                                 "predicted_krm2": np.exp(pred), "bandwidth_m": band,
                                 "actual_krm2": np.exp(test["log_krm2"].to_numpy()),
                                 "baseline_krm2": np.exp(base)}))

    return pd.concat(out, ignore_index=True)
