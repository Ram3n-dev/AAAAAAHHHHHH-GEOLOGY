"""Тесты RF / XGBoost и подбора параметров. XGBoost-тесты пропускаются, если пакет не установлен."""

import json

import numpy as np
import pandas as pd
import pytest

from geolens import (
    AutoTuneModel,
    RandomForestModel,
    XGBoostModel,
    load_fitted,
    run_spatial_cv,
    save_fitted,
    search,
    summarize_folds,
)
from geolens.protocol import make_factory
from geolens.tune import sample_params
from test_protocol import region_table

FEATURES, CAT = ["signal", "noise", "litho"], ["litho"]
FAST_RF = {"n_estimators": 40, "min_samples_leaf": 5}
FAST_XGB = {"n_estimators": 40}


def test_rf_beats_random_on_synthetic_signal():
    table = region_table()
    result = run_spatial_cv(table, lambda: RandomForestModel(FEATURES, CAT, params=FAST_RF), fractions=(0.10,))
    s = summarize_folds(result["per_fold"])
    assert s.found_expected.iloc[0] > 1.5 * s.random_expected.iloc[0]


def test_rf_importance_points_to_signal_and_sums_to_one():
    table = region_table()
    imp = RandomForestModel(FEATURES, CAT, params=FAST_RF).fit(table).feature_importance()
    assert imp.importance.sum() == pytest.approx(1.0)
    assert set(imp.feature) == set(FEATURES)  # индикаторы категории сложены в «litho»
    assert imp.iloc[0].feature == "signal"


def test_rf_is_reproducible_and_handles_missing_and_unseen():
    table = region_table()
    a = RandomForestModel(FEATURES, CAT, params=FAST_RF).fit(table)
    b = RandomForestModel(FEATURES, CAT, params=FAST_RF).fit(table)
    assert np.allclose(a.score(table), b.score(table))
    new = table.head(5).copy()
    new["signal"] = np.nan
    new["litho"] = "никогда не встречалась"
    assert np.isfinite(a.score(new)).all()
    cov = a.coverage(new).set_index("feature")
    assert cov.loc["signal", "test_missing"] == 5 and cov.loc["litho", "test_unseen"] == 5


def test_rf_train_ignores_test_labels():
    table = region_table()
    train, test = table[table.fold_id != 0], table[table.fold_id == 0]
    flipped = test.assign(is_deposit=1 - test.is_deposit)
    m = RandomForestModel(FEATURES, CAT, params=FAST_RF).fit(train)
    assert np.allclose(m.score(test), m.score(flipped))


def test_unknown_param_is_rejected():
    with pytest.raises(ValueError):
        RandomForestModel(FEATURES, params={"n_estimator": 10})


def test_save_and_load_fitted_model(tmp_path):
    table = region_table()
    m = RandomForestModel(FEATURES, CAT, params=FAST_RF).fit(table)
    path = save_fitted(m, tmp_path / "rf.joblib")
    assert np.allclose(load_fitted(path).score(table), m.score(table))


def test_sample_params_starts_with_defaults_and_is_unique():
    space = {"a": [1, 2, 3], "b": ["x", "y"]}
    combos = sample_params(space, 5, seed=0)
    assert combos[0] == {} and len(combos) == 5
    assert len({json.dumps(c, sort_keys=True) for c in combos}) == 5
    assert sample_params(space, 5, seed=0) == combos
    assert len(sample_params(space, 100, seed=0)) == 1 + 6  # всего 6 комбинаций + «по умолчанию»


def test_search_returns_sorted_trials():
    table = region_table()
    space = {"min_samples_leaf": [1, 5, 30]}
    trials = search(table, lambda p: RandomForestModel(FEATURES, CAT, params={"n_estimators": 20, **p}), space, n_trials=3,
                    fractions=(0.1,))
    assert trials.objective.is_monotonic_decreasing and len(trials) == 3


def test_autotune_uses_only_train_and_works_in_cv():
    table = region_table()
    space = {"min_samples_leaf": [1, 10]}
    factory = lambda: AutoTuneModel(lambda p: RandomForestModel(FEATURES, CAT, params={"n_estimators": 20, **p}), space,
                                    n_trials=2, fractions=(0.1,), inner_folds=3, block_km=6)
    result = run_spatial_cv(table, factory, fractions=(0.10,))
    assert len(result["per_fold"]) >= 3 and np.isfinite(result["oof"].score_oof).all()


def test_protocol_builds_rf_and_xgboost_from_config(tmp_path):
    (tmp_path / "p.json").write_text(json.dumps({"params": {"n_estimators": 12}}), encoding="utf-8")
    name, make = make_factory({"kind": "rf", "params_file": "p.json", "params": {"min_samples_leaf": 3}}, FEATURES, CAT, tmp_path)
    model = make()
    assert name == "rf" and model.params["n_estimators"] == 12 and model.params["min_samples_leaf"] == 3
    assert make_factory({"kind": "xgboost"}, FEATURES, CAT)[0] == "xgboost"


# ---------- XGBoost (нужен установленный пакет) ----------

def test_xgboost_cv_importance_and_contributions_sum_to_score():
    pytest.importorskip("xgboost")
    table = region_table()
    result = run_spatial_cv(table, lambda: XGBoostModel(FEATURES, CAT, params=FAST_XGB), fractions=(0.10,))
    s = summarize_folds(result["per_fold"])
    assert s.found_expected.iloc[0] > 1.5 * s.random_expected.iloc[0]
    m = XGBoostModel(FEATURES, CAT, params=FAST_XGB).fit(table)
    imp = m.feature_importance()
    assert imp.importance.sum() == pytest.approx(1.0) and imp.iloc[0].feature == "signal"
    contrib = m.contributions(table.head(50))
    assert set(contrib.columns) == set(FEATURES) | {"base_value"}
    assert np.allclose(contrib.sum(axis=1), m.score(table.head(50)), atol=1e-4)


def test_xgboost_missing_values_and_unseen_category():
    pytest.importorskip("xgboost")
    table = region_table()
    m = XGBoostModel(FEATURES, CAT, params=FAST_XGB).fit(table)
    new = table.head(5).copy()
    new["signal"], new["litho"] = np.nan, "новая"
    assert np.isfinite(m.score(new)).all()
