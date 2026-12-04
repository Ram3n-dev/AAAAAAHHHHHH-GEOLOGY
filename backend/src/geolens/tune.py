"""Подбор гиперпараметров без утечки: случайный поиск на пространственных фолдах.

Два режима:

1. search(...)  — «обычный» подбор: перебираем наборы параметров, каждый оцениваем пространственной
   CV на ВСЕЙ таблице региона (Henan). Лучшее значение здесь оптимистично: параметры выбраны
   по тем же фолдам, на которых измерены. Годится, чтобы ЗАФИКСИРОВАТЬ настройки.

2. AutoTuneModel — вложенная (nested) проверка: модель, которая сама подбирает параметры, но только
   по train-части (внутри неё свои пространственные фолды). Передаём её в run_spatial_cv как обычную
   модель — получаем честную оценку «подбор + обучение + тест на нетронутой территории».
   Дороже в n_outer × n_trials × n_inner раз.

Порядок работы с внешним датасетом: search на Henan -> записать лучшие параметры в конфиг ->
nested-оценка на Henan (честная цифра) -> ровно один раз применить зафиксированные параметры к Енисею.
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from .folds import make_block_folds
from .metrics import summarize_folds
from .validation import run_spatial_cv
from .woe import FOLD, TARGET

# Пространства поиска: списки допустимых значений, берём равновероятно.
RF_SPACE = {
    "min_samples_leaf": [1, 3, 5, 10, 20, 40],
    "max_features": ["sqrt", "log2", 0.3, 0.5],
    "max_depth": [None, 6, 10, 16],
    "max_samples": [None, 0.5, 0.8],
}
XGB_SPACE = {
    "max_depth": [2, 3, 4, 6],
    "learning_rate": [0.02, 0.05, 0.1],
    "n_estimators": [100, 200, 400],
    "min_child_weight": [1, 5, 10, 20],
    "subsample": [0.6, 0.8, 1.0],
    "colsample_bytree": [0.4, 0.6, 0.8, 1.0],
    "reg_lambda": [1.0, 5.0, 20.0],
    "gamma": [0.0, 1.0, 5.0],
}


def sample_params(space: dict, n_trials: int, seed: int = 42) -> list[dict]:
    """n_trials разных наборов параметров; первый — пустой (= значения по умолчанию, точка отсчёта)."""
    rng = np.random.default_rng(seed)
    names = sorted(space)
    combos, seen = [{}], {()}
    max_unique = int(np.prod([len(space[n]) for n in names]))
    attempts = 0
    while len(combos) < min(n_trials, max_unique + 1) and attempts < 50 * n_trials:
        attempts += 1
        pick = {n: space[n][int(rng.integers(len(space[n])))] for n in names}
        key = tuple((n, repr(pick[n])) for n in names)
        if key not in seen:
            seen.add(key)
            combos.append(pick)
    return combos


def objective(per_fold: pd.DataFrame) -> float:
    """Доля найденных месторождений (found_expected / все), усреднённая по долям площади в per_fold."""
    summary = summarize_folds(per_fold)
    return float(summary["recall_expected"].mean())


def search(data, make_model, space, n_trials=20, fractions=(0.05, 0.10), buffer_km=0.0, seed=42,
           verbose=False) -> pd.DataFrame:
    """Случайный поиск. make_model(params: dict) -> новая модель. Возвращает таблицу, лучшее сверху.

    Цель — средняя доля найденных объектов в top-5% и top-10% площади (суммируется по фолдам).
    Ничьи в цели решает порядок испытаний: параметры по умолчанию (trial 0) выигрывают у равных.
    """
    rows = []
    for i, params in enumerate(sample_params(space, n_trials, seed)):
        t0 = time.time()
        result = run_spatial_cv(data, lambda p=params: make_model(p), fractions, buffer_km)
        summary = summarize_folds(result["per_fold"]).set_index("area_fraction")
        row = {"trial": i, "params": params, "objective": objective(result["per_fold"]),
               "seconds": round(time.time() - t0, 1)}
        for frac, r in summary.iterrows():
            row[f"found_top{int(round(frac * 100))}pct"] = round(float(r["found_expected"]), 2)
        rows.append(row)
        if verbose:
            print(f"trial {i:>3}: objective={row['objective']:.3f}  {params or 'defaults'}  ({row['seconds']} s)", flush=True)
    table = pd.DataFrame(rows)
    return table.sort_values(["objective", "trial"], ascending=[False, True], kind="stable").reset_index(drop=True)


class AutoTuneModel:
    """Модель, подбирающая параметры внутри fit() ТОЛЬКО по переданному train (вложенная CV)."""

    def __init__(self, make_model, space, n_trials=12, fractions=(0.05, 0.10), buffer_km=0.0,
                 inner_folds=4, block_km=15.0, seed=42):
        self.make_model, self.space, self.n_trials = make_model, space, n_trials
        self.fractions, self.buffer_km = fractions, buffer_km
        self.inner_folds, self.block_km, self.seed = inner_folds, block_km, seed
        self.name = "autotune"

    def fit(self, train):
        inner = train.copy()
        inner[FOLD] = make_block_folds(inner["x"], inner["y"], inner[TARGET], self.block_km, self.inner_folds, self.seed)
        self.trials_ = search(inner, self.make_model, self.space, self.n_trials, self.fractions, self.buffer_km, self.seed)
        self.best_params_ = self.trials_.iloc[0]["params"]
        self.model_ = self.make_model(self.best_params_).fit(train)
        return self

    def score(self, data):
        return self.model_.score(data)

    def coverage(self, data):
        return self.model_.coverage(data)
