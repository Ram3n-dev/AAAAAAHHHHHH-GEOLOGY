"""
GeoLens backend (костыльный пока что)
"""

import pandas as pd
import csv
import io
from functools import lru_cache
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from fastapi import FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pyproj import Transformer

from fastapi.middleware.cors import CORSMiddleware

if __package__:
    from .reporting import report_router
else:
    from reporting import report_router

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import json

from geolens import load_model, explain_cell, score_woe
from geolens import check_additivity, explain_tree_cell, load_tree_model, score_tree
from geolens.validation import sha256_file
from geolens.woe import woe_contributions

LAT = (58.5, 60.6)
LON = (92.3, 95.0)
FEATURES = ["elevation", "magnetic", "gravity",
            "lithology_group", "dist_fault_km", "dist_contact_km"]
TERRITORY = "Енисейский кряж"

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
    XGB_MODEL = None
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
    ax.set_title(f"GeoLens {label} score percentile ({len(CELLS):,} cells)")
    fig.colorbar(img, ax=ax, label="score percentile")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()

# Географические границы совпадают с bounds ImageOverlay в существующем
# интерфейсе. Значения исходной сетки находятся в UTM 46N (EPSG:32646).
# Перед выдачей PNG каждый пиксель карты обратно проецируется в исходную
# сетку; используется nearest-neighbour, поэтому значения не интерполируются.

_MAP_WEST, _MAP_SOUTH, _MAP_EAST, _MAP_NORTH = 92.3, 58.5, 95.0, 60.6
_MAP_WIDTH, _MAP_HEIGHT = 1080, 840

_TO_UTM = Transformer.from_crs(
    "EPSG:4326",
    "EPSG:32646",
    always_xy=True
)

_XS = np.array(sorted({c["x"] for c in CELLS}), dtype=float)
_YS = np.array(sorted({c["y"] for c in CELLS}, reverse=True), dtype=float)

_X_INDEX = {v: i for i, v in enumerate(_XS)}
_Y_INDEX = {v: i for i, v in enumerate(_YS)}

_CELL_GRID = np.full(
    (len(_YS), len(_XS)),
    -1,
    dtype=np.int32
)

for _n, _c in enumerate(CELLS):
    _CELL_GRID[
        _Y_INDEX[_c["y"]],
        _X_INDEX[_c["x"]]
    ] = _n


def _georeferenced_indices():
    lon = _MAP_WEST + (
        np.arange(_MAP_WIDTH) + 0.5
    ) * ((_MAP_EAST - _MAP_WEST) / _MAP_WIDTH)

    lat = _MAP_NORTH - (
        np.arange(_MAP_HEIGHT) + 0.5
    ) * ((_MAP_NORTH - _MAP_SOUTH) / _MAP_HEIGHT)

    lon_grid, lat_grid = np.meshgrid(lon, lat)

    xx, yy = _TO_UTM.transform(lon_grid, lat_grid)

    col = np.rint(
        (xx - _XS[0]) / 1000.0
    ).astype(np.int32)

    row = np.rint(
        (_YS[0] - yy) / 1000.0
    ).astype(np.int32)

    inside = (
        (col >= 0) &
        (col < len(_XS)) &
        (row >= 0) &
        (row < len(_YS))
    )

    safe_col = np.clip(col, 0, len(_XS) - 1)
    safe_row = np.clip(row, 0, len(_YS) - 1)

    indices = _CELL_GRID[safe_row, safe_col]
    indices[~inside] = -1

    return indices


_GEO_INDEX = _georeferenced_indices()


