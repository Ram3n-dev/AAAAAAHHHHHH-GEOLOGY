"""Объяснения деревьев для бэкенда: сумма вкладов = оценка, проверка признаков, XGBoost (если установлен)."""

import numpy as np
import pandas as pd
import pytest

from geolens import BoostingGAMModel, XGBoostModel, check_additivity, explain_tree_cell, load_tree_model, save_fitted, score_tree
from test_protocol import region_table

FEATURES, CAT = ["signal", "noise", "litho"], ["litho"]


def _models():
    yield "gam_hgb", lambda: BoostingGAMModel(FEATURES, CAT, params={"max_iter": 40}, backend="hgb")
    try:
        import xgboost  # noqa: F401
        yield "xgboost", lambda: XGBoostModel(FEATURES, CAT, params={"n_estimators": 40})
    except ImportError:
        pass


@pytest.fixture(scope="module", params=[n for n, _ in _models()])
def fitted(request, tmp_path_factory):
    table = region_table()
    model = dict(_models())[request.param]().fit(table)
    path = save_fitted(model, tmp_path_factory.mktemp("m") / "model.joblib")
    return table, path


def test_load_and_explain_cell_sums_to_score(fitted):
    table, path = fitted
    model = load_tree_model(path, FEATURES)
    assert check_additivity(model, table) < 1e-3
    row = table.iloc[10][FEATURES]
    explanation, base = explain_tree_cell(row, model)
    assert list(explanation.columns) == ["feature", "value", "contribution"]
    assert set(explanation.feature) == set(FEATURES)
    order = explanation.contribution.abs().to_numpy()
    assert (np.diff(order) <= 1e-12).all()  # по убыванию |вклада|
    expected = float(score_tree(table.iloc[[10]], model).iloc[0])
    assert explanation.contribution.sum() + base == pytest.approx(expected, abs=1e-3)


def test_load_rejects_other_features(fitted):
    _, path = fitted
    with pytest.raises(ValueError, match="не совпадают"):
        load_tree_model(path, ["signal", "noise"])


def test_cell_with_missing_category_is_explained(fitted):
    table, path = fitted
    model = load_tree_model(path, FEATURES)
    row = table.iloc[3][FEATURES].copy()
    row["litho"] = None
    explanation, _ = explain_tree_cell(row, model)
    assert np.isfinite(explanation.contribution).all()
