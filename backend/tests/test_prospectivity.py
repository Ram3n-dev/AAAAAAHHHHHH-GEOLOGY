import numpy as np
import pandas as pd
import pytest

from geolens import (
    BoostingGAMModel,
    Calibrator,
    GlobalWoEModel,
    WoEModel,
    add_percentiles,
    calibrate_cv,
    calibration_metrics,
    calibration_table,
    make_block_folds,
    percentile_rank,
    run_protocol,
    run_spatial_cv,
    tie_aware_topk,
)
from geolens.woe import FOLD, TARGET


def make_region(seed=0, n=50, shift=0.0, scale=1.0, n_dep=25):
    """Район n x n км: признак f1 несёт сигнал, f2 - шум, lit - категория, dist_fault_km - расстояние."""
    rng = np.random.default_rng(seed)
    xs, ys = np.meshgrid(np.arange(n) * 1000.0 + 400000.0, np.arange(n) * 1000.0 + 6400000.0)
    latent = rng.normal(size=n * n)
    f1 = latent + 0.3 * rng.normal(size=n * n)
    p = np.exp(2.5 * latent)
    pos = rng.choice(n * n, size=n_dep, replace=False, p=p / p.sum())
    data = pd.DataFrame({
        "x": xs.ravel(), "y": ys.ravel(),
        "f1": f1 * scale + shift,
        "f2": rng.normal(size=n * n) * scale + shift,
        "dist_fault_km": np.abs(rng.normal(5, 3, size=n * n)),
        "lit": rng.choice(["a", "b", "c"], size=n * n),
    })
    data[TARGET] = 0
    data.loc[pos, TARGET] = 1
    data[FOLD] = make_block_folds(data.x, data.y, data[TARGET], 10, 5, 1)
    return data


FEATURES = ["f1", "f2", "dist_fault_km", "lit"]


def recall_top(y, score, fraction=0.1):
    k = tie_aware_topk(pd.Series(y), np.asarray(score), (fraction,))
    return float(k["found_expected"].iloc[0] / k["n_positive"].iloc[0])


def test_global_woe_matches_plain_woe_on_one_region():
    data = make_region()
    g = GlobalWoEModel(FEATURES, categorical=["lit"], n_bins=5).fit(data)
    w = WoEModel(FEATURES, 5, 0.5, ["lit"], "background", True).fit(data)
    assert np.corrcoef(g.score(data), w.score(data))[0, 1] > 0.97


def test_global_woe_transfers_across_shifted_region_but_plain_woe_does_not():
    a = make_region(seed=1).assign(region="A")
    b = make_region(seed=2, shift=500.0, scale=40.0).assign(region="B")  # тот же процесс, другой уровень и размах поля
    g = GlobalWoEModel(FEATURES, categorical=["lit"], n_bins=5, region_col="region").fit(a)
    plain = WoEModel(FEATURES, 5, 0.5, ["lit"], "background", True).fit(a)
    got_g = recall_top(b[TARGET], g.score(b))
    got_w = recall_top(b[TARGET], plain.score(b))
    assert g.scaler_.new_regions_ == ["B"]  # район B модель не видела: масштаб взят из его собственных ячеек
    assert got_g > 0.3
    assert got_g > got_w + 0.1


def test_without_region_labels_new_data_is_scaled_by_training_distribution():
    a = make_region(seed=1)
    b = make_region(seed=2, shift=500.0, scale=40.0)
    g = GlobalWoEModel(FEATURES, categorical=["lit"]).fit(a)
    t = g.scaler_.transform(b)
    assert g.scaler_.new_regions_ == []
    assert (t["f1"] == 1.0).all()  # без метки района значения за пределами обучающих насыщаются: это обычный WoE


def test_global_woe_pools_regions_and_keeps_region_density():
    a, b = make_region(seed=1), make_region(seed=2, shift=300.0, scale=20.0, n_dep=10)
    a["region"], b["region"] = "A", "B"
    both = pd.concat([a, b], ignore_index=True)
    m = GlobalWoEModel(FEATURES, categorical=["lit"], region_col="region").fit(both)
    assert set(m.density_) == {"A", "B"}
    assert m.density_["A"] == pytest.approx(25 / len(a))
    assert recall_top(both[TARGET], m.score(both)) > 0.25
    assert m.scaler_.new_regions_ == []


def test_global_woe_bootstrap_interval_and_unknown_scaling():
    data = make_region()
    m = GlobalWoEModel(FEATURES, categorical=["lit"], n_bootstrap=8).fit(data)
    lo, hi = m.score_interval(data)
    assert np.all(lo <= hi) and np.any(hi > lo)
    assert m.name == "global_woe5_bag8"
    with pytest.raises(ValueError):
        GlobalWoEModel(FEATURES, scaling={"f1": "zscore"})
    with pytest.raises(ValueError):
        GlobalWoEModel(FEATURES, categorical=["lit"]).fit(data).score_interval(data)


def test_scaling_defaults_use_raw_for_distances():
    data = make_region()
    m = GlobalWoEModel(FEATURES, categorical=["lit"]).fit(data)
    t = m.scaler_.transform(data)
    assert np.allclose(t["dist_fault_km"], data["dist_fault_km"])
    assert t["f1"].between(0, 1).all()


# ------------------------------------------------------------------ бустинг-GAM

