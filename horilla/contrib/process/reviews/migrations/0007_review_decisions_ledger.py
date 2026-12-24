"""
Move the review decisions from ``ReviewJob.additional_info`` into the
``ReviewDecision`` ledger, check the result, and drop the JSON.

One migration, three steps, one transaction:

1. ``backfill``: every job that still has ``field_reviews`` / ``review_history``
   gets its decisions written as ledger rows (``is_current`` marks the standing
   ones). Idempotent: a row that already exists (same job, reviewer, field, kind,
   comment and date) is updated instead of duplicated.
2. ``verify``: for every such job the number of decision events in the JSON must
   equal the number of ledger rows, and the current (field, status) pairs must be
   identical. On any mismatch it logs the job ids and raises ``RuntimeError``;
   the transaction rolls back, so the backfill is undone and the JSON is kept.
3. ``cleanup``: only after verify passed, ``field_reviews`` and
   ``review_history`` are popped from ``ReviewJob.additional_info``. Other keys
   and the column stay; ``ApprovalInstance.additional_info`` is never touched.

Reverse is a no-op: the JSON cannot be restored, so take a database backup
before migrating.

The event logic (``derive_events`` / ``json_decisions``) is a snapshot copy kept
here on purpose: a historical migration must not import application code that
may change later.
"""

import logging

from django.conf import settings
from django.db import migrations
from django.db.models import Q
from django.utils.dateparse import parse_datetime

logger = logging.getLogger(__name__)

BATCH_SIZE = 500
DECIDED = ("approved", "rejected")
REMOVED_KEYS = ("field_reviews", "review_history")


def _jobs_with_json(apps):
    ReviewJob = apps.get_model("reviews", "ReviewJob")
    return ReviewJob._base_manager.filter(
        Q(additional_info__has_key="field_reviews")
        | Q(additional_info__has_key="review_history")
    ).order_by("pk")


def _parse_at(value):
    if not isinstance(value, str):
        return value
    try:
        return parse_datetime(value)
    except ValueError:
        return None


def _user_name(user):
    if not user:
        return ""
    full = f"{user['first_name']} {user['last_name']}".strip()
    return full or user["username"] or user["email"] or ""


def derive_events(info, snapshot):
    """Ledger events described by one job's ``field_reviews`` / ``review_history``."""
    field_reviews = info.get("field_reviews") or {}
    history = info.get("review_history") or []
    events = []
    seen_edits = set()

    def add_edit(field, at, value, current):
        key = (field, str(at))
        if key in seen_edits:
            return
        seen_edits.add(key)
        events.append(
            {
                "kind": "edited",
                "field": field,
                "by": None,
                "who": "none",
                "at": at,
                "comment": "",
                "value": value,
                "current": current,
            }
        )

    for field, meta in field_reviews.items():
        status = meta.get("status")
        if status in DECIDED:
            events.append(
                {
                    "kind": status,
                    "field": field,
                    "by": meta.get("reviewed_by_id"),
                    "who": "assignee",
                    "at": meta.get("reviewed_at"),
                    "comment": meta.get("comment") or "",
                    "value": snapshot.get(field),
                    "current": True,
                }
            )
        if meta.get("reset_at"):
            add_edit(field, meta["reset_at"], meta.get("previous_value"), True)
    for entry in history:
        field = entry.get("field")
        if entry.get("event") == "resubmitted":
            meta = field_reviews.get(field) or {}
            current = meta.get("status") not in DECIDED and (
                meta.get("resubmitted_at") == entry.get("at")
            )
            events.append(
                {
                    "kind": "resubmitted",
                    "field": field,
                    "by": entry.get("by_id"),
                    "who": "by",
                    "at": entry.get("at"),
                    "comment": "",
                    "value": entry.get("previous_value"),
                    "current": current,
                }
            )
            continue
        if entry.get("status") in DECIDED:
            events.append(
                {
                    "kind": entry["status"],
                    "field": field,
                    "by": entry.get("reviewed_by_id"),
                    "who": "assignee",
                    "at": entry.get("reviewed_at"),
                    "comment": entry.get("comment") or "",
                    "value": entry.get("value"),
                    "current": False,
                }
            )
        if entry.get("reset_at"):
            add_edit(field, entry["reset_at"], entry.get("value"), False)

    # Only the latest edit / resubmission of a field can be the one it waits on.
    latest = {}
    for ev in events:
        if ev["kind"] in ("edited", "resubmitted") and ev["current"]:
            at = str(ev["at"])
            if ev["field"] not in latest or at > latest[ev["field"]]:
                latest[ev["field"]] = at
    for ev in events:
        if ev["kind"] in ("edited", "resubmitted") and ev["current"]:
            ev["current"] = str(ev["at"]) == latest[ev["field"]]
    return events


def _load_users(User, jobs):
    ids = set()
    for job in jobs:
        ids.add(job.assigned_to_id)
        info = job.additional_info or {}
        for meta in (info.get("field_reviews") or {}).values():
            ids.add(meta.get("reviewed_by_id"))
        for entry in info.get("review_history") or []:
            ids.add(entry.get("reviewed_by_id"))
            ids.add(entry.get("by_id"))
    ids = {i for i in ids if isinstance(i, int)}
    rows = User._base_manager.filter(pk__in=ids).values(
        "pk", "first_name", "last_name", "username", "email"
    )
    return {row["pk"]: row for row in rows}