def _build_georeferenced_png(values, categorical=False) -> bytes:
    """Создать PNG для Leaflet ImageOverlay в географической проекции EPSG:4326."""

    from PIL import Image

    values = np.asarray(values, dtype=float)

    flat = np.full(
        _GEO_INDEX.shape,
        np.nan,
        dtype=float
    )

    valid = _GEO_INDEX >= 0
    flat[valid] = values[_GEO_INDEX[valid]]

    if categorical:
        codes = np.unique(flat[np.isfinite(flat)])

        rgba = np.zeros((*flat.shape, 4), dtype=float)

        if len(codes):
            palette = plt.get_cmap(
                "tab20",
                max(1, len(codes))
            )

            colors = palette(np.arange(len(codes)))

            for i, code in enumerate(codes):
                rgba[flat == code] = colors[i]

    else:
        finite = np.isfinite(flat)

        if finite.any():
            low = float(np.nanmin(flat))
            high = float(np.nanmax(flat))

            normalized = np.zeros_like(flat)

            if high > low:
                normalized[finite] = (
                    flat[finite] - low
                ) / (high - low)

            rgba = plt.get_cmap("viridis")(normalized)

        else:
            rgba = plt.get_cmap("viridis")(
                np.zeros_like(flat)
            )

        rgba[..., 3] = finite.astype(float)

    rgba[~valid] = (0, 0, 0, 0)

    image = Image.fromarray(
        np.asarray(
            np.clip(rgba * 255, 0, 255),
            dtype=np.uint8
        ),
        "RGBA"
    )

    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)

    return buf.getvalue()


def _build_scores_map_png(pct) -> bytes:
    """Геопривязанный растр перцентилей для существующего ImageOverlay."""
    return _build_georeferenced_png(pct.to_numpy())

_SCORES_PNG = _build_scores_png(_SCORE_PCT, "WoE")
_MAP_PNG_CACHE = {}
_PNG_CACHE = {"woe": _SCORES_PNG}


