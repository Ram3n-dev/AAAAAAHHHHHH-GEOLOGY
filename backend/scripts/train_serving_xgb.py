"""Обучение XGBoost для бэкенда: честная оценка (пространственная CV по fold_id) + итоговая модель на всей таблице.

Из корня репозитория:
    python backend/scripts/train_serving_xgb.py configs/serving_xgb.json
Создаёт (пути из конфига):
    data/processed/xgb_model.joblib       — обученная модель (читает backend/FastApiBackend/main.py)
    data/processed/xgb_model_meta.json    — параметры, seed, хеш таблицы, версии, OOF-метрики (показываются в /api/models)
Правила те же, что для WoE: сначала OOF, потом интеграция; метки версии v1 (11 объектов); holdout не использовать.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from geolens import WoEModel, XGBoostModel, check_additivity, prepare_table, random_budget, run_spatial_cv, save_fitted, summarize_folds
from geolens.validation import sha256_file
from geolens.woe import TARGET


class BlendModel:
    """Совместная оценка для проверки: среднее перцентилей WoE и XGBoost внутри проверяемого блока."""

    def __init__(self, features, categorical, params, seed):
        self.woe = WoEModel(features, 5, 0.5, categorical, missing_as_neutral=False)
        self.xgb = XGBoostModel(features, categorical=categorical, params=params, random_state=seed)

    def fit(self, train):
        self.woe.fit(train)
        self.xgb.fit(train)
        return self

    def score(self, data):
        woe = pd.Series(np.asarray(self.woe.score(data), dtype=float)).rank(pct=True)
        xgb = pd.Series(np.asarray(self.xgb.score(data), dtype=float)).rank(pct=True)
        return ((woe + xgb) / 2.0).to_numpy()


def summarize(res, name, crit):
    summary = summarize_folds(res["per_fold"].assign(model=name), keys=["model"])
    row = summary[np.isclose(summary.area_fraction, crit["fraction"])].iloc[0]
    results = {f"top_{int(r.area_fraction * 100)}pct": {"found_min": int(r.found_min), "found_expected": round(float(r.found_expected), 2),
                                                       "found_max": int(r.found_max), "random_expected": round(float(r.random_expected), 2),
                                                       "n_deposits": int(r.n_positive)} for r in summary.itertuples()}
    return summary, row, results, bool(row.found_expected >= crit["min_found"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config")
    args = ap.parse_args()
    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    data = prepare_table(cfg, root)
    features, categorical = cfg["features"], cfg.get("categorical", [])
    cv = cfg["cv"]
    fractions = tuple(cv["fractions"])
    factory = lambda: XGBoostModel(features, categorical=categorical, params=cfg["params"], random_state=cfg["seed"])

    print("1. Пространственная кросс-валидация (честная оценка)...")
    res = run_spatial_cv(data, factory, fractions, cv.get("buffer_km", 0.0))
    per = res["per_fold"]
    summary = summarize_folds(per.assign(model="xgboost"), keys=["model"])
    crit = cv["criterion"]
    row = summary[np.isclose(summary.area_fraction, crit["fraction"])].iloc[0]
    oof = {f"top_{int(r.area_fraction * 100)}pct": {"found_min": int(r.found_min), "found_expected": round(float(r.found_expected), 2),
                                                    "found_max": int(r.found_max), "random_expected": round(float(r.random_expected), 2),
                                                    "n_deposits": int(r.n_positive)} for r in summary.itertuples()}
    passed = bool(row.found_expected >= crit["min_found"])
    print(summary[["area_fraction", "found_min", "found_expected", "found_max", "random_expected", "n_positive"]].round(2).to_string(index=False))
    print(f"Критерий П-4 (>= {crit['min_found']} из {int(row.n_positive)} в топ-{int(crit['fraction'] * 100)}%): "
          f"{'ВЫПОЛНЕН' if passed else 'НЕ ВЫПОЛНЕН'}")

    print("1б. Совместная оценка (WoE + XGBoost), те же блоки и буфер...")
    blend_res = run_spatial_cv(data, lambda: BlendModel(features, categorical, cfg["params"], cfg["seed"]),
                               fractions, cv.get("buffer_km", 0.0))
    b_summary, b_row, b_results, b_passed = summarize(blend_res, "blend", crit)
    print(b_summary[["area_fraction", "found_min", "found_expected", "found_max", "random_expected", "n_positive"]].round(2).to_string(index=False))
    print(f"Критерий П-4 для совместной оценки: {'ВЫПОЛНЕН' if b_passed else 'НЕ ВЫПОЛНЕН'}")

    print("2. Итоговая модель на всей таблице...")
    model = factory().fit(data)
    gap = check_additivity(model, data)
    print(f"   сумма вкладов SHAP + base_value совпадает с оценкой (макс. расхождение {gap:.1e})")
    out_model, out_meta = root / cfg["out"]["model"], root / cfg["out"]["meta"]
    save_fitted(model, out_model)

    import sklearn
    import xgboost

    meta = {
        "model": "xgboost", "features": features, "categorical": categorical, "params": model.params, "seed": cfg["seed"],
        "table": cfg["table"], "table_sha256": sha256_file(root / cfg["table"]), "n_cells": int(len(data)),
        "n_deposits": int(data[TARGET].sum()), "labels_version": "v1",
        "versions": {"xgboost": xgboost.__version__, "scikit-learn": sklearn.__version__, "pandas": pd.__version__},
        "oof": {"buffer_km": cv.get("buffer_km", 0.0), "block_folds": "fold_id из таблицы", "results": oof,
                "criterion": crit, "criterion_passed": passed,
                "blend": {"results": b_results, "criterion_passed": b_passed,
                          "note": "среднее перцентилей WoE и XGBoost внутри проверяемого блока"}},
        "explanations": "TreeSHAP (xgboost pred_contribs), лог-шансы сырой суммы деревьев; сумма вкладов + base_value = score",
        "note": "Оценка ранжирует ячейки, это не вероятность месторождения. Месторождения в обучении: на них оценка завышена.",
        "importance": {r.feature: round(float(r.importance), 4) for r in model.feature_importance().itertuples()},
    }
    out_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Готово: {out_model}\n        {out_meta}")


if __name__ == "__main__":
    sys.exit(main())
