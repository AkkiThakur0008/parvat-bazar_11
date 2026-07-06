"""
events.py — minimal in-process pub/sub for Server-Sent Events.

This is intentionally simple (a list of per-client queues protected by a lock)
rather than a message broker like Redis, because the brief needs the app to run
with nothing but Python + SQLite. In a multi-process production deployment
you'd back this with Redis pub/sub instead — the publish()/subscribe() shape
below would stay the same.
"""
import json
import queue
import threading
import time

_lock = threading.Lock()
_subscribers = []


def subscribe():
    q = queue.Queue(maxsize=100)
    with _lock:
        _subscribers.append(q)
    return q


def unsubscribe(q):
    with _lock:
        if q in _subscribers:
            _subscribers.remove(q)


def publish(event_type: str, payload: dict):
    """Push an event to every currently-connected SSE client."""
    message = json.dumps({"type": event_type, "payload": payload, "ts": time.time()})
    with _lock:
        dead = []
        for q in _subscribers:
            try:
                q.put_nowait(message)
            except queue.Full:
                dead.append(q)
        for q in dead:
            _subscribers.remove(q)


def sse_stream(q):
    """Generator that yields SSE-formatted messages; also sends a keep-alive ping."""
    try:
        while True:
            try:
                msg = q.get(timeout=15)
                yield f"data: {msg}\n\n"
            except queue.Empty:
                yield ": keep-alive\n\n"
    finally:
        unsubscribe(q)