app = FastAPI(title="GeoLens API", version="0.4.0")
app.add_middleware(  
    CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST", "PUT"], allow_headers=["*"])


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
    entries = [
        {"id": "woe", "label": "Weights of Evidence", "available": True, "explanation": "вклады классов WoE (лог-шансы)",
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
    return [{**entry, "analysis": entry["id"] in _ANALYSIS,
             "version": _MODEL_VERSIONS.get(entry["id"])} for entry in entries]



@app.get("/api/models/analytics")
def models_analytics():
    """Сводные данные страницы моделей из существующих моделей и сохранённых CV-артефактов."""
    stats_data = stats()
    model_items = models()

    def normalise_oof(results):
        result = {}
        for pct in (1,  5, 10):
            item = (results or {}).get(f"top_{pct}pct")
            if item is not None:
                result[f"top_{pct}"] = {
                    "found_expected": float(item.get("found_expected", 0)),
                    "found_min": int(item.get("found_min", 0)),
                    "found_max": int(item.get("found_max", 0)),
                    "random_expected": float(item.get("random_expected", 0)),
                    "n_deposits": int(item.get("n_deposits", stats_data["deposits"])),
                }
        return result

    oof = XGB_META.get("oof", {})
    xgb_metrics = normalise_oof(oof.get("results"))
    blend_metrics = normalise_oof((oof.get("blend") or {}).get("results"))

    woe_metrics = {}
    woe_cv = None
    try:
        woe_cv_path = _find_file("data/processed/woe_geological_baseline/spatial_cv_metrics.csv")
        woe_cv = pd.read_csv(woe_cv_path)
        if "n_bins" in woe_cv.columns:
            current_bins = len(MODEL["elevation"]["edges"]) - 1
            woe_cv = woe_cv[woe_cv["n_bins"] == current_bins]
        if not woe_cv.empty:
            summary = woe_cv.groupby("area_fraction", as_index=False).agg(
                found_expected=("found_expected", "sum"),
                found_min=("found_min", "sum"),
                found_max=("found_max", "sum"),
                n_deposits=("test_deposits", "sum"),
            )
            for row in summary.itertuples(index=False):
                pct = int(round(float(row.area_fraction) * 100))
                woe_metrics[f"top_{pct}"] = {
                    "found_expected": float(row.found_expected),
                    "found_min": int(row.found_min),
                    "found_max": int(row.found_max),
                    "random_expected": float(row.area_fraction * stats_data["deposits"]),
                    "n_deposits": int(row.n_deposits),
                }
    except (FileNotFoundError, KeyError, ValueError, pd.errors.ParserError):
        woe_metrics = {}

    importance = XGB_META.get("importance") or {}
    labels = {
        "lithology_group": "Литология", "elevation": "Высота",
        "gravity": "Гравитация", "magnetic": "Магнитное поле",
        "dist_contact_km": "Расстояние до контакта",
        "dist_fault_km": "Расстояние до разлома",
    }
    features = [
        {"id": key, "label": labels.get(key, key), "importance": float(value)}
        for key, value in sorted(importance.items(), key=lambda item: item[1], reverse=True)
    ]

    folds = 5
    if woe_cv is not None and "fold_id" in woe_cv.columns:
        folds = int(woe_cv["fold_id"].nunique())

    metrics = {"woe": woe_metrics, "xgboost": xgb_metrics, "blend": blend_metrics}
    baseline_source = xgb_metrics or blend_metrics or woe_metrics
    random_baseline = {
        key: (baseline_source.get(key) or {}).get("random_expected")
        for key in ("top_1", "top_5", "top_10")
    }

    return {
        "project": {
            "cells": stats_data["cells"], "deposits": stats_data["deposits"],
            "features_count": len(FEATURES), "features": FEATURES,
        },
        "models": [
            {"id": item["id"], "label": item["label"], "available": item["available"],
             "description": item.get("explanation"), "error": item.get("error")}
            for item in model_items
        ],
        "validation": {
            "folds": folds, "buffer_km": float(oof.get("buffer_km", 3.0)),
            "deposits": stats_data["deposits"], "metrics": metrics,
            "random_baseline": random_baseline,
        },
        "features": features,
        "xgboost": {
            "params": XGB_META.get("params", {}), "seed": XGB_META.get("seed"),
            "versions": XGB_META.get("versions", {}),
            "note": XGB_META.get("note"),
        },
        "woe": {
            "numeric_bins": len(MODEL["elevation"]["edges"]) - 1,
            "categorical_features": ["lithology_group"],
            "missing_lithology_is_category": True,
        },
    }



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

# Реальные тематические слои из features_table_geo.csv. Эти данные не являются
# сейсмикой: отдельного сейсмического набора в поставке проекта нет.
_LAYER_DEFINITIONS = {
    "elevation": {
        "label": "Высота",
        "unit": "м",
        "description": "Цифровая модель рельефа"
    },
    "magnetic": {
        "label": "Магнитное поле",
        "unit": "значение исходного набора",
        "description": "Магнитная характеристика ячеек"
    },
    "gravity": {
        "label": "Гравитационное поле",
        "unit": "значение исходного набора",
        "description": "Гравитационная характеристика ячеек"
    },
    "lithology": {
        "label": "Литология",
        "unit": None,
        "description": "Классы коренных пород и рыхлых отложений"
    },
    "dist_fault_km": {
        "label": "Расстояние до разломов",
        "unit": "км",
        "description": "Расстояние от ячейки до ближайшего разлома"
    },
    "dist_contact_km": {
        "label": "Расстояние до контактов",
        "unit": "км",
        "description": "Расстояние от ячейки до геологического контакта"
    },
}

_LAYER_PNG_CACHE = {}

_LITHOLOGY_VALUES = sorted({
    c["lithology_group"]
    for c in CELLS
    if c["lithology_group"] is not None
})

_LITHOLOGY_CODES = {
    value: float(index)
    for index, value in enumerate(_LITHOLOGY_VALUES)
}


@app.get("/api/layers")
def layers():
    """Каталог реально доступных тематических слоёв и их статус."""

    result = [{
        "id": "prospectivity",
        "label": "Карта перспективности",
        "available": True,
        "type": "continuous",
        "endpoint": "/api/scores-map.png",
        "description": "Перцентиль оценки выбранной модели; не вероятность."
    }]

    for layer_id, meta in _LAYER_DEFINITIONS.items():
        item = {
            "id": layer_id,
            **meta,
            "available": True,
            "type": "categorical" if layer_id == "lithology" else "continuous",
            "endpoint": f"/api/layers/{layer_id}.png",
        }

        if layer_id == "lithology":
            item["categories"] = _LITHOLOGY_VALUES

        result.append(item)

    result.append({
        "id": "seismic",
        "label": "Сейсмические данные",
        "available": False,
        "type": "unavailable",
        "description": "Сейсмические исходные данные отсутствуют."
    })

    return result


@app.get("/api/layers/{layer_id}.png")
def layer_png(layer_id: str):
    """Геопривязанный тематический растр из фактических признаков сетки."""

    if layer_id not in _LAYER_DEFINITIONS:
        raise HTTPException(404, f"Неизвестный слой: {layer_id}")

    if layer_id not in _LAYER_PNG_CACHE:
        values = []

        for cell_data in CELLS:
            value = (
                cell_data.get("lithology_group")
                if layer_id == "lithology"
                else cell_data[layer_id]
            )

            if layer_id == "lithology":
                value = _LITHOLOGY_CODES.get(value, np.nan)

            values.append(
                np.nan if value is None else float(value)
            )

        _LAYER_PNG_CACHE[layer_id] = _build_georeferenced_png(
            np.asarray(values),
            categorical=(layer_id == "lithology")
        )

    return Response(
        content=_LAYER_PNG_CACHE[layer_id],
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"}
    )


@app.get("/api/stats")
def stats():
    return {"territory": TERRITORY, "cells": len(CELLS), "deposits": len(DEPOSITS),
            "model_count": sum(entry["available"] and entry["analysis"] for entry in models()),
            "histogram": _score_histogram(),
            "area": {"lat_min": LAT[0], "lat_max": LAT[1],
                     "lon_min": LON[0], "lon_max": LON[1]},
            "features": FEATURES,
            "lithology_missing": sum(c["lithology_group"] is None for c in CELLS)}


@lru_cache
def _score_histogram():
    counts, edges = np.histogram(_SCORES.to_numpy(), bins="sturges")
    return {
        "model": "Weights of Evidence",
        "ticks": [0, int(counts.max())],
        "bins": [
            {"lower": float(lower), "upper": float(upper), "count": int(count)}
            for lower, upper, count in zip(edges, edges[1:], counts)
        ],
    }


_MODEL_VERSIONS = {"woe": sha256_file(MODEL_PATH)[:12]}
if XGB_MODEL is not None:
    _MODEL_VERSIONS["xgboost"] = sha256_file(_xgb_path)[:12]


def _woe_analysis():
    # Serving weights and alpha are documented in decisions Р-019 and Р-022.
    return (
        list(MODEL),
        {"Бинов": _N_BINS, "Сглаживание α": 0.5,
         "Проверка качества": "OOF"},
        woe_contributions(_DF, MODEL).mean(),
        "Средний вклад по всем ячейкам (лог-шансы)",
        None,
    )


def _xgb_analysis():
    params = XGB_META.get("params") or getattr(XGB_MODEL, "params", {})
    importance = XGB_MODEL.feature_importance().set_index("feature")["importance"]
    training = dict(params)
    if XGB_META.get("seed") is not None:
        training["Seed"] = XGB_META["seed"]
    if XGB_META.get("oof"):
        training["Проверка качества"] = "OOF"
    return (
        XGB_MODEL.features, training, importance, "Важность признака (нормированный gain)",
        None if params and XGB_META.get("oof") and all(
            name in XGB_META for name in ("n_cells", "n_deposits")
        )
        else "TODO: добавить недостающие метаданные обучения и пространственной проверки XGBoost.",
    )


_ANALYSIS = {"woe": _woe_analysis, "xgboost": _xgb_analysis}


@app.get("/api/models/{model}/analysis")
@lru_cache
def model_analysis(model: str):
    if model not in _ANALYSIS:
        raise HTTPException(404, "Для этой модели нет сводного анализа.")
    _pick(model)
    features, params, values, axis, note = _ANALYSIS[model]()
    entry = next(item for item in models() if item["id"] == model)
    meta = XGB_META if model == "xgboost" else {"n_deposits": len(DEPOSITS), "n_cells": len(CELLS)}
    training = {"Месторождений": meta.get("n_deposits"), "Ячеек": meta.get("n_cells"),
                "Признаков": len(features), **params}
    contributions = []
    for feature in features:
        key = "lithology" if feature == "lithology_group" else feature
        contributions.append({
            "id": feature,
            "label": _LAYER_DEFINITIONS.get(key, {}).get("label", feature),
            "value": round(float(values.get(feature, 0.0)), 6),
        })
    low = min(0, *(item["value"] for item in contributions))
    high = max(0, *(item["value"] for item in contributions))
    segments = [(start, stop) for start, stop in ((low, 0), (0, high)) if start != stop]
    ticks = sorted({0, *(round(float(tick), 6) for start, stop in segments
                         for tick in np.linspace(start, stop, 4))})
    return {
        "model": entry,
        "training": [{"label": label, "value": value} for label, value in training.items() if value is not None],
        "contributions": contributions,
        "ticks": ticks,
        "axis": axis,
        "note": note,
    }


def _report_validation(model, cutoff):
    share = 1 - cutoff
    percent = round(share * 100)
    if model == "woe":
        metrics = pd.read_csv(_find_file("data/processed/woe_geological_baseline/spatial_cv_metrics.csv"))
        folds = metrics[(metrics["n_bins"] == _N_BINS) & np.isclose(metrics["area_fraction"], share)]
        if folds.empty:
            return None
        return {"top_percent": percent, "found_expected": float(folds["found_expected"].sum()),
                "deposits": int(folds["test_deposits"].sum())}
    if model == "xgboost":
        oof = XGB_META.get("oof") or {}
        result = oof.get("results", {}).get(f"top_{percent}pct")
        if not result:
            return None
        validation = {"top_percent": percent, "found_expected": result["found_expected"],
                      "deposits": result["n_deposits"]}
        criterion = oof.get("criterion") or {}
        if np.isclose(criterion.get("fraction", -1), share):
            validation["threshold"] = criterion["min_found"]
            validation["passed"] = oof["criterion_passed"]
        return validation
    return None


def report_facts(model: str):
    from scipy.ndimage import label, find_objects

    analysis = model_analysis(model)
    scores, percentiles = _pick(model)
    # Смежные по стороне ячейки из верхнего дециля образуют зоны.
    cutoff = 0.9
    valid = _CELL_GRID >= 0
    selected = valid.copy()
    selected[valid] = percentiles.to_numpy()[_CELL_GRID[valid]] >= cutoff
    labels, zone_count = label(selected)
    counts = np.bincount(labels[selected], minlength=zone_count + 1)
    slices = find_objects(labels)
    zones = []
    for zone in sorted(range(1, zone_count + 1), key=lambda i: -counts[i])[:10]:
        bounds = slices[zone - 1]
        indices = _CELL_GRID[bounds][labels[bounds] == zone]
        peak = int(indices[np.argmax(scores.to_numpy()[indices])])
        zones.append({
            "cells": len(indices), "latitude": CELLS[peak]["latitude"],
            "longitude": CELLS[peak]["longitude"], "score": float(scores.iloc[peak]),
        })
    return {
        "territory": TERRITORY, "model": analysis["model"]["label"],
        "version": analysis["model"]["version"], "training": analysis["training"],
        "contributions": analysis["contributions"], "axis": analysis["axis"],
        "deposits": deposits(), "zones": zones,
        "zone_count": zone_count, "zone_cells": int(selected.sum()), "cutoff_percent": int(cutoff * 100),
        "validation": _report_validation(model, cutoff),
        "limitations": [
            "Рейтинг ячеек предназначен для отбора участков для дальнейшей геологической проверки.",
            "Наличие месторождений в наборе итогового обучения может завышать их оценку.",
            "Качество ранжирования оценивается на отложенных пространственных блоках.",
            "В таблице отсутствуют даты открытия месторождений.",
            *([analysis["note"]] if analysis["note"] else []),
        ],
        "sources": [
            "Таблица признаков и известных месторождений: data/processed/features_table_geo.csv",
            ("Протокол XGBoost: configs/serving_xgb.json" if model == "xgboost"
             else "Пространственная проверка WoE: data/processed/woe_geological_baseline/spatial_cv_metrics.csv"),
        ],
    }


app.include_router(report_router(report_facts))


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    if request.url.path.startswith("/api/reports/settings"):
        messages = {
            "base_url": "Укажите корректный базовый URL HTTP(S) без логина, пароля и параметров.",
            "model": "Укажите имя модели провайдера.",
            "api_key": "Проверьте формат API-ключа.",
        }
        field = error.errors()[0]["loc"][-1]
        return JSONResponse(status_code=422, content={"detail": messages.get(field, "Проверьте поля провайдера.")})
    return await request_validation_exception_handler(request, error)
