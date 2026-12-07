"""
Events: a way for one module to react to another without importing it.

A module announces that something happened with ``emit(name, payload)``. Any
other module can react to it with ``@on_event(name)``. The two never import
each other. They share only the event name and the shape of the payload, the
way two services share a web API.

This module knows nothing about any app and defines no events. The module that
sends an event owns its name and describes its payload in its own code.

Rules
-----
* Names look like ``area.what_happened``, for example ``example.happened``.
* A payload is a dict of plain values (text, numbers, dates, ids, lists and
  dicts of those). Model objects are refused: send ids instead.
* A listener receives its own copy of the payload and may return a dict. The
  dicts of all listeners are handed back by ``emit`` so the sender can use
  them, for example to store the ids of records a listener created.
* A listener that fails is logged and skipped. It never stops the sender.
* Nothing listening is fine: ``emit`` just returns an empty list.

Running a listener
------------------
``@on_event(name)`` runs the listener at once, inside ``emit``, and its reply
is returned.

``@on_event(name, after_commit=True)`` waits until the surrounding database
transaction commits, so the listener never sees data that is rolled back. It
cannot reply.

``@on_event(name, background=True)`` runs the listener in a Celery task. The
payload then travels as JSON, so dates arrive as ISO text. The listener must be
a plain function at module level, and it cannot reply.

Example
-------
In the module that listens::

    from horilla.contrib.core.events import on_event

    @on_event("example.happened")
    def note_it(payload):
        ...
        return {"note_id": 12}

In the module that sends::

    from horilla.contrib.core.events import emit

    replies = emit("example.happened", {"item_id": 7, "when": timezone.now()})
"""

# Standard library imports
import copy
import datetime
import decimal
import logging
import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial

# Third-party imports (Django)
from django.db import transaction

logger = logging.getLogger(__name__)

EVENT_NAME = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")

_PLAIN_TYPES = (
    str,
    int,
    float,
    bool,
    type(None),
    decimal.Decimal,
    datetime.datetime,
    datetime.date,
    datetime.time,
    uuid.UUID,
)


@dataclass(frozen=True)
class Listener:
    """One function registered for an event."""

    func: object
    after_commit: bool = False
    background: bool = False

    @property
    def path(self) -> str:
        """Dotted path of the function, which also names it for Celery."""
        return f"{self.func.__module__}.{self.func.__qualname__}"


_listeners: dict = {}
_captures: list = []


def _check_name(name):
    if not isinstance(name, str) or not EVENT_NAME.match(name):
        raise ValueError(
            f"Event name {name!r} must look like 'area.what_happened' "
            "(lowercase words joined by dots)."
        )


def _check_plain(value, where="payload"):
    """Raise TypeError unless `value` is made of plain data only."""
    if isinstance(value, _PLAIN_TYPES):
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{where} has a key that is not text: {key!r}")
            _check_plain(item, f"{where}[{key!r}]")
        return
    if isinstance(value, (list, tuple, set, frozenset)):
        for index, item in enumerate(value):
            _check_plain(item, f"{where}[{index}]")
        return
    raise TypeError(
        f"{where} holds a {type(value).__name__}, which is not plain data. "
        "Send ids and simple values, not objects."
    )


def on_event(name, *, after_commit=False, background=False):
    """
    Register the decorated function to react to the event `name`.

    See the module notes for what ``after_commit`` and ``background`` mean.
    """
    _check_name(name)
    if after_commit and background:
        raise ValueError("A listener cannot be both after_commit and background.")

    def decorator(func):
        if background and "<locals>" in func.__qualname__:
            raise ValueError(
                "A background listener must be a function defined at module level."
            )
        listener = Listener(func, after_commit=after_commit, background=background)
        registered = _listeners.setdefault(name, [])
        # Registering the same function again (a module loaded twice) replaces
        # it. Lambdas and functions defined inside others share one path, so
        # those are only replaced when they are the very same object.
        by_path = not (
            "<locals>" in func.__qualname__ or "<lambda>" in func.__qualname__
        )
        registered[:] = [
            item
            for item in registered
            if item.func is not func and not (by_path and item.path == listener.path)
        ]
        registered.append(listener)
        return func

    return decorator


def _call(listener, name, payload):
    """Run one listener; log a failure and return its reply (a dict) or None."""
    try:
        reply = listener.func(payload)
    except Exception:
        logger.exception("Listener %s failed for event %s", listener.path, name)
        return None
    if reply is None:
        return None
    if not isinstance(reply, dict):
        logger.warning(
            "Listener %s replied with %s for event %s; a reply must be a dict.",
            listener.path,
            type(reply).__name__,
            name,
        )
        return None
    return reply


def _run_in_background(listener, name, payload):
    """Hand one listener to a Celery task, with the payload as JSON."""
    import json

    from django.core.serializers.json import DjangoJSONEncoder

    from .tasks import run_event_listener

    try:
        run_event_listener.delay(
            listener.path, name, json.dumps(payload, cls=DjangoJSONEncoder)
        )
    except Exception:
        logger.exception(
            "Could not queue listener %s for event %s", listener.path, name
        )


def emit(name, payload=None) -> list:
    """
    Announce the event `name` with `payload` (a dict of plain values).

    Returns the replies of the listeners that ran at once, in the order they
    were registered. A listener that fails, or replies with anything other than
    a dict, adds nothing.
    """
    _check_name(name)
    payload = {} if payload is None else payload
    if not isinstance(payload, dict):
        raise TypeError("An event payload must be a dict.")
    _check_plain(payload)

    if _captures:
        capture = _captures[-1]
        capture.records.append((name, copy.deepcopy(payload)))
        if not capture.dispatch:
            return []

    replies = []
    for listener in list(_listeners.get(name, [])):
        data = copy.deepcopy(payload)
        if listener.background:
            _run_in_background(listener, name, data)
        elif listener.after_commit:
            transaction.on_commit(partial(_call, listener, name, data))
        else:
            reply = _call(listener, name, data)
            if reply is not None:
                replies.append(reply)
    return replies


def registered_events() -> dict:
    """
    The events that have listeners right now, as ``{name: [listener paths]}``.

    Built from what is registered at run time, so it only shows events that
    something is actually listening to.
    """
    return {
        name: sorted(listener.path for listener in listeners)
        for name, listeners in sorted(_listeners.items())
        if listeners
    }


class _Capture:
    """What `capture_events` hands back: the events emitted inside it."""

    def __init__(self, dispatch):
        self.dispatch = dispatch
        self.records = []

    @property
    def names(self):
        """The names of the events emitted, in order."""
        return [name for name, _ in self.records]

    def payloads(self, name):
        """The payloads emitted for one event name, in order."""
        return [payload for item, payload in self.records if item == name]


@contextmanager
def capture_events(dispatch=False):
    """
    For tests: record every event emitted inside the block.

    By default the listeners do not run, so a test can check what a module
    sends without involving whoever listens. Pass ``dispatch=True`` to record
    and still run the listeners.
    """
    capture = _Capture(dispatch)
    _captures.append(capture)
    try:
        yield capture
    finally:
        _captures.remove(capture)


def clear_listeners(name):
    """For tests: forget every listener of one event."""
    _listeners.pop(name, None)
