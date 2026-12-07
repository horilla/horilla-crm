# Events: Letting Modules React Without Importing Each Other

Use events when one module should react to something another module did, and you
do not want the two to import each other.

The module that sends an event does not know who listens. The module that
listens does not import the sender. They share only two things: the **event
name** and the **shape of its payload**, like two services sharing a web API.

The code is in `horilla/contrib/core/events.py`. It knows no app and defines no
events.

## Sending An Event

```python
from horilla.contrib.core.events import emit

replies = emit("invoice.paid", {
    "invoice_id": 41,
    "amount": Decimal("120.00"),
    "paid_on": timezone.now(),
    "company_id": 3,
})
```

`emit` returns the replies of the listeners that ran at once. If nothing is
listening, it returns an empty list, so the sender always works without them.

## Listening To An Event

```python
from horilla.contrib.core.events import on_event

@on_event("invoice.paid")
def record_payment(payload):
    ...
    return {"receipt_id": 12}      # optional
```

Put listeners in a module that is loaded at start-up, such as `signals.py`.

## The Rules

| Rule | Why |
|---|---|
| Name events `area.what_happened`, lowercase, joined by dots | One clear way to name them |
| Send plain values and ids only: text, numbers, dates, decimals, ids, lists, dicts | Keeps modules independent. Model objects are refused with an error that names the field. |
| A listener gets its own copy of the payload | One listener cannot change what another sees |
| A listener may return a dict, or nothing | The sender gets every dict back and can store the ids |
| A listener that fails is logged and skipped | The sender is never stopped by a listener |
| The sender owns the event | It documents the name and the payload in its own code |

## When A Listener Runs

| Option | Runs | Can reply | Payload |
|---|---|---|---|
| `@on_event(name)` | Immediately, inside `emit` | Yes | As sent |
| `@on_event(name, after_commit=True)` | After the database transaction commits | No | As sent |
| `@on_event(name, background=True)` | In a Celery task | No | JSON, so dates arrive as ISO text |

A background listener must be a plain function defined at module level, so
Celery can find it by its path.

Choose `after_commit` when the listener must never see data that is rolled
back. Choose `background` when the work is slow and the sender should not wait.

## Describing Your Event

Keep the contract next to the code that sends the event, for example in an
`events.py` file in your app: the event name as a constant, a list of the
payload keys with what each means, and which reply keys you use.

A listener should read the payload with `.get()` and cope when a key is
missing, because the sender and listener are separate modules and may change at
different times.

## Looking At What Is Connected

```
python manage.py list_events
```

lists every event that has a listener, and the functions that listen. It reads
what is registered at run time, so it shows only events something is listening
to.

## Testing

```python
from horilla.contrib.core.events import capture_events, emit

# Check what your code sends, without running anyone's listener
with capture_events() as captured:
    do_the_thing()
assert captured.names == ["invoice.paid"]
assert captured.payloads("invoice.paid")[0]["invoice_id"] == 41

# Record the events and still run the listeners
with capture_events(dispatch=True) as captured:
    do_the_thing()
```

## What Not To Do

- Do not send model objects, querysets or functions. Send ids and load them in
  the listener.
- Do not make the sender depend on a reply. A reply is a bonus, because nothing
  may be listening.
- Do not put an app name inside `horilla/contrib/core/events.py` or any other
  core code. Core must stay neutral.
