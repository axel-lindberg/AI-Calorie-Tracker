import openai
import pytest
from fastapi.testclient import TestClient

import main
from models.schemas import CalculatedItem


@pytest.fixture
def client(monkeypatch):
    saved = []
    monkeypatch.setattr(main, "save_meal", lambda text, items: saved.append((text, items)) or 42)
    test_client = TestClient(main.app)
    test_client.saved = saved
    return test_client


def _item(**kw):
    return CalculatedItem(raw_name="egg", canonical_name="egg, whole", quantity=2, unit="large",
                          grams=100, calories=143, protein_g=12.6, carbs_g=0.7, fat_g=9.5, **kw)


def test_log_meal_saves_and_returns_items(client, monkeypatch):
    monkeypatch.setattr(main, "analyze_meal", lambda text: [_item()])

    response = client.post("/meals", json={"text": "  2 large eggs  "})

    assert response.status_code == 200
    body = response.json()
    assert body["meal_id"] == 42
    assert body["items"][0]["calories"] == 143
    assert client.saved[0][0] == "2 large eggs"  # whitespace stripped


def test_log_meal_without_food_is_422_and_not_saved(client, monkeypatch):
    monkeypatch.setattr(main, "analyze_meal", lambda text: [])

    response = client.post("/meals", json={"text": "went for a run"})

    assert response.status_code == 422
    assert "No food" in response.json()["detail"]
    assert client.saved == []


def test_log_meal_llm_outage_is_503_and_not_saved(client, monkeypatch):
    def outage(text):
        raise openai.OpenAIError("connection failed after retries")

    monkeypatch.setattr(main, "analyze_meal", outage)

    response = client.post("/meals", json={"text": "an apple"})

    assert response.status_code == 503
    assert "try again" in response.json()["detail"]
    assert client.saved == []


@pytest.mark.parametrize("text", ["", "   ", "x" * 1001])
def test_log_meal_rejects_invalid_text(client, text):
    assert client.post("/meals", json={"text": text}).status_code == 422


def test_delete_meal(client, monkeypatch):
    monkeypatch.setattr(main, "delete_meal", lambda meal_id: meal_id == 1)
    assert client.delete("/meals/1").json() == {"deleted": True, "meal_id": 1}
    assert client.delete("/meals/2").status_code == 404


def test_today_endpoints(client, monkeypatch):
    totals = {"calories": 500, "protein_g": 30, "carbs_g": 50, "fat_g": 20, "unmatched_items": 0}
    monkeypatch.setattr(main, "get_todays_totals", lambda: totals)
    monkeypatch.setattr(main, "get_todays_log", lambda: [])
    assert client.get("/today/totals").json() == totals
    assert client.get("/today/log").json() == []
