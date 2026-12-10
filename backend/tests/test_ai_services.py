# Parser and matcher logic around the LLM call (the LLM itself is stubbed).

from models.schemas import FoodItem, FoodMatchSelection, ParsedMeal
from services import ai_matcher, ai_parser


def test_parser_returns_items(monkeypatch):
    meal = ParsedMeal(items=[FoodItem(raw_name="eggs", canonical_name="egg", quantity=2, unit="large")])
    monkeypatch.setattr(ai_parser, "parse_structured", lambda system, user, schema: meal)
    assert ai_parser.parse_meal_text("2 eggs").items[0].quantity == 2


def test_parser_refusal_means_no_items(monkeypatch):
    monkeypatch.setattr(ai_parser, "parse_structured", lambda system, user, schema: None)
    assert ai_parser.parse_meal_text("hello").items == []


CANDIDATES = [(90.0, {"fdcId": 1, "description": "Egg, whole, raw"}),
              (70.0, {"fdcId": 2, "description": "Egg, duck, raw"})]


def _stub_selection(monkeypatch, fdc_id):
    prompts = []

    def fake(system, user, schema):
        prompts.append(user)
        return FoodMatchSelection(selected_fdc_id=fdc_id, reasoning="stub")

    monkeypatch.setattr(ai_matcher, "parse_structured", fake)
    return prompts


def test_matcher_returns_selected_candidate(monkeypatch):
    prompts = _stub_selection(monkeypatch, 1)
    assert ai_matcher.select_best_match("egg", CANDIDATES) == CANDIDATES[0]
    assert "2: Egg, duck, raw" in prompts[0]


def test_matcher_rejects_all(monkeypatch):
    _stub_selection(monkeypatch, None)
    assert ai_matcher.select_best_match("egg", CANDIDATES) is None


def test_matcher_ignores_hallucinated_id(monkeypatch):
    _stub_selection(monkeypatch, 999)
    assert ai_matcher.select_best_match("egg", CANDIDATES) is None


def test_matcher_skips_llm_without_candidates(monkeypatch):
    prompts = _stub_selection(monkeypatch, 1)
    assert ai_matcher.select_best_match("egg", []) is None
    assert prompts == []
