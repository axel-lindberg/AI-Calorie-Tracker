"""Count LLM calls/tokens and USDA HTTP requests made while a block runs.

Patches the OpenAI ``Completions.create/parse`` methods and
``requests.Session.request`` at class level, so it sees every call however
the pipeline makes it (module-level client, threads, sessions).
"""

import threading
from contextlib import contextmanager
from dataclasses import dataclass, field

import requests
from openai.resources.chat.completions.completions import Completions

# USD per 1M tokens (input, output), list prices as of Dec 2026. Used only
# for cost reporting.
PRICES = {
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o": (2.50, 10.00),
}


@dataclass(eq=False)
class Counters:
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    usda_requests: int = 0
    cost_usd: float = 0.0
    by_model: dict = field(default_factory=dict)


_lock = threading.Lock()
_active: list = []  # stack of Counters currently recording
_in_llm = threading.local()


def _record_llm(model, usage):
    prompt = getattr(usage, "prompt_tokens", 0) or 0
    completion = getattr(usage, "completion_tokens", 0) or 0
    price_in, price_out = PRICES.get(model, (0.0, 0.0))
    cost = (prompt * price_in + completion * price_out) / 1_000_000
    with _lock:
        for c in _active:
            c.llm_calls += 1
            c.prompt_tokens += prompt
            c.completion_tokens += completion
            c.cost_usd += cost
            c.by_model[model] = c.by_model.get(model, 0) + 1


def _wrap_llm(original):
    def wrapper(self, *args, **kwargs):
        # parse() may delegate to create(); count only the outermost call.
        if getattr(_in_llm, "depth", 0):
            return original(self, *args, **kwargs)
        _in_llm.depth = 1
        try:
            result = original(self, *args, **kwargs)
        finally:
            _in_llm.depth = 0
        _record_llm(kwargs.get("model", "?"), getattr(result, "usage", None))
        return result
    return wrapper


def _wrap_request(original):
    def wrapper(self, method, url, *args, **kwargs):
        if "api.nal.usda.gov" in str(url):
            with _lock:
                for c in _active:
                    c.usda_requests += 1
        return original(self, method, url, *args, **kwargs)
    return wrapper


_installed = False


def install():
    global _installed
    if _installed:
        return
    Completions.create = _wrap_llm(Completions.create)
    Completions.parse = _wrap_llm(Completions.parse)
    requests.Session.request = _wrap_request(requests.Session.request)
    _installed = True


@contextmanager
def counting():
    install()
    counters = Counters()
    with _lock:
        _active.append(counters)
    try:
        yield counters
    finally:
        with _lock:
            _active.remove(counters)