def test_boosting_gam_is_additive_and_recovers_signal():
    data = make_region()
    m = BoostingGAMModel(FEATURES, categorical=["lit"], backend="hgb").fit(data)
    s = m.score(data)
    c = m.contributions(data)
    assert np.allclose(c.drop(columns="base_value").sum(axis=1) + c["base_value"], s, atol=1e-6)
    assert recall_top(data[TARGET], s) > 0.3
    imp = m.feature_importance()
    assert imp.loc[0, "feature"] in {"f1", "lit", "dist_fault_km"} and imp["importance"].sum() == pytest.approx(1.0)


def test_boosting_gam_shape_functions_and_monotone_constraint():
    data = make_region()
    m = BoostingGAMModel(FEATURES, categorical=["lit"], backend="hgb", monotone={"f1": 1}).fit(data)
    shape = m.shape_function("f1", data)
    assert (np.diff(shape["effect"].to_numpy()) >= -1e-9).all()
    cat = m.shape_function("lit")
    assert set(cat["value"]) == {"a", "b", "c"}
    with pytest.raises(ValueError):
        m.shape_function("f2")  # нужна таблица data
    with pytest.raises(ValueError):
        BoostingGAMModel(FEATURES, categorical=["lit"], params={"max_depth": 3}, backend="hgb")
    with pytest.raises(ValueError):
        BoostingGAMModel(FEATURES, categorical=["lit"], monotone={"lit": 1}, backend="hgb")


def test_boosting_gam_xgboost_backend_if_available():
    pytest.importorskip("xgboost")
    data = make_region()
    m = BoostingGAMModel(FEATURES, categorical=["lit"], backend="xgboost").fit(data)
    c = m.contributions(data)
    assert np.allclose(c.drop(columns="base_value").sum(axis=1) + c["base_value"], m.score(data), atol=1e-4)


# ------------------------------------------------------------------ калибровка

def test_percentile_rank_range_and_ties():
    u = percentile_rank([1, 2, 3, 3, np.nan])
    assert np.isnan(u[-1]) and u[2] == u[3] and u[2] == pytest.approx(0.875)
    assert percentile_rank([5, 1, 3, 9]).max() == 1.0


@pytest.mark.parametrize("method", ["platt", "isotonic"])
def test_calibrator_is_monotone_and_keeps_base_rate(method):
    rng = np.random.default_rng(0)
    u = rng.uniform(size=20000)
    y = (rng.uniform(size=u.size) < 0.002 + 0.03 * u**8).astype(int)
    cal = Calibrator(method).fit(u, y)
    grid = np.linspace(0.001, 1, 200)
    p = cal.predict(grid)
    assert (np.diff(p) >= -1e-12).all()
    assert cal.predict(u).mean() == pytest.approx(y.mean(), rel=0.15)


def test_calibrate_cv_metrics_and_table():
    data = make_region(n=60, n_dep=40)
    result = run_spatial_cv(data, lambda: WoEModel(["f1", "f2", "dist_fault_km"], 5, 0.5, (), "background", True))
    oof = add_percentiles(result["oof"])
    assert oof["u"].between(0, 1).all()
    cv = calibrate_cv(oof, "platt")
    assert cv["p_cv"].notna().all() and len(cv) == len(oof)
    metrics = calibration_metrics(cv)
    assert metrics["brier_skill"] > -0.5  # проверка, что метрики считаются; сила калибровки зависит от данных
    table = calibration_table(cv["u"], cv[TARGET], cv["p_cv"])
    assert table["observed"].sum() == cv[TARGET].sum()
    assert table["cells"].sum() == len(cv)


def test_protocol_runs_new_kinds(tmp_path):
    data = make_region()
    (tmp_path / "data").mkdir()
    data.to_csv(tmp_path / "data" / "t.csv", index=False)
    cfg = {
        "table": "data/t.csv", "out_dir": "out", "fractions": [0.05, 0.1], "buffer_km": 0, "categorical": ["lit"],
        "feature_sets": {"all": FEATURES},
        "models": [
            {"kind": "global_woe", "n_bins": 5},
            {"kind": "global_woe", "n_bins": 5, "n_bootstrap": 5, "label": "gwoe_bag"},
            {"kind": "boosting_gam", "backend": "hgb", "monotone": {"f1": 1}},
        ],
    }
    tables = run_protocol(cfg, root=tmp_path)
    assert set(tables["summary"]["model"]) == {"global_woe5", "gwoe_bag", "boosting_gam_hgb"}


def test_serving_model_reproduces_scores_and_is_readable_by_backend(tmp_path):
    from geolens import explain_cell, load_model, score_woe

    a = make_region(seed=1)
    g = GlobalWoEModel(FEATURES, categorical=["lit"], n_bins=5).fit(a)
    path = tmp_path / "woe_model.json"
    g.save_serving(path)
    loaded = load_model(path)
    assert np.allclose(score_woe(a, loaded).to_numpy(), g.score(a))
    assert set(explain_cell(a.iloc[0], loaded)["feature"]) == set(FEATURES)


def test_calibrator_does_not_decrease_when_score_is_useless():
    rng = np.random.default_rng(0)
    u = rng.uniform(size=5000)
    y = (rng.uniform(size=5000) < 0.01 * (1.5 - u)).astype(int)  # выше оценка - РЕЖЕ месторождения
    cal = Calibrator("platt").fit(u, y)
    p = cal.predict(np.array([0.1, 0.5, 0.99]))
    assert not cal.informative and np.allclose(p, p[0])
