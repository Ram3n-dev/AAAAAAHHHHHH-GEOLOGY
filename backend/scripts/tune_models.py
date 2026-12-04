"""Подбор гиперпараметров RF / XGBoost на пространственных фолдах (регион с достаточным числом объектов — Henan).

Из корня репозитория:
    python backend/scripts/tune_models.py configs/henan.json --model rf --feature-set evidence --trials 20
    python backend/scripts/tune_models.py configs/henan.json --model xgboost --feature-set evidence --trials 30
    python backend/scripts/tune_models.py configs/henan.json --model rf --feature-set evidence --nested --trials 10

Что получится:
    results/<регион>/tuning_<model>.csv        — все испытанные наборы и их качество
    configs/tuned/<регион>_<model>.json        — ЛУЧШИЕ параметры (их подхватывает конфиг через "params_file")
С --nested дополнительно: results/<регион>/nested_<model>.csv — честная оценка «подбор + тест».

Правило: подобрали на Henan -> записали в журнал решений -> ЗАМОРОЗИЛИ -> один раз применили к Енисею.
Подбирать параметры на Енисее (11 объектов) нельзя: цифры будут шумом, а выбор — подгонкой.
"""
import argparse
import json
import sys
from pathlib import Path

from geolens import (
    RF_SPACE,
    XGB_SPACE,
    AutoTuneModel,
    RandomForestModel,
    XGBoostModel,
    prepare_table,
    resolve_features,
    run_spatial_cv,
    search,
    summarize_folds,
)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config")
    ap.add_argument("--model", choices=["rf", "xgboost"], required=True)
    ap.add_argument("--feature-set", required=True, help="имя набора из protocol.feature_sets")
    ap.add_argument("--trials", type=int, default=20, help="сколько наборов параметров пробуем (включая значения по умолчанию)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--nested", action="store_true", help="честная оценка: подбор внутри каждого train-фолда (долго)")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))["protocol"]
    region = Path(cfg["out_dir"]).name
    data = prepare_table(cfg, root)
    features = resolve_features(list(data.columns), cfg["feature_sets"][args.feature_set])
    cls, space = (RandomForestModel, RF_SPACE) if args.model == "rf" else (XGBoostModel, XGB_SPACE)
    make = lambda params: cls(features, params=params, random_state=args.seed)
    buffer_km = float(cfg.get("buffer_km", 0.0))
    out_dir = root / cfg["out_dir"]

    print(f"{region}: {len(data)} ячеек, {int(data.is_deposit.sum())} месторождений, {len(features)} признаков")
    trials = search(data, make, space, args.trials, buffer_km=buffer_km, seed=args.seed, verbose=True)
    best = trials.iloc[0]
    default = trials[trials.trial == 0].iloc[0]
    print(f"\nЛучший набор: {best.params}\n  цель {best.objective:.3f} (по умолчанию: {default.objective:.3f})")

    flat = trials.assign(params=trials.params.map(json.dumps))
    out_dir.mkdir(parents=True, exist_ok=True)
    flat.to_csv(out_dir / f"tuning_{args.model}.csv", index=False, encoding="utf-8")
    tuned = root / "configs" / "tuned" / f"{region}_{args.model}.json"
    tuned.parent.mkdir(parents=True, exist_ok=True)
    tuned.write_text(json.dumps({
        "model": args.model, "region": region, "feature_set": args.feature_set, "params": best.params,
        "objective": best.objective, "default_objective": default.objective, "trials": args.trials,
        "seed": args.seed, "note": "Подобрано на пространственных фолдах региона; оценка оптимистична. Заморозить до применения к Енисею.",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Параметры записаны: {tuned}")

    if args.nested:
        print("\nВложенная оценка (подбор внутри каждого train-фолда)...")
        factory = lambda: AutoTuneModel(make, space, n_trials=args.trials, buffer_km=buffer_km, seed=args.seed)
        result = run_spatial_cv(data, factory, tuple(cfg.get("fractions", (0.01, 0.05, 0.10))), buffer_km)
        summary = summarize_folds(result["per_fold"])
        print(summary[["area_fraction", "found_min", "found_expected", "found_max", "random_expected", "n_positive",
                       "lift_vs_random"]].round(2).to_string(index=False))
        summary.to_csv(out_dir / f"nested_{args.model}.csv", index=False, encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
