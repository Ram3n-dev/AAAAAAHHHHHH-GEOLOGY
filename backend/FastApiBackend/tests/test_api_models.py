"""API: выбор модели woe / xgboost. Пропускается без fastapi/httpx """

import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main  # noqa: E402

client = TestClient(main.app)
POINT = {"latitude": 59.6, "longitude": 93.9}


def test_default_model_is_woe_and_response_keeps_old_fields():
    r = client.get("/api/cell", params=POINT).json()
    assert r["model"] == "woe"
    for key in ("score", "score_raw", "contributions", "features", "is_deposit"):
        assert key in r


def test_unknown_model_is_400():
    assert client.get("/api/cell", params={**POINT, "model": "abc"}).status_code == 400


def test_models_listing_always_has_woe():
    ids = {m["id"]: m for m in client.get("/api/models").json()}
    assert ids["woe"]["available"] is True and "xgboost" in ids


def test_xgboost_cell_has_shap_that_sums_to_score():
    if main.XGB_MODEL is None:
        assert client.get("/api/cell", params={**POINT, "model": "xgboost"}).status_code == 503
        pytest.skip(f"XGBoost недоступен: {main.XGB_ERROR}")
    r = client.get("/api/cell", params={**POINT, "model": "xgboost"}).json()
    assert r["method"] == "TreeSHAP"
    assert sum(c["contribution"] for c in r["contributions"]) + r["base_value"] == pytest.approx(r["score_raw"], abs=1e-3)
    assert client.get("/api/scores.png", params={"model": "xgboost"}).headers["content-type"] == "image/png"
