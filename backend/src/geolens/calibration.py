"""Калибровка: от ранжирующей оценки к проценту и вероятности (по честным out-of-fold оценкам).

Что именно калибруем. Метка «месторождение» - это только ИЗВЕСТНЫЕ объекты, остальные ячейки - неразмеченный фон.
Поэтому калиброванная величина p - это вероятность того, что в ячейке есть ИЗВЕСТНОЕ месторождение, то есть плотность
известных месторождений при данной оценке. Для ещё не открытых объектов это нижняя граница: ранжирование
сохраняется, абсолютный уровень зависит от изученности района. Об этом нужно писать на карте.

Порядок работы:
    1. oof = run_spatial_cv(...)["oof"]                     - оценки ячеек, которые модель не видела
    2. oof = add_percentiles(oof)                           - процентиль оценки внутри тестового фолда (шкала, общая для фолдов)
    3. cv = calibrate_cv(oof, "platt")                      - честная проверка калибровки: калибратор учится на 4 фолдах, применяется к 5-му
    4. cal = Calibrator("platt").fit(oof["u"], oof["is_deposit"])  - итоговый калибратор по всем фолдам
    5. p = cal.predict(percentile_rank(final_scores))       - вероятность для всех ячеек итоговой модели

Калибровка по 11 месторождениям грубая: используем двухпараметрическую кривую (platt) или монотонную ступенчатую
(isotonic); сложнее нельзя.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

from .woe import FOLD, TARGET

METHODS = ("platt", "isotonic")
_EPS = 1e-3  # защита от log(0) для самой верхней ячейки


def percentile_rank(scores) -> np.ndarray:
    """Процентиль оценки среди переданных ячеек: (0, 1], выше оценка - ближе к 1 (ничьи получают среднее)."""
    s = pd.Series(np.asarray(scores, dtype=float))
    return (s.rank(method="average", na_option="keep") / s.notna().sum()).to_numpy()


def _tail(u: np.ndarray) -> np.ndarray:
    """Растягивает верхний хвост: -ln(1 - u). Месторождения лежат в верхних процентилях, там и нужна точность."""
    return -np.log(1.0 - np.asarray(u, dtype=float) + _EPS)


class Calibrator:
    """Монотонное отображение процентиль оценки -> вероятность ячейки с известным месторождением."""

    def __init__(self, method="platt", n_bins=50):
        if method not in METHODS:
            raise ValueError(f"method должен быть одним из {METHODS}.")
        self.method, self.n_bins = method, n_bins

    def fit(self, u, y):
        u = np.asarray(u, dtype=float)
        y = np.asarray(y, dtype=float)
        ok = np.isfinite(u)
        u, y = u[ok], y[ok]
        if y.sum() == 0:
            raise ValueError("Для калибровки нужны месторождения.")
        self.flat_ = False
        if self.method == "platt":
            self.model_ = LogisticRegression(C=1e3, solver="lbfgs", max_iter=1000).fit(_tail(u).reshape(-1, 1), y.astype(int))
            self.slope_ = float(self.model_.coef_[0, 0])
            if self.slope_ <= 0:  # выше оценка - не чаще месторождения: у оценки нет силы, кривая не может убывать
                self.flat_ = True
        else:
            edges = np.unique(np.quantile(u, np.linspace(0, 1, self.n_bins + 1)))
            ids = np.clip(np.searchsorted(edges, u, side="right") - 1, 0, len(edges) - 2)
            frame = pd.DataFrame({"u": u, "y": y, "b": ids}).groupby("b").agg(u=("u", "mean"), y=("y", "mean"), n=("y", "size"))
            self.model_ = IsotonicRegression(y_min=0.0, y_max=1.0, increasing=True, out_of_bounds="clip")
            self.model_.fit(frame["u"], frame["y"], sample_weight=frame["n"])
        self.base_rate_ = float(y.mean())
        if self.method == "isotonic":
            self.flat_ = bool(np.ptp(self.model_.predict(np.linspace(u.min(), u.max(), 50))) == 0)
        return self

    @property
    def informative(self) -> bool:
        """False, если по честным оценкам выше оценка не означает чаще месторождения (калибровка выродилась в константу)."""
        return not self.flat_

    def predict(self, u) -> np.ndarray:
        u = np.asarray(u, dtype=float)
        out = np.full(u.shape, np.nan)
        ok = np.isfinite(u)
        if self.flat_:  # честный ответ при отсутствии связи: одинаковая вероятность (средняя доля) всюду
            out[ok] = self.base_rate_
        elif self.method == "platt":
            out[ok] = self.model_.predict_proba(_tail(u[ok]).reshape(-1, 1))[:, 1]
        else:
            out[ok] = self.model_.predict(u[ok])
        return out


# ------------------------------------------------------------------ работа с OOF

def add_percentiles(oof: pd.DataFrame) -> pd.DataFrame:
    """Добавляет столбец u: процентиль score_oof внутри своего фолда (оценки разных фолдов получены разными моделями)."""
    out = oof.copy()
    out["u"] = out.groupby(FOLD)["score_oof"].transform(lambda s: pd.Series(percentile_rank(s), index=s.index))
    return out


def calibrate_cv(oof: pd.DataFrame, method="platt", n_bins=50) -> pd.DataFrame:
    """Честная калибровка: для каждого фолда калибратор учится на остальных, предсказывает этот. Столбец p_cv."""
    data = oof if "u" in oof else add_percentiles(oof)
    parts = []
    for fold in sorted(data[FOLD].unique()):
        test = data[data[FOLD].eq(fold)]
        train = data[~data[FOLD].eq(fold)]
        if int(train[TARGET].sum()) == 0:
            continue
        cal = Calibrator(method, n_bins).fit(train["u"], train[TARGET])
        parts.append(test.assign(p_cv=cal.predict(test["u"]), p_const=float(train[TARGET].mean())))
    return pd.concat(parts)


def calibration_metrics(cv: pd.DataFrame) -> dict:
    """Качество вероятностей: Brier и log-loss против постоянной вероятности (доля месторождений в train-фолдах).

    skill > 0 значит, что калибровка лучше «одинаковой вероятности всюду». С 11 месторождениями это оценка,
    а не доказательство.
    """
    y = cv[TARGET].to_numpy(dtype=float)
    p = np.clip(cv["p_cv"].to_numpy(dtype=float), 1e-9, 1 - 1e-9)
    c = np.clip(cv["p_const"].to_numpy(dtype=float), 1e-9, 1 - 1e-9)
    brier, brier_c = float(np.mean((p - y) ** 2)), float(np.mean((c - y) ** 2))
    ll = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
    ll_c = float(-np.mean(y * np.log(c) + (1 - y) * np.log(1 - c)))
    return {"brier": brier, "brier_const": brier_c, "brier_skill": 1 - brier / brier_c,
            "logloss": ll, "logloss_const": ll_c, "logloss_skill": 1 - ll / ll_c,
            "observed_total": float(y.sum()), "predicted_total": float(cv["p_cv"].sum())}


BANDS = (0.0, 0.5, 0.75, 0.9, 0.95, 0.99, 1.0)


def calibration_table(u, y, p, bands=BANDS) -> pd.DataFrame:
    """Сравнение «предсказано / наблюдалось» по полосам процентиля (верх шкалы - в конце).

    Столбцы: полоса, число ячеек, наблюдаемых месторождений, ожидаемых по модели (сумма p), отношение.
    """
    frame = pd.DataFrame({"u": np.asarray(u, dtype=float), "y": np.asarray(y, dtype=float), "p": np.asarray(p, dtype=float)})
    frame["band"] = pd.cut(frame["u"], bins=list(bands), include_lowest=True)
    t = frame.groupby("band", observed=True).agg(cells=("y", "size"), observed=("y", "sum"), expected=("p", "sum")).reset_index()
    t["observed_over_expected"] = t["observed"] / t["expected"].replace(0, np.nan)
    t["band"] = t["band"].astype(str)
    return t


def relative_intensity(p) -> np.ndarray:
    """p / среднее p по району: 1 - средняя ячейка, 5 - в пять раз выше среднего."""
    p = np.asarray(p, dtype=float)
    return p / np.nanmean(p)


def probability_of_any(p_cells) -> float:
    """Вероятность хотя бы одного известного месторождения в наборе ячеек (независимость ячеек - допущение)."""
    p = np.clip(np.asarray(p_cells, dtype=float), 0.0, 1.0 - 1e-12)
    return float(1.0 - np.exp(np.sum(np.log1p(-p))))
