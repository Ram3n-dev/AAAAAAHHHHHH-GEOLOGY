"""Две модели перспективности, рассчитанные на перенос между районами: «Глобальный WoE» и «Бустинг-GAM».

Обе имеют интерфейс остальных моделей пакета: .fit(train) -> self, .score(data) -> массив, .coverage(data),
поэтому работают в run_spatial_cv / run_protocol (kind = "global_woe" и "boosting_gam").

Что такое оценка. Это ранжирующая оценка (логарифм относительной интенсивности), а не вероятность месторождения.
Перевод в проценты и вероятности делает geolens.calibration по честным (out-of-fold) оценкам.

ГЛОБАЛЬНЫЙ WoE (GlobalWoEModel)
    Обычный WoE (woe.py), но признаки сначала приводятся к виду, не зависящему от района:
      "percentile" - положение значения среди ячеек СВОЕГО района (0..1): для абсолютных полей
                     (высота, магнитное и гравитационное поле, их производные), уровень которых задаёт район;
      "robust_z"   - (значение - медиана района) / (1.4826 MAD района);
      "raw"        - как есть: расстояния в км, у них физический смысл не зависит от района.
    Справочное распределение района запоминается при обучении (по обучающим ячейкам этого района). Для района,
    которого модель не видела, оно берётся из самих переданных в score() ячеек этого района.
    Веса WoE общие для всех обучающих районов (region_col), поэтому метки нескольких районов можно сложить в одно обучение.
    На ОДНОМ районе модель совпадает с обычным WoE: это проверка согласованности, а не ошибка.
    Новое по сравнению с WoE: n_bootstrap > 0 - «бэггинг по месторождениям»: B раз пересэмплируем
    положительные ячейки и усредняем оценки; разброс даёт интервал (score_interval).

БУСТИНГ-GAM (BoostingGAMModel)
    Градиентный бустинг из деревьев глубины 1 (XGBoost или HistGradientBoosting): сумма функций одного признака,
    без взаимодействий. Вклад каждого признака в ячейку считается точно (аддитивность), форму влияния признака
    можно нарисовать (shape_function). Необязательные монотонные ограничения: monotone={"dist_fault_km": -1}.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .trees import _TreeModelBase
from .woe import TARGET, _interval_labels, coverage_audit, fit_woe, save_model, score_woe, woe_contributions

SCALINGS = ("percentile", "robust_z", "raw")
_REGION_ALL = "_all"


def default_scaling(feature: str) -> str:
    """Расстояния (dist_*_km) физичны и переносятся как есть; остальные числовые поля - по положению в районе."""
    return "raw" if feature.startswith("dist_") or feature.endswith("_km") else "percentile"


# ------------------------------------------------------------------ приведение признаков к «районному» виду

class RegionScaler:
    """Запоминает распределения признаков по районам и переводит значения в районо-независимый вид."""

    def __init__(self, features, scaling=None, region_col=None):
        self.features = list(features)
        self.scaling = {f: default_scaling(f) for f in self.features}
        self.scaling.update(scaling or {})
        bad = {f: s for f, s in self.scaling.items() if s not in SCALINGS}
        if bad:
            raise ValueError(f"Неизвестный способ приведения {bad}; допустимо {SCALINGS}.")
        self.region_col = region_col

    def _regions(self, data) -> pd.Series:
        if self.region_col is None:
            return pd.Series(_REGION_ALL, index=data.index)
        return data[self.region_col].astype(str)

    @staticmethod
    def _stats(values: pd.Series, how: str):
        v = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna().to_numpy(dtype=float)
        if how == "percentile":
            return np.sort(v)
        if how == "robust_z":
            if len(v) == 0:
                return (0.0, 1.0)
            med = float(np.median(v))
            mad = float(np.median(np.abs(v - med))) * 1.4826
            return (med, mad if mad > 0 else 1.0)
        return None

    def fit(self, train):
        self.ref_ = {}
        for region, rows in self._regions(train).groupby(self._regions(train)):
            part = train.loc[rows.index]
            self.ref_[region] = {f: self._stats(part[f], self.scaling[f]) for f in self.features
                                 if self.scaling[f] != "raw"}
        return self

    def transform(self, data) -> pd.DataFrame:
        """Таблица тех же признаков в районо-независимом виде. Район, которого не было в обучении,
        масштабируется по своим же ячейкам из data (self.new_regions_ хранит их список)."""
        out = pd.DataFrame(index=data.index, columns=self.features, dtype=float)
        regions = self._regions(data)
        self.new_regions_ = []
        for region in regions.unique():
            idx = regions.index[regions.eq(region)]
            part = data.loc[idx]
            known = region in self.ref_
            if not known:
                self.new_regions_.append(region)
            for f in self.features:
                how = self.scaling[f]
                v = pd.to_numeric(part[f], errors="coerce").replace([np.inf, -np.inf], np.nan)
                if how == "raw":
                    out.loc[idx, f] = v
                    continue
                ref = self.ref_[region][f] if known else self._stats(part[f], how)
                if how == "percentile":
                    if len(ref) == 0:
                        out.loc[idx, f] = np.nan
                        continue
                    a = v.to_numpy(dtype=float)
                    u = (np.searchsorted(ref, a, side="left") + np.searchsorted(ref, a, side="right")) / (2.0 * len(ref))
                    out.loc[idx, f] = np.where(np.isnan(a), np.nan, u)
                else:
                    med, scale = ref
                    out.loc[idx, f] = (v - med) / scale
        return out


# ------------------------------------------------------------------ глобальный WoE

class GlobalWoEModel:
    """Глобальный WoE: приведение признаков к районному виду + общие веса + необязательный бэггинг (см. модуль)."""

    def __init__(self, features, categorical=(), n_bins=5, alpha=0.5, categorical_prior="background",
                 missing_as_neutral=True, scaling=None, region_col=None, n_bootstrap=0, seed=42):
        self.features = list(features)
        self.categorical = tuple(categorical)
        self.numeric = [f for f in self.features if f not in self.categorical]
        self.n_bins, self.alpha = n_bins, alpha
        self.categorical_prior, self.missing_as_neutral = categorical_prior, missing_as_neutral
        self.scaling, self.region_col = scaling, region_col
        RegionScaler(self.numeric, scaling, region_col)  # проверка названий способов приведения сразу
        self.n_bootstrap, self.seed = int(n_bootstrap), seed
        self.name = f"global_woe{n_bins}" + (f"_bag{self.n_bootstrap}" if self.n_bootstrap else "")

    def _prepare(self, data) -> pd.DataFrame:
        t = data.copy()
        if self.numeric:
            t[self.numeric] = self.scaler_.transform(data)
        return t

    def _fit_one(self, table):
        return fit_woe(table, self.features, self.n_bins, self.alpha, self.categorical,
                       self.categorical_prior, self.missing_as_neutral)

    def fit(self, train):
        self.scaler_ = RegionScaler(self.numeric, self.scaling, self.region_col).fit(train)
        t = self._prepare(train)
        self.woe_ = self._fit_one(t)
        regions = self.scaler_._regions(train)
        self.density_ = {r: float(train.loc[idx, TARGET].sum() / len(idx))
                         for r, idx in regions.groupby(regions).groups.items()}
        self.boot_ = []
        if self.n_bootstrap:
            rng = np.random.default_rng(self.seed)
            pos = np.flatnonzero(t[TARGET].to_numpy() == 1)
            neg = np.flatnonzero(t[TARGET].to_numpy() != 1)
            for _ in range(self.n_bootstrap):
                idx = np.r_[neg, rng.choice(pos, size=len(pos), replace=True)]
                self.boot_.append(self._fit_one(t.iloc[idx]))
        return self

    def _scores_all(self, t):
        return np.column_stack([score_woe(t, m).to_numpy() for m in self.boot_])

    def score(self, data):
        t = self._prepare(data)
        if self.boot_:
            return self._scores_all(t).mean(axis=1)
        return score_woe(t, self.woe_).to_numpy()

    def score_interval(self, data, q=(0.05, 0.95)):
        """Интервал оценки по бутстрепу месторождений (нужен n_bootstrap > 0): (нижняя, верхняя) граница."""
        if not self.boot_:
            raise ValueError("Интервал считается при n_bootstrap > 0.")
        s = self._scores_all(self._prepare(data))
        lo, hi = np.quantile(s, q, axis=1)
        return lo, hi

    def contributions(self, data):
        return woe_contributions(self._prepare(data), self.woe_)

    def coverage(self, data):
        return coverage_audit(self._prepare(data), self.woe_)

    # --- выгрузка для бэкенда: обычная модель woe.py в сырых единицах района
    def serving_model(self, region=None) -> dict:
        """Те же веса, но границы интервалов пересчитаны обратно в сырые единицы района.

        Результат читают load_model / score_woe / explain_cell без правок бэкенда. Только для одного района
        (приведение «положение в районе» зашито в границы). При n_bootstrap > 0 берутся веса модели на всех
        данных, а не среднее по бутстрепу, поэтому оценки чуть отличаются от score().
        """
        regions = list(self.scaler_.ref_)
        if region is None:
            if len(regions) != 1:
                raise ValueError(f"Несколько районов {regions}: укажите region.")
            region = regions[0]
        out = {}
        for feature, m in self.woe_.items():
            item = dict(m)
            if not m["categorical"]:
                how = self.scaler_.scaling[feature]
                inner = np.asarray(m["edges"], dtype=float)[1:-1]
                if how == "raw":
                    raw = inner
                elif how == "robust_z":
                    med, scale = self.scaler_.ref_[region][feature]
                    raw = med + scale * inner
                else:  # percentile: наибольшее значение района, чей процентиль не выше границы
                    v = self.scaler_.ref_[region][feature]
                    u = (np.searchsorted(v, v, side="left") + np.searchsorted(v, v, side="right")) / (2.0 * len(v))
                    raw = np.array([v[np.flatnonzero(u <= e).max()] if (u <= e).any() else np.nextafter(v[0], -np.inf)
                                    for e in inner])
                edges = np.r_[-np.inf, raw, np.inf]
                if len(np.unique(edges)) != len(edges):
                    raise ValueError(f"У признака {feature} границы интервалов совпали в сырых единицах (много одинаковых значений).")
                item["edges"], item["levels"] = edges, _interval_labels(edges)
                item["table"] = dict(zip(item["levels"], np.asarray(m["weights"]).tolist()))
            out[feature] = item
        return out

    def save_serving(self, path, region=None) -> None:
        save_model(self.serving_model(region), path)


# ------------------------------------------------------------------ бустинг-GAM

GAM_DEFAULTS = {
    "xgboost": {"n_estimators": 400, "learning_rate": 0.05, "max_depth": 1, "min_child_weight": 5,
                "subsample": 0.8, "colsample_bytree": 1.0, "reg_lambda": 5.0, "gamma": 0.0},
    "hgb": {"max_iter": 400, "learning_rate": 0.05, "max_depth": 1, "min_samples_leaf": 20,
            "l2_regularization": 5.0},
}


class BoostingGAMModel(_TreeModelBase):
    """Аддитивная модель на бустинге деревьев глубины 1. backend: "xgboost" (по умолчанию) или "hgb" (sklearn)."""

    def __init__(self, features, categorical=(), params=None, monotone=None, backend="xgboost", random_state=42,
                 n_jobs=2):
        if backend not in GAM_DEFAULTS:
            raise ValueError(f"backend должен быть одним из {tuple(GAM_DEFAULTS)}.")
        self.backend = backend
        self.DEFAULTS = GAM_DEFAULTS[backend]
        self.name = "boosting_gam" + ("" if backend == "xgboost" else "_hgb")
        super().__init__(features, categorical, params, random_state, n_jobs)
        if self.params.get("max_depth") != 1:
            raise ValueError("В Бустинге-GAM глубина деревьев всегда 1 (иначе появляются взаимодействия и модель не аддитивна).")
        self.monotone = dict(monotone or {})
        unknown = set(self.monotone) - set(self.numeric)
        if unknown:
            raise ValueError(f"Монотонные ограничения заданы для нечисловых или лишних признаков: {sorted(unknown)}.")

    def _extra_params(self) -> set:  # переопределяем статический метод базы: зависит от backend
        return {"scale_pos_weight"} if self.backend == "xgboost" else set()

    # --- обучение
    def _constraints(self):
        return [int(self.monotone.get(c, 0)) for c in self.columns_]

    def fit(self, train):
        y = self._fit_check(train)
        self._fit_levels(train)
        X = self._matrix(train)
        self.columns_ = list(X.columns)
        n_pos = max(int((y == 1).sum()), 1)
        weight_pos = float((y == 0).sum() / n_pos)
        if self.backend == "xgboost":
            try:
                from xgboost import XGBClassifier
            except ImportError as error:
                raise ImportError('Нужен xgboost: pip install -e ".[ml]" (или backend="hgb").') from error
            params = dict(self.params)
            params.setdefault("scale_pos_weight", weight_pos)
            cons = self._constraints()
            if any(cons):
                params["monotone_constraints"] = tuple(cons)
            self.clf_ = XGBClassifier(tree_method="hist", eval_metric="logloss", random_state=self.random_state,
                                      n_jobs=self.n_jobs, **params)
            self.clf_.fit(X, y)
        else:
            from sklearn.ensemble import HistGradientBoostingClassifier

            cons = self._constraints()
            self.clf_ = HistGradientBoostingClassifier(
                random_state=self.random_state, early_stopping=False,
                monotonic_cst=cons if any(cons) else None, **self.params)
            self.clf_.fit(X.to_numpy(), y, sample_weight=np.where(y == 1, weight_pos, 1.0))
        self.ref_ = X.median().fillna(0.0)  # опорная ячейка для точного разложения на вклады
        sample = X.sample(min(len(X), 5000), random_state=self.random_state)
        self._sample_ = sample
        return self

    def _raw(self, X: pd.DataFrame) -> np.ndarray:
        X = X[self.columns_]
        if self.backend == "xgboost":
            return np.asarray(self.clf_.predict(X, output_margin=True), dtype=float)
        return np.asarray(self.clf_.decision_function(X.to_numpy()), dtype=float)

    def score(self, data):
        return self._raw(self._matrix(data))

    # --- объяснения: вклады признаков и форма влияния (аддитивность делает их точными)
    def _groups(self):
        groups = {f: [f] for f in self.numeric}
        for f in self.categorical:
            groups[f] = [c for c in self.columns_ if c.startswith(f"{f}=")]
        return groups

    def contributions(self, data) -> pd.DataFrame:
        """Вклад каждого признака в оценку ячейки (лог-шансы). Сумма вкладов + base_value = score(data)."""
        return self.contributions_from_matrix(self._matrix(data)[self.columns_]).set_axis(data.index, axis=0)

    def shape_function(self, feature, data=None, n_points=100) -> pd.DataFrame:
        """Форма влияния признака: столбцы value и effect (лог-шансы относительно опорной ячейки)."""
        ref = self.ref_.to_numpy(dtype=float)
        base = float(self._raw(pd.DataFrame([ref], columns=self.columns_))[0])
        if feature in self.categorical:
            rows = []
            for level in self.levels_[feature]:
                probe = pd.DataFrame([ref], columns=self.columns_)
                for c in self._groups()[feature]:
                    probe[c] = 1.0 if c == f"{feature}={level}" else 0.0
                rows.append({"value": level, "effect": float(self._raw(probe)[0]) - base})
            return pd.DataFrame(rows)
        if data is None:
            raise ValueError("Для числового признака нужна таблица data (по ней берётся диапазон значений).")
        v = pd.to_numeric(data[feature], errors="coerce").dropna()
        grid = np.unique(np.quantile(v, np.linspace(0.0, 1.0, n_points)))
        probe = pd.DataFrame(np.tile(ref, (len(grid), 1)), columns=self.columns_)
        probe[feature] = grid
        return pd.DataFrame({"value": grid, "effect": self._raw(probe) - base})

    def feature_importance(self, data=None) -> pd.DataFrame:
        """Средний модуль вклада признака (по выборке из train или по переданной таблице)."""
        if data is None:
            contrib = self.contributions_from_matrix(self._sample_)
        else:
            contrib = self.contributions(data)
        imp = contrib.drop(columns="base_value").abs().mean()
        imp = (imp / imp.sum()) if imp.sum() > 0 else imp
        return imp.sort_values(ascending=False).rename("importance").rename_axis("feature").reset_index()

    def contributions_from_matrix(self, X: pd.DataFrame) -> pd.DataFrame:
        ref = self.ref_.to_numpy(dtype=float)
        base = float(self._raw(pd.DataFrame([ref], columns=self.columns_))[0])
        out = {}
        for feature, cols in self._groups().items():
            probe = pd.DataFrame(np.tile(ref, (len(X), 1)), columns=self.columns_, index=X.index)
            probe[cols] = X[cols].to_numpy()
            out[feature] = self._raw(probe) - base
        result = pd.DataFrame(out, index=X.index)
        result["base_value"] = base
        return result
