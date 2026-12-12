"""Predict kr/m² for every home, and score the method on areas it has not seen.

Two steps.

1. Nearby valuations. A distance-weighted average of log(kr/m²) over the K nearest valued
   *buildings* of the same kind (houses, flats or cottages), with a Gaussian kernel whose width
   adapts to how dense the neighbourhood is. Buildings rather than homes, so one large block of
   flats does not outvote the street around it. Where too few valued buildings of the same kind
   are near, it falls back to all kinds, shifted by the province's typical gap between kinds.
   Houses get a size and age adjustment first (bigger houses cost less per m²).

2. The home's own facts. A gradient-boosted model (LightGBM) takes the nearby estimate and
   refines it with what the neighbours cannot know: the building's age, size, floors, heating,
   how many homes it holds, and the old valuation system's land value of its site
   (int_home_features). The neighbour average alone values a flat in a large 1960s block like
   the smaller, newer flats around it: on held-out blocks it came out 26% too high for such
   flats; with the second step, 7%. Overall the typical error fell from 13.7% to 9.8%.

   The model is trained on valued homes whose nearby estimate was made *without their own 2 km
   block* (out-of-fold), so it learns how far to trust a nearby estimate when the closest valued
   buildings are some distance away, as for a whole rental estate.

Output: one row per home and split.
  split = 'final'    every home, from all valued homes. Fills homes without a valuation
                     (rentals, co-ops, social housing) in fct_home_value.
  split = 'holdout'  valued homes in held-out 2 km blocks (one block in five), predicted only
                     from homes outside those blocks, next to the nearby-only estimate and a
                     simple baseline (the median kr/m² of the home's kind in its province).
                     Holding out whole blocks rather than random homes keeps a home's own
                     neighbours out of its training data.
"""
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

K = 64                     # neighbouring buildings
BANDWIDTH_NEIGHBOUR = 12   # kernel width = distance to the 12th neighbour ...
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


GBM_TREES = 400
GBM_PARAMS = dict(objective="l1", learning_rate=0.05, num_leaves=255, min_data_in_leaf=200,
                  feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, seed=0,
                  deterministic=True, force_row_wise=True, verbose=-1)
LAND_NEIGHBOURS = 32       # homes in the smoothed old land value
NUMERIC = ["log_area", "rooms", "year_built", "year_rebuilt", "building_area_m2",
           "building_residential_area_m2", "building_footprint_m2", "floors", "homes_in_building",
           "knn", "knn_bandwidth", "x", "y", "log_old_land_m2", "old_land_smooth", "old_land_rel"]
CATEGORICAL = ["group", "home_kind", "unit_use_code", "building_use_code", "dwelling_type_code",
               "heating_installation_code", "heating_fuel_code", "province_code"]


def buildings(df, adj):
    """Valued buildings with their size/age-adjusted mean log kr/m²."""
    d = df.assign(log_krm2=df["log_krm2"].to_numpy() - adj)
    return (d[d["log_krm2"].notna()]
            .groupby(["building_id", "group"], as_index=False)
            .agg(x=("x", "first"), y=("y", "first"), province_code=("province_code", "first"),
                 log_krm2=("log_krm2", "mean")))


def nearby(train_homes, query):
    """Step 1 for query homes, from the valued homes in train_homes: log kr/m² and bandwidth."""
    pred, band = fit_predict(buildings(train_homes, house_adjustment(train_homes, train_homes)), query)
    return pred + house_adjustment(train_homes, query), band


def out_of_fold_nearby(homes, train_mask):
    """Nearby estimate for every home, each made without its own fold of blocks."""
    knn, band = np.full(len(homes), np.nan), np.full(len(homes), np.nan)
    for k in range(HOLDOUT_EVERY):
        query = (homes["fold"] == k).to_numpy()
        train = train_mask & (homes["fold"] != k).to_numpy()
        if query.any() and (train & homes["log_krm2"].notna().to_numpy()).any():
            knn[query], band[query] = nearby(homes[train], homes[query])
    return knn, band


