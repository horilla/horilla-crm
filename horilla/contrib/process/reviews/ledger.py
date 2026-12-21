"""
The review decision ledger.

``ReviewDecision`` is the single source of truth for what the approvers of a
review decided. Every decision, edit and resubmission is appended as a row the
moment it happens; the rows flagged ``is_current`` are the standing state.

All writers lock the review job row first, so two approvers saving at the same
time (or an approver and an edit of the record) are serialized and neither
overwrites the other.
"""

from horilla.db import transaction
from horilla.utils import timezone

from .models import ReviewDecision, ReviewJob


def user_display_name(user):
    """Readable name of a user, falling back to username/email when unnamed."""
    if not user:
        return "-"
    return (
        str(user).strip()
        or getattr(user, "username", "")
        or getattr(user, "email", "")
        or "-"
    )


# --------------------------------------------------------------------------- #
# Write side
# --------------------------------------------------------------------------- #


def _lock(job):
    """Serialize writers of one job's ledger (row lock; a no-op on SQLite)."""
    list(ReviewJob.all_objects.select_for_update().filter(pk=job.pk).values_list("pk"))


def _forget(job):
    """Drop the current-state cache of ``job`` after it was written to."""
    job.__dict__.pop("_ledger", None)


def _supersede(job, field_key):
    """Flag every current row of one field of a job as no longer current."""
    return ReviewDecision.all_objects.filter(
        job=job, field_name=field_key, is_current=True
    ).update(is_current=False)


def _append(job, **values):
    return ReviewDecision.all_objects.create(
        job=job, company_id=job.company_id, **values
    )


def record_decision(job, field_key, status, comment, user, at=None):
    """An approver approves / rejects a field: supersede their old row, add the new."""
    at = at or timezone.now()
    with transaction.atomic():
        _lock(job)
        _supersede(job, field_key)
        row = _append(
            job,
            reviewer=user_display_name(job.assigned_to),
            decided_by=user if getattr(user, "pk", None) else None,
            field_name=field_key,
            kind=status,
            comment=comment or "",
            value=(job.review_fields_snapshot or {}).get(field_key),
            decided_at=at,
            created_by=user if getattr(user, "pk", None) else None,
        )
    _forget(job)
    return row


def record_reset(job, field_key, previous_value, at=None):
    """
    The reviewed value was edited: the approver's decision on the old value no
    longer stands. Returns True when there was a decision to reset.
    """
    at = at or timezone.now()
    with transaction.atomic():
        _lock(job)
        had_decision = ReviewDecision.all_objects.filter(
            job=job,
            field_name=field_key,
            is_current=True,
            kind__in=ReviewDecision.DECISION_KINDS,
        ).exists()
        if not had_decision:
            return False
        _supersede(job, field_key)
        _append(
            job,
            field_name=field_key,
            kind=ReviewDecision.KIND_EDITED,
            value=previous_value,
            decided_at=at,
        )
    _forget(job)
    return True


def record_resubmit(job, field_key, previous_value, user, at=None):
    """A rejected field was corrected and sent back for a new decision."""
    at = at or timezone.now()
    with transaction.atomic():
        _lock(job)
        _supersede(job, field_key)
        row = _append(
            job,
            reviewer=user_display_name(user),
            decided_by=user if getattr(user, "pk", None) else None,
            field_name=field_key,
            kind=ReviewDecision.KIND_RESUBMITTED,
            value=previous_value,
            decided_at=at,
            created_by=user if getattr(user, "pk", None) else None,
        )
    _forget(job)
    return row


# --------------------------------------------------------------------------- #
# Read side
# --------------------------------------------------------------------------- #


def attach_current_decisions(jobs):
    """
    Load the current rows of every job in ONE query and cache them on the jobs.

    Afterwards ``current_decision`` / ``pending_marker`` answer without queries.
    """
    jobs = list(jobs)
    for job in jobs:
        job._ledger = {}
    by_id = {job.pk: job for job in jobs}
    if not by_id:
        return jobs
    rows = ReviewDecision.all_objects.filter(
        job_id__in=by_id, is_current=True
    ).order_by("id")
    for row in rows:
        slot = by_id[row.job_id]._ledger.setdefault(row.field_name, {})
        key = "decision" if row.kind in ReviewDecision.DECISION_KINDS else "marker"
        slot[key] = row  # the newest row wins
    return jobs


def _slot(job, field_key):
    if "_ledger" not in job.__dict__:
        attach_current_decisions([job])
    return job._ledger.get(field_key, {})


def current_decision(job, field_key):
    """The approver's standing approved / rejected row for a field, or None."""
    return _slot(job, field_key).get("decision")


def current_status(job, field_key):
    """``"approved"``, ``"rejected"`` or ``""`` (no standing decision)."""
    row = current_decision(job, field_key)
    return row.kind if row else ""


def pending_marker(job, field_key):
    """The current edited / resubmitted row of a field waiting for a decision."""
    return _slot(job, field_key).get("marker")


def timeline_queryset(job, base=None):
    """
    The rows of the Decision Timeline of ``job``: every row of every approver of
    the same review. One edit or resubmission is written per approver but is a
    single event, so those are shown once.
    """
    base = ReviewDecision.all_objects.all() if base is None else base
    sibling_ids = list(
        ReviewJob.all_objects.filter(
            reviews_id=job.reviews_id,
            review_rule_id=job.review_rule_id,
            content_type_id=job.content_type_id,
            object_id=job.object_id,
            is_active=True,
        ).values_list("pk", flat=True)
    )
    seen, keep = set(), []
    rows = (
        ReviewDecision.all_objects.filter(job_id__in=sibling_ids)
        .order_by("id")
        .values_list("pk", "kind", "field_name", "decided_at")
    )
    for pk, kind, field_name, decided_at in rows:
        if kind in ReviewDecision.MARKER_KINDS:
            key = (
                kind,
                field_name,
                decided_at.replace(second=0, microsecond=0) if decided_at else None,
            )
            if key in seen:
                continue
            seen.add(key)
        keep.append(pk)
    return base.filter(pk__in=keep).select_related("job")
