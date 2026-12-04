"""Глобальный WoE и Бустинг-GAM: протокол, калибровка, карты, таблицы. Один запуск делает всё.

Из корня репозитория:
    python backend/scripts/run_new_models.py configs/yenisei_new.json
    python backend/scripts/run_new_models.py configs/yenisei_new.json --skip-protocol     # только отчёт по report-моделям
    python backend/scripts/run_new_models.py configs/yenisei_new.json --no-figures        # без картинок

Что получится в results/<out_dir>/:
    summary.csv, deposit_ranks.csv, ...      - обычный протокол (все наборы признаков x все модели), как у run_protocol.py
    <набор>/<модель>/oof.csv                 - оценки ячеек, которые модель не видела
    <набор>/<модель>/success_curve.csv       - кривая успеха
    <набор>/<модель>/calibration_*.csv       - калибровка: ожидалось и наблюдалось; метрики вероятностей
    <набор>/<модель>/cell_predictions.csv    - КАЖДАЯ ячейка: оценка, процентиль, вероятность, интервал (если есть)
    <набор>/<модель>/deposits.csv            - где оказалось каждое известное месторождение (по out-of-fold оценке)
    <набор>/<модель>/*.png                   - карты и графики
    multiseed.csv                            - устойчивость: те же модели на нескольких разбиениях на фолды
"""
import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from geolens import (
    Calibrator,
    add_percentiles,
    calibrate_cv,
    calibration_metrics,
    calibration_table,
    make_block_folds,
    percentile_rank,
    prepare_table,
    resolve_features,
    run_protocol,
    run_spatial_cv,
    success_auc,
    success_curve,
)
from geolens.calibration import relative_intensity
from geolens.metrics import random_budget
from geolens.protocol import make_factory
from geolens.woe import FOLD, TARGET


def model_specs(cfg, features, categorical, root):
    """Имя -> (спецификация, фабрика) для всех моделей конфига."""
    out = {}
    for spec in cfg["models"]:
        name, factory = make_factory(spec, features, categorical, root)
        out[name] = (spec, factory)
    return out


def save_figure(fig, path):
    fig.savefig(path, dpi=130)
    import matplotlib.pyplot as plt

    plt.close(fig)


