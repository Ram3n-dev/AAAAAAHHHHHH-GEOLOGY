"""Деревянные модели: Random Forest и XGBoost с тем же интерфейсом, что WoEModel / LogisticModel.

    model = RandomForestModel(features, categorical=[...]).fit(train)
    model.score(data)              # число для ранжирования ячеек (не вероятность месторождения)
    model.feature_importance()     # глобальная важность признаков
    model.contributions(data)      # вклад признаков в оценку КАЖДОЙ ячейки (XGBoost: встроенный TreeSHAP)
    model.coverage(data)           # пропуски / неизвестные категории в данных
    save_fitted(model, path) / load_fitted(path)

Всё, что «учится» (список категорий, веса классов), берётся только из train.
Пропуски в числах деревья обрабатывают сами (NaN допустим), поэтому медианы не подставляем.
Новая или пропущенная категория -> нули во всех индикаторах этой категории.
Гиперпараметры по умолчанию — осторожные (мелкие деревья, сильная регуляризация): положительных
ячеек единицы-десятки, глубокие модели их просто запомнят. Подбор — geolens.tune.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .woe import TARGET, _category_values

RF_DEFAULTS = {
    "n_estimators": 300,
    "max_depth": None,
    "min_samples_leaf": 10,
    "max_features": "sqrt",
    "class_weight": "balanced_subsample",
    "max_samples": None,
}
XGB_DEFAULTS = {
    "n_estimators": 300,
    "learning_rate": 0.05,
    "max_depth": 3,
    "min_child_weight": 5,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "reg_lambda": 5.0,
    "gamma": 0.0,
    # scale_pos_weight не задан -> считается по train как (фон / месторождения)
}


class _TreeModelBase:
    """Общая часть: матрица признаков (числа как есть + one-hot для категорий), покрытие, важность."""

    name = "tree"
    DEFAULTS: dict = {}

    def __init__(self, features, categorical=(), params=None, random_state=42, n_jobs=2):
        unknown = set(params or {}) - set(self.DEFAULTS) - self._extra_params()
        if unknown:
            raise ValueError(f"Неизвестные параметры {sorted(unknown)} для {self.name}.")
        self.features = list(features)
        self.categorical = tuple(categorical)
        self.numeric = [f for f in self.features if f not in self.categorical]
        self.params = {**self.DEFAULTS, **(params or {})}
        self.random_state = random_state
        self.n_jobs = n_jobs

    @staticmethod
    def _extra_params() -> set:
        return set()

    # --- признаки
    def _values(self, data, feature):
        return _category_values(data[feature], missing_as_neutral=True)

    def _matrix(self, data) -> pd.DataFrame:
        cols = {f: pd.to_numeric(data[f], errors="coerce").to_numpy(dtype=float) for f in self.numeric}
        for f in self.categorical:
            values = self._values(data, f)
            for level in self.levels_[f]:
                cols[f"{f}={level}"] = (values == level).to_numpy(dtype=float)
        return pd.DataFrame(cols, index=data.index)

    def _fit_levels(self, train):
        self.levels_ = {f: sorted(self._values(train, f).dropna().unique().tolist()) for f in self.categorical}

    def _owner(self, column: str) -> str:
        """Исходный признак для столбца матрицы (для категорий: «feature=level» -> feature)."""
        return column.split("=", 1)[0] if "=" in column and column.split("=", 1)[0] in self.categorical else column

    # --- общий интерфейс
    def feature_importance(self) -> pd.DataFrame:
        """Важность по исходным признакам (индикаторы категорий складываются), сумма = 1."""
        raw = pd.Series(self._raw_importance(), index=self.columns_)
        out = raw.groupby(self._owner).sum().sort_values(ascending=False)
        total = out.sum()
        return (out / total if total > 0 else out).rename("importance").rename_axis("feature").reset_index()

    def coverage(self, data):
        rows = []
        for f in self.numeric:
            rows.append({"feature": f, "test_missing": int(pd.to_numeric(data[f], errors="coerce").isna().sum()),
                         "test_unseen": 0, "test_cells": len(data)})
        for f in self.categorical:
            values = self._values(data, f)
            rows.append({"feature": f, "test_missing": int(values.isna().sum()),
                         "test_unseen": int((values.notna() & ~values.isin(self.levels_[f])).sum()),
                         "test_cells": len(data)})
        return pd.DataFrame(rows)

    def _fit_check(self, train):
        y = train[TARGET].to_numpy(dtype=int)
        if y.sum() == 0 or y.sum() == len(y):
            raise ValueError("Для обучения нужны оба класса: и месторождения, и фон.")
        return y


class RandomForestModel(_TreeModelBase):
    """Random Forest (sklearn). Вес классов «balanced_subsample» компенсирует редкость месторождений."""

    name = "rf"
    DEFAULTS = RF_DEFAULTS

    def fit(self, train):
        from sklearn.ensemble import RandomForestClassifier

        y = self._fit_check(train)
        self._fit_levels(train)
        X = self._matrix(train)
        self.columns_ = list(X.columns)
        self.clf_ = RandomForestClassifier(random_state=self.random_state, n_jobs=self.n_jobs, **self.params)
        self.clf_.fit(X.to_numpy(), y)
        return self

    def score(self, data):
        return self.clf_.predict_proba(self._matrix(data)[self.columns_].to_numpy())[:, 1]

    def _raw_importance(self):
        return self.clf_.feature_importances_

    def contributions(self, data) -> pd.DataFrame:
        """Вклады признаков по ячейкам через пакет shap (необязательная зависимость: pip install shap).

        Вклады в вероятность класса «месторождение»; сумма вкладов + base_value = оценка ячейки.
        """
        try:
            import shap
        except ImportError as error:
            raise ImportError("Для объяснений RF нужен пакет shap: pip install shap "
                              "(XGBoost считает вклады встроенным методом).") from error
        X = self._matrix(data)[self.columns_]
        values = shap.TreeExplainer(self.clf_).shap_values(X.to_numpy())
        values = values[1] if isinstance(values, list) else (values[..., 1] if values.ndim == 3 else values)
        contrib = pd.DataFrame(values, columns=self.columns_, index=data.index)
        return contrib.T.groupby(self._owner).sum().T


class XGBoostModel(_TreeModelBase):
    """XGBoost. Дисбаланс классов: scale_pos_weight = фон / месторождения (по train), если не задан."""

    name = "xgboost"
    DEFAULTS = XGB_DEFAULTS

    @staticmethod
    def _extra_params():
        return {"scale_pos_weight"}

    def fit(self, train):
        try:
            from xgboost import XGBClassifier
        except ImportError as error:
            raise ImportError("Нужен xgboost: pip install -e \".[ml]\" (или pip install xgboost).") from error
        y = self._fit_check(train)
        self._fit_levels(train)
        X = self._matrix(train)
        self.columns_ = list(X.columns)
        params = dict(self.params)
        params.setdefault("scale_pos_weight", float((y == 0).sum() / max((y == 1).sum(), 1)))
        self.clf_ = XGBClassifier(
            tree_method="hist", eval_metric="logloss", random_state=self.random_state,
            n_jobs=self.n_jobs, **params,
        )
        self.clf_.fit(X, y)
        return self

    def score(self, data):
        # ранжируем по сырой сумме деревьев (log-odds): она не «слипается» в 0/1 как вероятность
        return self.clf_.predict(self._matrix(data)[self.columns_], output_margin=True)

    def _raw_importance(self):
        gain = self.clf_.get_booster().get_score(importance_type="gain")  # признаки без разбиений отсутствуют
        return np.array([gain.get(c, 0.0) for c in self.columns_])

    def contributions(self, data) -> pd.DataFrame:
        """Вклады признаков в оценку ячейки (TreeSHAP внутри xgboost, без пакета shap).

        Столбцы — исходные признаки + «base_value»; сумма строки = score(data) (log-odds).
        """
        import xgboost as xgb

        X = self._matrix(data)[self.columns_]
        raw = self.clf_.get_booster().predict(xgb.DMatrix(X), pred_contribs=True)
        contrib = pd.DataFrame(raw[:, :-1], columns=self.columns_, index=data.index)
        out = contrib.T.groupby(self._owner).sum().T
        out["base_value"] = raw[:, -1]
        return out


# ---------------------------------------------------------------- сохранение для интеграции

def save_fitted(model, path) -> Path:
    """Сохраняет обученную модель (joblib). Файл привязан к версиям sklearn/xgboost — храним их в manifest."""
    import joblib

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)
    return path


def load_fitted(path):
    import joblib

    return joblib.load(path)