def _process(apps, jobs):
    ReviewDecision = apps.get_model("reviews", "ReviewDecision")
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    users = _load_users(User, jobs)
    existing = {}
    for row in ReviewDecision._base_manager.filter(job__in=jobs):
        existing.setdefault(row.job_id, []).append(row)

    to_create, to_update = [], []
    for job in jobs:
        rows = existing.get(job.pk, [])
        snapshot = job.review_fields_snapshot or {}
        for ev in derive_events(job.additional_info or {}, snapshot):
            if ev["who"] == "assignee":
                reviewer = _user_name(users.get(job.assigned_to_id))
                decided_by = ev["by"] if ev["by"] in users else job.assigned_to_id
            elif ev["who"] == "by":
                reviewer = _user_name(users.get(ev["by"]))
                decided_by = ev["by"] if ev["by"] in users else None
            else:
                reviewer, decided_by = "", None
            decided_at = _parse_at(ev["at"])
            match = next(
                (
                    r
                    for r in rows
                    if (r.reviewer, r.field_name, r.kind, r.comment, r.decided_at)
                    == (reviewer, ev["field"], ev["kind"], ev["comment"], decided_at)
                ),
                None,
            )
            if match is not None:
                rows.remove(match)
                match.is_current = ev["current"]
                match.value = ev["value"]
                match.decided_by_id = decided_by
                to_update.append(match)
            else:
                to_create.append(
                    ReviewDecision(
                        job_id=job.pk,
                        company_id=job.company_id,
                        reviewer=reviewer,
                        decided_by_id=decided_by,
                        field_name=ev["field"],
                        kind=ev["kind"],
                        comment=ev["comment"],
                        value=ev["value"],
                        decided_at=decided_at,
                        is_current=ev["current"],
                    )
                )

    if to_update:
        ReviewDecision._base_manager.bulk_update(
            to_update, ["is_current", "value", "decided_by"], batch_size=BATCH_SIZE
        )
    if to_create:
        ReviewDecision._base_manager.bulk_create(to_create, batch_size=BATCH_SIZE)


def json_decisions(info):
    """
    ``(event count, {(field, status)} of the current decisions)`` of a job's JSON.

    Counted independently of ``derive_events`` so ``verify`` is a real
    cross-check, not the same code checking itself.
    """
    field_reviews = info.get("field_reviews") or {}
    history = info.get("review_history") or []
    count = 0
    current = set()
    seen_edits = set()

    def edit(field, at):
        nonlocal count
        key = (field, str(at))
        if key not in seen_edits:
            seen_edits.add(key)
            count += 1

    for field, meta in field_reviews.items():
        if meta.get("status") in DECIDED:
            count += 1
            current.add((field, meta["status"]))
        if meta.get("reset_at"):
            edit(field, meta["reset_at"])
    for entry in history:
        if entry.get("event") == "resubmitted":
            count += 1
            continue
        if entry.get("status") in DECIDED:
            count += 1
        if entry.get("reset_at"):
            edit(entry["field"], entry["reset_at"])
    return count, current


def backfill(apps):
    batch = []
    for job in _jobs_with_json(apps).iterator(chunk_size=BATCH_SIZE):
        batch.append(job)
        if len(batch) >= BATCH_SIZE:
            _process(apps, batch)
            batch = []
    if batch:
        _process(apps, batch)


def verify(apps):
    """Raise ``RuntimeError`` unless the ledger matches the JSON for every job."""
    ReviewDecision = apps.get_model("reviews", "ReviewDecision")
    mismatched, checked, batch = [], 0, []

    def check(batch):
        counts, current = {}, {}
        for job_id, field, kind, is_current in ReviewDecision._base_manager.filter(
            job_id__in=[j.pk for j in batch]
        ).values_list("job_id", "field_name", "kind", "is_current"):
            counts[job_id] = counts.get(job_id, 0) + 1
            if is_current and kind in DECIDED:
                current.setdefault(job_id, set()).add((field, kind))
        for job in batch:
            count, expected = json_decisions(job.additional_info or {})
            if count != counts.get(job.pk, 0) or expected != current.get(job.pk, set()):
                mismatched.append(job.pk)

    for job in _jobs_with_json(apps).iterator(chunk_size=BATCH_SIZE):
        batch.append(job)
        checked += 1
        if len(batch) >= BATCH_SIZE:
            check(batch)
            batch = []
    if batch:
        check(batch)

    if mismatched:
        logger.error(
            "reviews.0007: ledger does not match the JSON for review job ids %s",
            mismatched,
        )
        raise RuntimeError(
            "Review decision ledger does not match additional_info for "
            f"{len(mismatched)} of {checked} review job(s); nothing was changed. "
            f"Job ids: {mismatched[:50]}{' ...' if len(mismatched) > 50 else ''}"
        )


def cleanup(apps):
    """Pop the two moved keys from every job that still has them."""
    ReviewJob = apps.get_model("reviews", "ReviewJob")
    # Fetch by id (not by the has_key filter) so the rows being cleaned do not
    # drop out of the query while it is still being read.
    ids = list(_jobs_with_json(apps).values_list("pk", flat=True))
    for start in range(0, len(ids), BATCH_SIZE):
        batch = list(
            ReviewJob._base_manager.filter(pk__in=ids[start : start + BATCH_SIZE])
        )
        for job in batch:
            info = dict(job.additional_info or {})
            for key in REMOVED_KEYS:
                info.pop(key, None)
            job.additional_info = info
        ReviewJob._base_manager.bulk_update(batch, ["additional_info"])


def move_decisions_to_ledger(apps, schema_editor):
    backfill(apps)
    verify(apps)
    cleanup(apps)


class Migration(migrations.Migration):

    dependencies = [
        ("reviews", "0006_reviewdecision"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(move_decisions_to_ledger, migrations.RunPython.noop)
    ]