def report_one(data, cfg, rep, fs_name, name, factory, out_dir, figures):
    fractions = tuple(cfg.get("fractions", (0.01, 0.05, 0.10)))
    buffer_km = float(cfg.get("buffer_km", 0.0))
    folder = out_dir / fs_name / name
    folder.mkdir(parents=True, exist_ok=True)
    method = rep.get("calibration", "platt")

    # 1. честные оценки и кривая успеха
    result = run_spatial_cv(data, factory, fractions, buffer_km)
    oof = add_percentiles(result["oof"])
    oof.to_csv(folder / "oof.csv", index=False, encoding="utf-8")
    curve = success_curve(result["oof"])
    curve.to_csv(folder / "success_curve.csv", index=False, encoding="utf-8")
    auc = success_auc(curve)

    # 2. калибровка: честная (по фолдам) и итоговая
    cv = calibrate_cv(oof, method)
    metrics = calibration_metrics(cv)
    table = calibration_table(cv["u"], cv[TARGET], cv["p_cv"])
    table.to_csv(folder / f"calibration_{method}.csv", index=False, encoding="utf-8")
    (folder / f"calibration_{method}_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    cal = Calibrator(method).fit(oof["u"], oof[TARGET])

    # 3. итоговая модель на всех ячейках и таблица по ячейкам
    model = factory().fit(data)
    import joblib

    joblib.dump({"model": model, "calibrator": cal, "features": list(model.features), "table": cfg["table"]},
                folder / "model_and_calibrator.joblib")
    if hasattr(model, "serving_model"):  # файл для бэкенда: обычный формат woe.py (save_model); живой woe_model.json не трогаем
        from geolens import load_model, score_woe

        model.save_serving(folder / "woe_model_global_exploratory.json")
        check = score_woe(data, load_model(folder / "woe_model_global_exploratory.json")).to_numpy()
        diff = float(np.abs(check - model.score(data)).max())
        print(f"    serving-файл записан; макс. расхождение с score(): {diff:.2e}"
              + ("" if not model.n_bootstrap else " (для бутстреп-модели ожидаемо > 0: файл хранит веса модели на всех данных)"))
    score = np.asarray(model.score(data), dtype=float)
    u_final = percentile_rank(score)
    p_final = cal.predict(u_final)
    cells = data[[c for c in ["x", "y", "latitude", "longitude", TARGET, "deposit_name", FOLD] if c in data]].copy()
    cells["score_final"] = score
    cells["percentile_final"] = u_final
    cells["p_calibrated"] = p_final
    cells["rel_intensity"] = relative_intensity(p_final)
    got = oof.set_index(["x", "y"])[["u", "p_cv"]] if "p_cv" in oof else None
    cv_idx = cv.set_index(["x", "y"])[["u", "p_cv"]].rename(columns={"u": "percentile_oof", "p_cv": "p_oof_calibrated"})
    cells = cells.join(cv_idx, on=["x", "y"])
    if hasattr(model, "score_interval"):
        try:
            lo, hi = model.score_interval(data)
            cells["score_lo"], cells["score_hi"] = lo, hi
            cells["score_uncertainty"] = hi - lo
        except ValueError:
            pass
    cells.to_csv(folder / "cell_predictions.csv", index=False, encoding="utf-8")

    # 4. месторождения: где они оказались по out-of-fold оценке
    dep = cells[cells[TARGET].eq(1)][[c for c in ["deposit_name", "x", "y", FOLD, "percentile_oof", "p_oof_calibrated",
                                                  "percentile_final", "p_calibrated"] if c in cells]].copy()
    dep["oof_top_share"] = 1.0 - dep["percentile_oof"]  # 0.03 = попало в верхние 3% своего фолда
    dep = dep.sort_values("percentile_oof", ascending=False)
    dep.to_csv(folder / "deposits.csv", index=False, encoding="utf-8")

    # 5. объяснения (если модель умеет)
    shapes = {}
    if hasattr(model, "contributions"):
        contrib = model.contributions(data)
        contrib.insert(0, "y", data["y"].to_numpy())
        contrib.insert(0, "x", data["x"].to_numpy())
        contrib.to_csv(folder / "cell_contributions.csv", index=False, encoding="utf-8")
    if hasattr(model, "shape_function"):
        for f in model.features:
            shapes[f] = model.shape_function(f, data)
        model.feature_importance().to_csv(folder / "feature_importance.csv", index=False, encoding="utf-8")

    # 6. картинки
    if figures:
        from geolens import plots

        deposits = data[data[TARGET].eq(1)][[c for c in ["x", "y", "deposit_name"] if c in data]]
        oof_by_cell = cells["percentile_oof"].to_numpy()
        save_figure(plots.plot_map(data, oof_by_cell, f"{name} ({fs_name}): процентиль оценки, out-of-fold (контур: верхние 10%)",
                                   deposits, label="процентиль (1 = самые перспективные)", vmin=0.5, vmax=1.0,
                                   top_mask=oof_by_cell >= 0.9), folder / "map_percentile_oof.png")
        save_figure(plots.plot_map(data, cells["p_oof_calibrated"], f"{name} ({fs_name}): калиброванная вероятность, out-of-fold",
                                   deposits, label="p: ячейка содержит известное месторождение", log=True,
                                   vmin=max(float(np.nanmin(cells['p_oof_calibrated'])), 1e-6)), folder / "map_probability_oof.png")
        save_figure(plots.plot_map(data, p_final, f"{name} ({fs_name}): итоговая модель (месторождения в обучении: оценка на них завышена)",
                                   deposits, label="p (калиброванная)", log=True, vmin=max(float(np.nanmin(p_final)), 1e-6)),
                    folder / "map_probability_final.png")
        if "score_uncertainty" in cells:
            save_figure(plots.plot_map(data, cells["score_uncertainty"], f"{name}: неопределённость оценки (разброс по бутстрепу месторождений)",
                                       deposits, label="hi - lo (5-95%)", cmap="viridis"), folder / "map_uncertainty.png")
        save_figure(plots.plot_calibration(table), folder / "calibration.png")
        if shapes:
            save_figure(plots.plot_shape_functions(shapes), folder / "shape_functions.png")

    if not cal.informative:
        print(f"    ВНИМАНИЕ: {name}: по честным оценкам выше оценка не означает чаще месторождения; калибровка выродилась в "
              f"константу, карту вероятности нельзя использовать для решений.")
    print(f"  {fs_name}/{name}: AUC кривой успеха {auc:.3f}; Brier skill {metrics['brier_skill']:.3f}; "
          f"ожидалось {metrics['predicted_total']:.1f}, наблюдалось {metrics['observed_total']:.0f} месторождений")
    return {"feature_set": fs_name, "model": name, "success_auc": auc, "calibration_informative": bool(cal.informative), **metrics}, curve


def multiseed(data, cfg, rep, factories, features):
    fractions = tuple(cfg.get("fractions", (0.01, 0.05, 0.10)))
    buffer_km = float(cfg.get("buffer_km", 0.0))
    f = cfg.get("folds", {"block_km": 15, "n_folds": 5})
    crit = rep.get("criterion", {"fraction": 0.1, "min_found": 4})
    rows = []
    for seed in rep.get("fold_seeds", [42]):
        d = data.copy()
        d[FOLD] = make_block_folds(d.x, d.y, d[TARGET], f.get("block_km", 15), f.get("n_folds", 5), seed)
        for name, factory in factories.items():
            res = run_spatial_cv(d, factory, fractions, buffer_km)
            pf = res["per_fold"]
            at = pf[np.isclose(pf["area_fraction"], crit["fraction"])]
            budget = random_budget(at.test_cells.tolist(), at.test_deposits.tolist(), (crit["fraction"],))
            p_rand = float(budget[budget.found.eq(crit["min_found"])]["p_at_least"].iloc[0]) if (budget.found == crit["min_found"]).any() else 0.0
            rows.append({"model": name, "fold_seed": seed, "found_expected": float(at.found_expected.sum()),
                         "random_expected": float(at.random_expected.sum()), "p_random_at_least_min": p_rand})
    table = pd.DataFrame(rows)
    summary = table.groupby("model").agg(found_mean=("found_expected", "mean"), found_min=("found_expected", "min"),
                                         found_max=("found_expected", "max"), random_expected=("random_expected", "mean"),
                                         p_random=("p_random_at_least_min", "mean")).reset_index()
    return table, summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config")
    ap.add_argument("--skip-protocol", action="store_true")
    ap.add_argument("--no-figures", action="store_true")
    ap.add_argument("--skip-multiseed", action="store_true")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    full = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg, rep = full["protocol"], full.get("report", {})
    out_dir = root / cfg["out_dir"]
    pd.set_option("display.width", 200, "display.max_columns", 30)

    if not args.skip_protocol:
        print("=== 1. Протокол: все наборы признаков x все модели ===")
        tables = run_protocol(cfg, root=root)
        s = tables["summary"]
        cols = ["feature_set", "model", "area_fraction", "found_min", "found_expected", "found_max", "random_expected", "n_positive"]
        print(s[cols].round(2).to_string(index=False))

    data = prepare_table(cfg, root)
    fs_name = rep["feature_set"]
    features = resolve_features(list(data.columns), cfg["feature_sets"][fs_name])
    cat_names = set(cfg.get("categorical", ()))
    categorical = [c for c in features if c in cat_names]
    specs = model_specs(cfg, features, categorical, root)
    wanted = list(rep["models"])
    missing = [m for m in wanted + [rep.get("reference")] if m and m not in specs]
    if missing:
        sys.exit(f"В report указаны модели, которых нет в models: {missing}. Есть: {sorted(specs)}")

    print(f"\n=== 2. Отчёт: набор {fs_name}, модели {wanted} ===")
    figures = not args.no_figures
    if figures:
        try:
            import matplotlib  # noqa: F401
        except ImportError:
            print("matplotlib не установлен: картинки пропущены (pip install -e \".[notebooks]\").")
            figures = False
    rows, curves = [], {}
    for name in wanted + ([rep["reference"]] if rep.get("reference") else []):
        row, curve = report_one(data, cfg, rep, fs_name, name, specs[name][1], out_dir, figures)
        rows.append(row)
        curves[name] = curve
    pd.DataFrame(rows).to_csv(out_dir / "report_summary.csv", index=False, encoding="utf-8")
    if figures:
        from geolens import plots

        save_figure(plots.plot_success_curves(curves, f"Кривая успеха, {fs_name} (out-of-fold)"), out_dir / fs_name / "success_curves.png")

    if not args.skip_multiseed and rep.get("fold_seeds"):
        print(f"\n=== 3. Устойчивость к разбиению на фолды (seeds {rep['fold_seeds']}) ===")
        names = wanted + ([rep["reference"]] if rep.get("reference") else [])
        table, summary = multiseed(data, cfg, rep, {n: specs[n][1] for n in names}, features)
        table.to_csv(out_dir / "multiseed.csv", index=False, encoding="utf-8")
        summary.to_csv(out_dir / "multiseed_summary.csv", index=False, encoding="utf-8")
        print(summary.round(3).to_string(index=False))
        crit = rep.get("criterion", {"fraction": 0.1, "min_found": 4})
        print(f"\nЗаранее объявленный критерий: не менее {crit['min_found']} месторождений в верхних {int(crit['fraction'] * 100)}% "
              f"в среднем по разбиениям (p_random - вероятность такого результата при случайном выборе).")
        for _, r in summary.iterrows():
            verdict = "ВЫПОЛНЕН" if r.found_mean >= crit["min_found"] else "не выполнен"
            print(f"  {r.model}: среднее {r.found_mean:.2f} (от {r.found_min:.1f} до {r.found_max:.1f}) - {verdict}")
    print(f"\nГотово: {out_dir}")


if __name__ == "__main__":
    warnings.filterwarnings("ignore", category=FutureWarning)
    main()