def add_land_features(homes):
    """Old-system land value per m² of plot: own, smoothed over nearby homes, and the difference.
    An input known for rentals too, so it may draw on every home."""
    land = homes["old_land_value_dkk_per_m2"].astype(float)
    homes["log_old_land_m2"] = np.log(land.where(land.between(5, 100_000)))
    has = homes["log_old_land_m2"].notna().to_numpy()
    homes["old_land_smooth"] = np.nan
    if has.sum() >= LAND_NEIGHBOURS:
        tree = cKDTree(homes.loc[has, ["x", "y"]].to_numpy())
        dist, idx = tree.query(homes[["x", "y"]].to_numpy(), k=LAND_NEIGHBOURS, workers=-1)
        w = np.exp(-0.5 * (dist / np.maximum(dist[:, [8]], 100)) ** 2) + 1e-12
        homes["old_land_smooth"] = (w * homes.loc[has, "log_old_land_m2"].to_numpy()[idx]).sum(1) / w.sum(1)
    homes["old_land_rel"] = homes["log_old_land_m2"] - homes["old_land_smooth"]


def boosted(train, query):
    """Step 2: LightGBM on the nearby estimate plus the home's own facts."""
    import lightgbm as lgb
    features = NUMERIC + CATEGORICAL
    booster = lgb.train(GBM_PARAMS, lgb.Dataset(train[features], train["log_krm2"]), GBM_TREES)
    return booster.predict(query[features])


def model(dbt, session):
    dbt.config(materialized="table", packages=["lightgbm"])
    homes = dbt.ref("int_home_units").df()
    valued = dbt.ref("int_home_valuation").df()[["unit_id", "home_value_today_dkk"]]
    features = dbt.ref("int_home_features").df()

    homes = homes.merge(valued, on="unit_id", how="left").merge(features, on="unit_id", how="left")
    homes = homes[homes["utm32_x"].notna() & homes["utm32_y"].notna()].reset_index(drop=True)
    homes["x"], homes["y"] = homes["utm32_x"].astype(float), homes["utm32_y"].astype(float)
    homes["group"] = homes["home_kind"].map(KIND_GROUP).fillna("house")
    area = homes["unit_area_m2"].astype(float)
    krm2 = homes["home_value_today_dkk"].astype(float) / area
    ok = area.between(*AREA_RANGE) & krm2.between(*KRM2_RANGE)
    homes["log_krm2"] = np.where(ok, np.log(krm2.where(ok, 1.0)), np.nan)
    homes["log_area"] = np.log(area.clip(*AREA_RANGE))
    for c in NUMERIC[1:9]:
        homes[c] = pd.to_numeric(homes[c], errors="coerce").astype(float)
    for c in CATEGORICAL:
        homes[c] = homes[c].astype(str).astype("category")
    add_land_features(homes)

    bx, by = np.floor(homes["x"] / BLOCK_M).astype(np.int64), np.floor(homes["y"] / BLOCK_M).astype(np.int64)
    homes["fold"] = ((bx * 73856093) ^ (by * 19349663)) % HOLDOUT_EVERY
    labelled = homes["log_krm2"].notna().to_numpy()
    out = []

    # Final predictions for every home. Train on all valued homes (nearby estimate out-of-fold),
    # then predict with the nearby estimate from all valued homes.
    homes["knn"], homes["knn_bandwidth"] = out_of_fold_nearby(homes, np.ones(len(homes), bool))
    train = homes[labelled]
    homes["knn"], homes["knn_bandwidth"] = nearby(homes, homes)
    pred = boosted(train, homes)
    out.append(pd.DataFrame({"unit_id": homes["unit_id"], "split": "final",
                             "predicted_krm2": np.exp(pred), "nearby_only_krm2": np.exp(homes["knn"]),
                             "bandwidth_m": homes["knn_bandwidth"],
                             "actual_krm2": np.exp(homes["log_krm2"]), "baseline_krm2": np.nan}))

    # Held-out blocks (fold 0): predict valued homes there from homes outside them only.
    held_out = (homes["fold"] == 0).to_numpy()
    if (held_out & labelled).any():
        homes["knn"], homes["knn_bandwidth"] = out_of_fold_nearby(homes, ~held_out)
        test = homes[held_out & labelled]
        train = homes[~held_out & labelled]
        pred = boosted(train[train["knn"].notna()], test)
        baseline = train.groupby(["province_code", "group"], observed=True)["log_krm2"].median()
        base = np.array([baseline.get((p, g), np.nan) for p, g in zip(test["province_code"], test["group"])])
        out.append(pd.DataFrame({"unit_id": test["unit_id"].to_numpy(), "split": "holdout",
                                 "predicted_krm2": np.exp(pred), "nearby_only_krm2": np.exp(test["knn"].to_numpy()),
                                 "bandwidth_m": test["knn_bandwidth"].to_numpy(),
                                 "actual_krm2": np.exp(test["log_krm2"].to_numpy()),
                                 "baseline_krm2": np.exp(base)}))

    return pd.concat(out, ignore_index=True)
