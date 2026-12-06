"""
GeoLens backend (костыльный пока что)
"""

import pandas as pd
import csv
import io
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response, StreamingResponse

from fastapi.middleware.cors import CORSMiddleware

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import json

from geolens import load_model, explain_cell, score_woe
from geolens import check_additivity, explain_tree_cell, load_tree_model, score_tree

LAT = (58.5, 60.6)
LON = (92.3, 95.0)
FEATURES = ["elevation", "magnetic", "gravity",
            "lithology_group", "dist_fault_km", "dist_contact_km"]

def _find_file(relative: str) -> Path:
    name = Path(relative)
    for base in Path(__file__).resolve().parents:
        candidate = base / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"File not found: {name} (searched upwards from {__file__})")


TABLE = _find_file("data/processed/features_table_geo.csv")
MODEL_PATH = _find_file("data/processed/woe_model.json")
MODEL = load_model(MODEL_PATH)


CELLS = []
with TABLE.open(newline="", encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        CELLS.append({
            "x": float(row["x"]), "y": float(row["y"]),
            "latitude": float(row["latitude"]), "longitude": float(row["longitude"]),
            "is_deposit": row["is_deposit"] == "1",
            "deposit_name": row["deposit_name"] or None,
            "fold_id": int(row["fold_id"]),
            "elevation": float(row["elevation"]),
            "magnetic": float(row["magnetic"]),
            "gravity": float(row["gravity"]),
            "lithology_group": row["lithology_group"] or None,
            "dist_fault_km": float(row["dist_fault_km"]),
            "dist_contact_km": float(row["dist_contact_km"]),
        })
DEPOSITS = [c for c in CELLS if c["is_deposit"]]
_DF = pd.DataFrame(CELLS)
_SCORES = score_woe(_DF, MODEL)
_SCORE_PCT = _SCORES.rank(pct=True)
_N_BINS = len(MODEL["elevation"]["edges"]) - 1

XGB_MODEL = None
XGB_META = {}
XGB_ERROR = None
try:
    _xgb_path = _find_file("data/processed/xgb_model.joblib")
    XGB_MODEL = load_tree_model(_xgb_path, FEATURES)
    check_additivity(XGB_MODEL, _DF[FEATURES]) 
    try:
        XGB_META = json.loads(_find_file("data/processed/xgb_model_meta.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        XGB_META = {}
except FileNotFoundError:
    XGB_ERROR = "нет файла data/processed/xgb_model.joblib (python backend/scripts/train_serving_xgb.py configs/serving_xgb.json)"
except Exception as error:  
    XGB_ERROR = f"{type(error).__name__}: {error}"

if XGB_MODEL is not None:
    _XGB_SCORES = score_tree(_DF[FEATURES], XGB_MODEL)
    _XGB_PCT = _XGB_SCORES.rank(pct=True)

_MODELS = {"woe": (_SCORES, _SCORE_PCT)}
if XGB_MODEL is not None:
    _MODELS["xgboost"] = (_XGB_SCORES, _XGB_PCT)
_LABELS = {"woe": "WoE", "xgboost": "XGBoost", "blend": "Совместная оценка"}

if XGB_MODEL is not None:
    _BLEND_RAW = (_SCORE_PCT + _XGB_PCT) / 2.0
    _MODELS["blend"] = (_BLEND_RAW, _BLEND_RAW.rank(pct=True))


def _pick(model: str):
    """Оценки выбранной модели или понятная ошибка."""
    if model not in _LABELS:
        raise HTTPException(400, f"Неизвестная модель «{model}». Доступны: woe, xgboost, blend.")
    if model not in _MODELS:
        raise HTTPException(503, f"Модель {model} недоступна: {XGB_ERROR}")
    return _MODELS[model]

def _build_scores_png(pct, label="WoE") -> bytes:
    xs = sorted({c["x"] for c in CELLS})
    ys = sorted({c["y"] for c in CELLS}, reverse=True)
    xi = {v: i for i, v in enumerate(xs)}
    yi = {v: i for i, v in enumerate(ys)}
    grid = np.full((len(ys), len(xs)), np.nan)
    for n, c in enumerate(CELLS):
        grid[yi[c["y"]], xi[c["x"]]] = float(pct.iloc[n])
    masked = np.ma.masked_invalid(grid)
    fig, ax = plt.subplots(figsize=(7, 10))
    img = ax.imshow(masked, cmap="viridis", vmin=0, vmax=1,
                    extent=(LON[0], LON[1], LAT[0], LAT[1]), aspect="auto")
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    ax.set_title(f"GeoLens {label} score percentile (35,694 cells)")
    fig.colorbar(img, ax=ax, label="score percentile")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()

def _build_scores_map_png(pct) -> bytes:
    """Голый растр без осей и подписей: пиксели ровно по границам площади (для оверлея на карте).
    Пустые позиции за границей площади прозрачные."""
    xs = sorted({c["x"] for c in CELLS})
    ys = sorted({c["y"] for c in CELLS}, reverse=True)
    xi = {v: i for i, v in enumerate(xs)}
    yi = {v: i for i, v in enumerate(ys)}
    grid = np.full((len(ys), len(xs)), np.nan)
    for n, c in enumerate(CELLS):
        grid[yi[c["y"]], xi[c["x"]]] = float(pct.iloc[n])
    buf = io.BytesIO()
    plt.imsave(buf, np.ma.masked_invalid(grid), cmap="viridis", vmin=0, vmax=1, format="png")
    return buf.getvalue()


_SCORES_PNG = _build_scores_png(_SCORE_PCT, "WoE")
_MAP_PNG_CACHE = {}
_PNG_CACHE = {"woe": _SCORES_PNG}


app = FastAPI(title="GeoLens API", version="0.4.0")
app.add_middleware(  
    CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET"], allow_headers=["*"])


@app.get("/api/health")
def health():
    return {"status": "ok", "table": TABLE.name,
            "cells": len(CELLS), "deposits": len(DEPOSITS), "features": FEATURES,
            "model": {"file": MODEL_PATH.name,
                      "features": list(MODEL.keys()),
                      "n_bins": _N_BINS},
            "models": {"woe": {"available": True},
                       "xgboost": {"available": XGB_MODEL is not None, "error": XGB_ERROR}}}


@app.get("/api/models")
def models():
    """Какие модели доступны и что о них известно (честная OOF-оценка, пояснения). Для переключателя в интерфейсе."""
    return [
        {"id": "woe", "label": "WoE", "available": True, "explanation": "вклады классов WoE (лог-шансы)",
         "score": "перцентиль суммы весов; не вероятность"},
        {"id": "xgboost", "label": "XGBoost", "available": XGB_MODEL is not None, "error": XGB_ERROR,
         "explanation": "TreeSHAP: вклад каждого признака в сырую оценку (лог-шансы)",
         "score": "перцентиль сырой оценки; не вероятность",
         "oof": XGB_META.get("oof"), "params": XGB_META.get("params"), "seed": XGB_META.get("seed"),
         "versions": XGB_META.get("versions"), "note": XGB_META.get("note")},
        {"id": "blend", "label": "Совместная оценка", "available": XGB_MODEL is not None, "error": XGB_ERROR,
         "explanation": "среднее положение участка в рейтингах WoE и XGBoost; причины показываются по каждому методу отдельно",
         "score": "перцентиль среднего перцентиля двух методов; не вероятность",
         "oof": (XGB_META.get("oof") or {}).get("blend")},
    ]


@app.get("/api/deposits")
def deposits():
    return [{"name": c["deposit_name"], "latitude": c["latitude"],
             "longitude": c["longitude"], "fold_id": c["fold_id"]} for c in DEPOSITS]


def _contribs(explanation, c):
    return [{"feature": str(r.feature), "value": c[str(r.feature)], "contribution": float(r.contribution)}
            for r in explanation.itertuples(index=False)]


@app.get("/api/cell")
def cell(latitude: float = Query(..., ge=-90, le=90),
         longitude: float = Query(..., ge=-180, le=180),
         model: str = Query("woe", description="woe | xgboost | blend")):
    """Nearest 1x1 km cell for a clicked point; 404 outside the area."""
    if not (LAT[0] <= latitude <= LAT[1] and LON[0] <= longitude <= LON[1]):
        raise HTTPException(404, "Нет данных: точка вне площади проекта "
                            "(58.5-60.6 с. ш., 92.3-95.0 в. д.)")
    idx = min(range(len(CELLS)),
              key=lambda i: (CELLS[i]["latitude"] - latitude) ** 2
                            + (CELLS[i]["longitude"] - longitude) ** 2)
    c = CELLS[idx]
    scores, pct = _pick(model)
    row = pd.Series({name: c[name] for name in FEATURES})
    components = None
    if model == "blend":
        woe_expl = explain_cell(row, MODEL)
        xgb_expl, xgb_base = explain_tree_cell(row, XGB_MODEL)
        woe_pct, xgb_pct = float(_SCORE_PCT.iloc[idx]), float(_XGB_PCT.iloc[idx])
        components = {
            "woe": {"score": woe_pct, "score_raw": float(woe_expl["contribution"].sum()), "base_value": 0.0,
                    "contributions": _contribs(woe_expl, c)},
            "xgboost": {"score": xgb_pct, "score_raw": float(_XGB_SCORES.iloc[idx]), "base_value": xgb_base,
                        "contributions": _contribs(xgb_expl, c)},
            "difference": abs(woe_pct - xgb_pct),
        }
        explanation, base_value, method = None, 0.0, "blend"
    elif model == "xgboost":
        explanation, base_value = explain_tree_cell(row, XGB_MODEL)
        method = "TreeSHAP"
    else:
        explanation, base_value = explain_cell(row, MODEL), 0.0
        method = "WoE"
    return {"model": model, "method": method, "base_value": base_value,
            "latitude": c["latitude"], "longitude": c["longitude"],
            "x": c["x"], "y": c["y"], "fold_id": c["fold_id"],
            "is_deposit": c["is_deposit"], "deposit_name": c["deposit_name"],
            "features": {name: c[name] for name in FEATURES},
            "score": float(pct.iloc[idx]),
            "score_raw": (float(scores.iloc[idx]) if model in ("xgboost", "blend")
                          else float(explanation["contribution"].sum())),
            "contributions": [] if explanation is None else _contribs(explanation, c),
            "components": components}

@app.get("/api/scores.png")
def scores_png(model: str = Query("woe", description="woe | xgboost | blend")):
    """Растр перцентилей оценки по площади (Р-5). WoE строится при старте, XGBoost при первом запросе."""
    _, pct = _pick(model)
    if model not in _PNG_CACHE:
        _PNG_CACHE[model] = _build_scores_png(pct, _LABELS[model])
    return Response(content=_PNG_CACHE[model], media_type="image/png")


@app.get("/api/scores-map.png")
def scores_map_png(model: str = Query("woe", description="woe | xgboost | blend")):
    """Голый растр перцентилей для оверлея на карте интерфейса (по выбранной модели)."""
    _, pct = _pick(model)
    if model not in _MAP_PNG_CACHE:
        _MAP_PNG_CACHE[model] = _build_scores_map_png(pct)
    return Response(content=_MAP_PNG_CACHE[model], media_type="image/png",
                    headers={"Cache-Control": "no-cache"})


@app.get("/api/scores.csv")
def scores_csv(model: str = Query("woe", description="woe | xgboost | blend")):
    """Все 35 694 ячейки с оценками, для ArcGIS (Р-5).

    Колонки: x, y, latitude, longitude, score, percentile.
    score — сырая оценка выбранной модели (сумма WoE, сумма деревьев XGBoost или среднее перцентилей двух методов; не вероятность);
    percentile — ранг этой суммы среди всех ячеек (0..1),
    то же значение, что /api/cell отдаёт как "score".
    """
    scores, pct = _pick(model)

    def rows():
        yield "x,y,latitude,longitude,score,percentile\n"
        for n, c in enumerate(CELLS):
            yield (f"{c['x']:.1f},{c['y']:.1f},{c['latitude']:.7f},"
                   f"{c['longitude']:.7f},{float(scores.iloc[n]):.6f},"
                   f"{float(pct.iloc[n]):.6f}\n")
    return StreamingResponse(rows(), media_type="text/csv",
                             headers={"Content-Disposition":
                                      'attachment; filename="scores.csv"'})


@app.get("/api/stats")
def stats():
    return {"cells": len(CELLS), "deposits": len(DEPOSITS),
            "area": {"lat_min": LAT[0], "lat_max": LAT[1],
                     "lon_min": LON[0], "lon_max": LON[1]},
            "features": FEATURES,
            "lithology_missing": sum(c["lithology_group"] is None for c in CELLS)}
