# Shared OpenAI client and a single helper for structured-output calls, so
# every service uses the same model, timeouts, retries and sampling settings.

from typing import Optional, Type, TypeVar

from openai import OpenAI
from pydantic import BaseModel

from config import OPENAI_API_KEY, OPENAI_MODEL, OPENAI_REASONING_EFFORT
from services.cache import ttl_cache

# Retries cover transient 429/5xx/connection errors; the timeout stops one
# slow call from hanging a request indefinitely.
client = OpenAI(api_key=OPENAI_API_KEY, timeout=30.0, max_retries=2)

T = TypeVar("T", bound=BaseModel)


def _is_reasoning_model(model: str) -> bool:
    return model.startswith(("gpt-5", "o1", "o3", "o4"))


def parse_structured(system: str, user: str, schema: Type[T]) -> Optional[T]:
    """Run one chat completion constrained to ``schema``; None if unparseable.

    Answers are cached by (prompt, schema): with temperature 0 the same
    question gets the same answer, so repeats cost nothing.
    """
    return _parse_cached(system, user, schema)


@ttl_cache(maxsize=4096)
def _parse_cached(system: str, user: str, schema: Type[T]) -> Optional[T]:
    kwargs = dict(
        model=OPENAI_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        response_format=schema,
    )
    if _is_reasoning_model(OPENAI_MODEL):
        # Reasoning models reject temperature; keep their thinking short.
        if OPENAI_REASONING_EFFORT:
            kwargs["reasoning_effort"] = OPENAI_REASONING_EFFORT
    else:
        # Deterministic-as-possible output: the same meal should give the
        # same numbers each time it is logged.
        kwargs["temperature"] = 0

    completion = client.chat.completions.parse(**kwargs)
    return completion.choices[0].message.parsed
