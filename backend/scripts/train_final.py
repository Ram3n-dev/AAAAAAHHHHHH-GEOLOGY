"""Финальное обучение модели на ВСЕЙ таблице региона и выгрузка для интеграции.

Из корня репозитория:
    python backend/scripts/train_final.py configs/yenisei.json --model rf --feature-set <набор> --params configs/tuned/henan_rf.json
Результат в models/<регион>/:
    <model>.joblib          — обученная модель (интерфейс: .score(df), .feature_importance(), .contributions(df))
    <model>_scores.csv      — x, y, score, percentile для каждой ячейки (для карты перспективности)
    <model>_importance.csv  — важность признаков
    <model>_manifest.json   — вход (sha256), параметры, версии библиотек
Оценка из такого обучения НЕ является проверкой качества: качество — только пространственная CV (run_protocol).
Важно: score — оценка для ранжирования, а не вероятность месторождения.
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from geolens import RandomForestModel, XGBoostModel, prepare_table, resolve_features, save_fitted
from geolens.validation import sha256_file


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config")
    ap.add_argument("--model", choices=["rf", "xgboost"], required=True)
    ap.add_argument("--feature-set", required=True)
    ap.add_argument("--params", help="JSON с параметрами из tune_models.py (по умолчанию — значения по умолчанию)")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))["protocol"]
    data = prepare_table(cfg, root)
    features = resolve_features(list(data.columns), cfg["feature_sets"][args.feature_set])
    params = json.loads(Path(args.params).read_text(encoding="utf-8"))["params"] if args.params else {}
    cls = RandomForestModel if args.model == "rf" else XGBoostModel
    model = cls(features, params=params, random_state=args.seed).fit(data)

    out = root / "models" / Path(cfg["out_dir"]).name
    out.mkdir(parents=True, exist_ok=True)
    save_fitted(model, out / f"{args.model}.joblib")
    scores = pd.DataFrame({"x": data.x, "y": data.y, "score": model.score(data)})
    scores["percentile"] = scores.score.rank(pct=True)
    scores.to_csv(out / f"{args.model}_scores.csv", index=False)
    model.feature_importance().to_csv(out / f"{args.model}_importance.csv", index=False)

    import sklearn
    versions = {"scikit-learn": sklearn.__version__}
    if args.model == "xgboost":
        import xgboost
        versions["xgboost"] = xgboost.__version__
    (out / f"{args.model}_manifest.json").write_text(json.dumps({
        "input_sha256": sha256_file(root / cfg["table"]), "table": cfg["table"], "features": features,
        "params": model.params, "seed": args.seed, "versions": versions,
        "note": "score — ранжирующая оценка, не вероятность; качество смотреть только в пространственной CV",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Готово: {out}")
    print(model.feature_importance().head(10).round(4).to_string(index=False))


if __name__ == "__main__":
    sys.exit(main())
