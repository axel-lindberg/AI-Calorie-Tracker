# Small in-process caches for external calls (USDA lookups and LLM answers).
#
# People log the same foods over and over ("2 eggs", "a coffee"), and with
# temperature 0 the LLM answers are repeatable, so caching cuts both latency
# and cost for repeats. Thread-safe, LRU-bounded, entries expire after a TTL.
# Exceptions are never cached, so a USDA/OpenAI outage isn't remembered.

import functools
import threading
import time
from collections import OrderedDict
from typing import Callable, Dict, List

_registry: List[Callable] = []


def ttl_cache(maxsize: int = 2048, ttl_seconds: float = 24 * 3600):
    def decorator(fn):
        entries: "OrderedDict[tuple, tuple]" = OrderedDict()
        lock = threading.Lock()
        stats = {"hits": 0, "misses": 0}

        @functools.wraps(fn)
        def wrapper(*args):
            now = time.monotonic()
            with lock:
                entry = entries.get(args)
                if entry is not None and entry[1] > now:
                    entries.move_to_end(args)
                    stats["hits"] += 1
                    return entry[0]

            value = fn(*args)

            with lock:
                stats["misses"] += 1
                entries[args] = (value, now + ttl_seconds)
                entries.move_to_end(args)
                while len(entries) > maxsize:
                    entries.popitem(last=False)
            return value

        def cache_clear():
            with lock:
                entries.clear()
                stats.update(hits=0, misses=0)

        def cache_set(args: tuple, value) -> None:
            # Store a value fetched some other way (e.g. a batch request).
            with lock:
                entries[args] = (value, time.monotonic() + ttl_seconds)
                entries.move_to_end(args)
                while len(entries) > maxsize:
                    entries.popitem(last=False)

        wrapper.cache_clear = cache_clear
        wrapper.cache_set = cache_set
        wrapper.cache_stats = lambda: dict(stats, size=len(entries))
        _registry.append(wrapper)
        return wrapper

    return decorator


def clear_all() -> None:
    for cached in _registry:
        cached.cache_clear()


def stats() -> Dict[str, dict]:
    return {f"{c.__module__}.{c.__qualname__}": c.cache_stats() for c in _registry}
