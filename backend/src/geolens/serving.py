"""Модели на деревьях для бэкенда: загрузка, оценка ячеек, объяснение клика (SHAP).

Работает с любой моделью geolens, у которой есть features, score(df) и contributions(df)
(столбцы-признаки + base_value, сумма строки = score): XGBoostModel (TreeSHAP внутри xgboost,
пакет shap не нужен) и BoostingGAMModel.

    model = load_tree_model("data/processed/xgb_model.joblib", FEATURES)
    scores = score_tree(df, model)                  # то же, что score_woe(df, woe_model)
    explanation, base = explain_tree_cell(row, model)

Вклады измеряются в лог-шансах «сырой суммы деревьев». Это шкала ранжирования, не вероятность:
у модели обучен вес классов (scale_pos_weight), и калибровка на Енисее пока не работает.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def load_tree_model(path, features):
    """Читает обученную модель и проверяет, что признаки совпадают с признаками бэкенда."""
    import joblib

    model = joblib.load(Path(path))  # без установленного xgboost здесь будет ImportError/ModuleNotFoundError
    for attr in ("features", "score", "contributions"):
        if not hasattr(model, attr):
            raise ValueError(f"{Path(path).name}: у модели нет {attr}; ожидается XGBoostModel из geolens.")
    if list(model.features) != list(features):
        raise ValueError(f"{Path(path).name}: признаки модели {list(model.features)} не совпадают с признаками бэкенда "
                         f"{list(features)}. Новый признак добавляется согласованно: колонка + FEATURES + переобучение.")
    return model


def score_tree(df: pd.DataFrame, model) -> pd.Series:
    return pd.Series(np.asarray(model.score(df), dtype=float), index=df.index)


def explain_tree_cell(row: pd.Series, model) -> tuple[pd.DataFrame, float]:
    """Вклады признаков одной ячейки: (таблица feature / value / contribution по убыванию |вклада|, base_value)."""
    frame = row.to_frame().T.infer_objects()
    contrib = model.contributions(frame).iloc[0]
    base = float(contrib.get("base_value", 0.0))
    contrib = contrib.drop(labels=["base_value"], errors="ignore")
    out = pd.DataFrame({
        "feature": list(contrib.index),
        "value": [row[f] for f in contrib.index],
        "contribution": contrib.to_numpy(dtype=float),
    })
    out = out.reindex(out["contribution"].abs().sort_values(ascending=False).index).reset_index(drop=True)
    return out, base


def check_additivity(model, df: pd.DataFrame, n: int = 200, seed: int = 0, tol: float = 1e-3) -> float:
    """Самопроверка при запуске: base_value + сумма вкладов == score. Возвращает макс. расхождение."""
    sample = df.sample(min(n, len(df)), random_state=seed)
    contrib = model.contributions(sample)
    total = contrib.drop(columns="base_value").sum(axis=1) + contrib["base_value"]
    gap = float(np.abs(total.to_numpy() - np.asarray(model.score(sample), dtype=float)).max())
    if gap > tol:
        raise ValueError(f"Вклады не сходятся с оценкой модели (макс. расхождение {gap:.2e}): объяснения ненадёжны.")
    return gap
