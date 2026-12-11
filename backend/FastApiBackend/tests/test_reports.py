import io
import json
import sys
from pathlib import Path

import httpx
import pytest
from docx import Document
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
import reporting

client = TestClient(main.app)


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DATABASE", tmp_path / "test.sqlite3")
    key = "test-provider-key"

    def handle(request):
        body = json.loads(request.content)
        if body["model"] == "timeout":
            raise httpx.ReadTimeout("test timeout")
        if body["model"] == "offline":
            raise httpx.ConnectError("test offline")
        if request.headers.get("Authorization") != f"Bearer {key}":
            return httpx.Response(401)
        if len(body["messages"]) == 1:
            response = "OK"
        else:
            facts = json.loads(body["messages"][-1]["content"])
            assert facts["deposits"] == main.deposits()
            assert facts["contributions"] == main.model_analysis("woe")["contributions"]
            prose = "Оценки помогают выбрать ячейки для геологической проверки."
            if body["model"] == "invented-numbers":
                prose += " Обнаружено 99 объектов."
            response = json.dumps(dict.fromkeys(reporting.NARRATIVE, prose), ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": response}}]})

    real_client = httpx.Client
    monkeypatch.setattr(reporting.httpx, "Client", lambda **options: real_client(
        transport=httpx.MockTransport(handle), **options
    ))
    return {"provider": "custom", "base_url": "https://provider.test/v1",
            "model": "test-model", "api_key": key}


def test_stats_and_analysis_use_served_data():
    stats = client.get("/api/stats").json()
    assert sum(item["count"] for item in stats["histogram"]["bins"]) == stats["cells"]
    assert stats["cells"] == len(main.CELLS)
    assert stats["deposits"] == len(main.DEPOSITS)
    catalog = client.get("/api/models").json()
    assert stats["model_count"] == sum(item["available"] and item["analysis"] for item in catalog)
    analysis = client.get("/api/models/woe/analysis").json()
    assert {item["id"] for item in analysis["contributions"]} == set(main.MODEL)
    assert {item["label"]: item["value"] for item in analysis["training"]} == {
        "Месторождений": 11, "Ячеек": 35694, "Признаков": 6,
        "Бинов": 5, "Сглаживание α": 0.5, "Проверка качества": "OOF",
    }


def test_check_generate_and_download_immutable_reports(provider):
    assert client.post("/api/reports", json={"model": "woe"}).status_code == 409
    assert client.post("/api/reports/settings/check", json=provider).status_code == 200
    saved = client.put("/api/reports/settings", json=provider)
    assert saved.status_code == 200
    assert saved.json()["has_key"]
    assert provider["api_key"] not in saved.text
    assert provider["api_key"] not in client.get("/api/reports/settings").text

    first = client.post("/api/reports", json={"model": "woe"})
    assert first.status_code == 201
    data = first.json()
    url = f'/api/reports/{data["id"]}/docx'
    original = client.get(url).content
    doc = Document(io.BytesIO(original))
    assert [paragraph.text for paragraph in doc.paragraphs if paragraph.style.name == "Heading 1"] == [
        "Реферат", "Содержание", "Введение", "Основная часть", "Заключение", "Список источников", "Приложения",
    ]
    assert any("35 694" in cell.text for row in doc.tables[0].rows for cell in row.cells)
    second = client.post("/api/reports", json={"model": "woe"}).json()
    assert second["id"] != data["id"]
    assert client.get(url).content == original
    assert [row["id"] for row in client.get("/api/reports").json()] == [second["id"], data["id"]]


@pytest.mark.parametrize(("model", "key", "status", "reason"), [
    ("test-model", "bad-key", 502, "API-ключ"),
    ("timeout", "test-provider-key", 504, "вовремя"),
    ("offline", "test-provider-key", 502, "подключиться"),
    ("invented-numbers", "test-provider-key", 502, "числовые данные"),
])
def test_generation_errors_leave_history_empty(provider, model, key, status, reason):
    client.put("/api/reports/settings", json={**provider, "model": model, "api_key": key})
    result = client.post("/api/reports", json={"model": "woe"})
    assert result.status_code == status
    assert reason in result.json()["detail"]
    assert client.get("/api/reports").json() == []
