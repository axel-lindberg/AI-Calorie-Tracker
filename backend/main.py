import logging

import openai
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from config import CORS_ORIGINS
from pipeline import analyze_meal
from models.schemas import LogMealRequest, LogMealResponse
from db.meals import save_meal, delete_meal, get_todays_totals, get_todays_log

logger = logging.getLogger(__name__)

app = FastAPI(title="AI Calorie Tracker")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.post("/meals", response_model=LogMealResponse)
def log_meal(request: LogMealRequest):
    try:
        calculated_items = analyze_meal(request.text)
    except openai.OpenAIError:
        # Retries already happened inside the client; nothing has been saved.
        logger.exception("LLM call failed while analysing a meal")
        raise HTTPException(
            status_code=503,
            detail="The AI service is unavailable right now. Please try again.",
        )

    if not calculated_items:
        raise HTTPException(
            status_code=422,
            detail="No food or drink items found in that description.",
        )

    meal_id = save_meal(request.text, calculated_items)

    return LogMealResponse(meal_id=meal_id, items=calculated_items)


@app.delete("/meals/{meal_id}")
def delete_meal_endpoint(meal_id: int):
    deleted = delete_meal(meal_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Meal not found")
    return {"deleted": True, "meal_id": meal_id}


@app.get("/today/totals")
def today_totals():
    return get_todays_totals()


@app.get("/today/log")
def today_log():
    return get_todays_log()
