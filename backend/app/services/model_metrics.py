"""Per-process counters; JSON logs provide aggregation across restarts/workers."""

import json
import logging
import threading
import time

_lock = threading.Lock()
_values = {
    "requests": 0,
    "failures": 0,
    "latency_seconds_total": 0.0,
    "prompt_tokens_reported": 0,
    "completion_tokens_reported": 0,
    "requests_with_reported_usage": 0,
    "input_tokens_estimated": 0,
    "last_success_epoch": None,
}


def record(started, success, estimate, usage):
    elapsed = time.monotonic() - started
    clean = {
        k: v
        for k, v in usage.items()
        if k in ("prompt_tokens", "completion_tokens") and type(v) is int and v >= 0
    }
    with _lock:
        _values["requests"] += 1
        _values["failures"] += int(not success)
        _values["latency_seconds_total"] += elapsed
        _values["input_tokens_estimated"] += estimate
        if success:
            _values["last_success_epoch"] = time.time()
        if clean:
            _values["requests_with_reported_usage"] += 1
            for key, value in clean.items():
                _values[key + "_reported"] += value
    logging.getLogger("ofc.model").info(
        json.dumps(
            {
                "event": "model_request",
                "seconds": round(elapsed, 4),
                "success": success,
                "estimated_input_tokens": estimate,
                "reported_usage": clean or None,
            }
        )
    )


def snapshot():
    with _lock:
        return dict(_values)
