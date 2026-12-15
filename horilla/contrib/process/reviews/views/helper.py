"""
helper view for review job
"""

# First party imports (Horilla)
from horilla.contrib.core.models import HorillaContentType
from horilla.contrib.notifications.methods import create_notification
from horilla.db import models as db_models
from horilla.db import transaction
from horilla.utils import timezone
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .. import ledger
from ..models import ReviewDecision, ReviewJob


def _is_record_owned_by_user(record, user):
    """Check ownership using model OWNER_FIELDS, then fallback to created_by."""
    if not record or not user:
        return False

    user_id = getattr(user, "id", None)
    if not user_id:
        return False

    owner_fields = list(getattr(record, "OWNER_FIELDS", []) or [])
    for field_name in owner_fields:
        if not hasattr(record, field_name):
            continue

        # Fast path for FK-like owner fields.
        owner_id_attr = f"{field_name}_id"
        if getattr(record, owner_id_attr, None) == user_id:
            return True

        owner_value = getattr(record, field_name, None)
        if owner_value is None:
            continue

        # Handle M2M owners (e.g. specific_users).
        if hasattr(owner_value, "filter") and hasattr(owner_value, "exists"):
            try:
                if owner_value.filter(pk=user_id).exists():
                    return True
            except Exception:
                pass
            continue

        # Handle direct user object owners.
        if getattr(owner_value, "pk", None) == user_id:
            return True

    # Generic fallback for models without OWNER_FIELDS.
    return getattr(record, "created_by_id", None) == user_id


def _get_record_owner_users(record):
    """Resolve owner users from OWNER_FIELDS (or created_by fallback)."""
    owners = []
    if not record:
        return owners

    owner_fields = list(getattr(record, "OWNER_FIELDS", []) or [])
    for field_name in owner_fields:
        if not hasattr(record, field_name):
            continue
        owner_value = getattr(record, field_name, None)
        if owner_value is None:
            continue
        if hasattr(owner_value, "all"):
            try:
                owners.extend(list(owner_value.all()))
            except Exception:
                pass
            continue
        if getattr(owner_value, "pk", None):
            owners.append(owner_value)

    if not owners and getattr(record, "created_by", None):
        owners.append(record.created_by)

    uniq = {}
    for user in owners:
        if getattr(user, "pk", None):
            uniq[user.pk] = user
    return list(uniq.values())


def _get_sibling_jobs(job):
    """
    Return all ReviewJob rows for the same record + process + rule,
    INCLUDING the current job itself.
    These are all the parallel approver jobs for one review assignment.
    """
    siblings = list(
        ReviewJob.all_objects.filter(
            reviews_id=job.reviews_id,
            review_rule_id=job.review_rule_id,
            content_type_id=job.content_type_id,
            object_id=job.object_id,
            is_active=True,
        )
    )
    # One query for the current decisions of all of them (no per-job lookups).
    ledger.attach_current_decisions(siblings)
    return siblings


def _aggregate_field_status(field_key, sibling_jobs):
    """
    Compute the aggregate review status for a single field across all sibling jobs.

    Rules:
    - "approved"  → every approver has approved this field
    - "rejected"  → at least one approver has rejected this field
    - "pending"   → otherwise (some have not reviewed yet, or none have)
    """
    statuses = []
    for sibling in sibling_jobs:
        statuses.append(ledger.current_status(sibling, field_key))

    if not statuses:
        return "pending"
    if any(s == ReviewJob.STATUS_REJECTED for s in statuses):
        return ReviewJob.STATUS_REJECTED
    sample_job = sibling_jobs[0] if sibling_jobs else None
    review_rule = getattr(sample_job, "review_rule", None)
    if review_rule and getattr(review_rule, "approver_type", "") == "role":
        required_role_ids = set(review_rule.approver_roles.values_list("id", flat=True))
        if not required_role_ids:
            return "pending"

        approved_role_ids = set()
        for sibling in sibling_jobs:
            if ledger.current_status(sibling, field_key) != ReviewJob.STATUS_APPROVED:
                continue
            role_id = getattr(getattr(sibling, "assigned_to", None), "role_id", None)
            if role_id in required_role_ids:
                approved_role_ids.add(role_id)

        if approved_role_ids == required_role_ids:
            return ReviewJob.STATUS_APPROVED
        return "pending"

    if all(s == ReviewJob.STATUS_APPROVED for s in statuses):
        return ReviewJob.STATUS_APPROVED
    return "pending"


def _aggregate_field_comment(field_key, sibling_jobs):
    """
    Collect all reviewer comments for a field and combine them for display.
    Format: "ApproverName: <comment>" per sibling that has a non-empty comment.
    """
    parts = []
    for sibling in sibling_jobs:
        row = ledger.current_decision(sibling, field_key)
        comment = ((row.comment if row else "") or "").strip()
        if comment:
            reviewer_name = (
                str(sibling.assigned_to) if sibling.assigned_to_id else "Reviewer"
            )
            parts.append(f"{reviewer_name}: {comment}")
    return " | ".join(parts)


def _check_and_complete_all_jobs(job, acting_user, request=None):
    """
    After an approver saves their field decision, check whether ALL sibling jobs
    now have every field approved.  If so, mark every pending sibling as approved
    and return True.  Otherwise return False.

    """
    siblings = _get_sibling_jobs(job)
    snapshot_keys = list((job.review_fields_snapshot or {}).keys())

    if not snapshot_keys:
        return False

    # Verify each field is globally approved per aggregation rule:
    # - user approvers: all approvers approved
    # - role approvers: at least one approver per selected role approved
    for key in snapshot_keys:
        if _aggregate_field_status(key, siblings) != ReviewJob.STATUS_APPROVED:
            return False

    # All approvers have approved all fields → complete all pending sibling jobs.
    now = timezone.now()
    for sibling in siblings:
        if sibling.status == ReviewJob.STATUS_PENDING:
            sibling.status = ReviewJob.STATUS_APPROVED
            sibling.reviewed_by = acting_user
            sibling.reviewed_at = now
            sibling.save(
                update_fields=["status", "reviewed_by", "reviewed_at", "updated_at"]
            )

    # Record post_save does not run when only ReviewJob rows change; start approval flow here.
    record = job.content_object
    if record:
        try:
            from ..utils import sync_approval_for_record_if_available

            sync_approval_for_record_if_available(record)
        except Exception:
            pass

    return True


VIEW_REVIEW_JOB_PERM = "reviews.view_reviewjob"
CHANGE_REVIEW_JOB_PERM = "reviews.change_reviewjob"
VIEW_OWN_REVIEW_JOB_PERM = "reviews.view_own_reviewjob"
CHANGE_OWN_REVIEW_JOB_PERM = "reviews.change_own_reviewjob"


def user_has_review_job_perm(user, *, change=False):
    """
    Model-level access to review jobs.

    ``change`` implies ``view``: a user who may change review jobs can also see them.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if user.has_perm(CHANGE_REVIEW_JOB_PERM):
        return True
    return False if change else user.has_perm(VIEW_REVIEW_JOB_PERM)


def user_has_review_job_own_perm(user):
    """``view_own``: the user may see the review jobs of the records they own."""
    return bool(
        getattr(user, "is_authenticated", False)
        and user.has_perm(VIEW_OWN_REVIEW_JOB_PERM)
    )


def owned_record_jobs_filter(user, queryset):
    """
    ``Q`` matching the jobs of ``queryset`` whose record is owned by ``user``
    (or by a user under them), by the record model's ``OWNER_FIELDS`` or, for a
    model without them, ``created_by``.
    """
    from horilla.contrib.core.utils import (  # pylint: disable=import-outside-toplevel
        get_allowed_user_ids,
    )
    from horilla.db.models import Q  # pylint: disable=import-outside-toplevel

    allowed_ids = list(get_allowed_user_ids(user))
    match = Q(pk__in=[])
    for content_type in HorillaContentType.objects.filter(
        pk__in=queryset.order_by().values("content_type_id")
    ):
        model = content_type.model_class()
        if model is None:
            continue
        owner_q = Q()
        for field_name in list(getattr(model, "OWNER_FIELDS", None) or ["created_by"]):
            try:
                model._meta.get_field(field_name)
            except Exception:  # pylint: disable=broad-exception-caught
                continue
            owner_q |= Q(**{f"{field_name}__in": allowed_ids})
        if not owner_q:
            continue
        owned_ids = model._base_manager.filter(owner_q).values("pk")
        match |= Q(content_type_id=content_type.pk, object_id__in=owned_ids)
    return match


def is_review_job_approver(job, user):
    """True when ``user`` is one of the approvers of this review assignment."""
    user_id = getattr(user, "id", None)
    if not user_id:
        return False
    return any(s.assigned_to_id == user_id for s in _get_sibling_jobs(job))


def can_view_review_job(user, job):
    """Model ``view``/``change`` permission, or being one of the approvers."""
    return user_has_review_job_perm(user) or is_review_job_approver(job, user)


def can_change_review_job(user, job):
    """Model ``change`` permission, or being the approver this job is assigned to."""
    return user_has_review_job_perm(user, change=True) or (
        job.assigned_to_id == getattr(user, "id", None)
    )


def can_resubmit_review_field(user, job, record):
    """
    Who may correct a rejected field and resubmit it.

    Approvers and users with the Review Job ``change`` permission, or the
    record's owner who holds ``change_own``. ``view_own`` alone only lets an
    owner look at the job, never change it.
    """
    if can_change_review_job(user, job):
        return True
    return bool(
        _is_record_owned_by_user(record, user)
        and user.has_perm(CHANGE_OWN_REVIEW_JOB_PERM)
    )


def field_label(record, field_name):
    """Human label for a field of ``record`` (falls back to a title-cased name)."""
    label = str(field_name).replace("_", " ").title()
    if record is not None:
        try:
            verbose = getattr(record._meta.get_field(field_name), "verbose_name", None)
            if verbose:
                label = str(verbose).title()
        except Exception:
            pass
    return label


def notify_users(users, message, sender=None, instance=None):
    """Send ``message`` as a notification to every user that has a primary key."""
    for user in users:
        if not getattr(user, "pk", None):
            continue
        create_notification(
            user=user,
            message=message,
            sender=sender,
            instance=instance,
        )


def viewer_field_decision(field_key, sibling_jobs, user):
    """
    The status of one field as the viewer should see it.

    While approvers are still deciding (the field is pending overall) an approver
    who already decided it sees their own decision instead of "Pending".
    """
    aggregate = _aggregate_field_status(field_key, sibling_jobs)
    if aggregate != ReviewJob.STATUS_PENDING:
        return aggregate
    for sibling in sibling_jobs:
        if getattr(sibling, "assigned_to_id", None) != getattr(user, "pk", None):
            continue
        status = ledger.current_status(sibling, field_key)
        if status in (ReviewJob.STATUS_APPROVED, ReviewJob.STATUS_REJECTED):
            return status
    return aggregate


def get_approvers_done(sibling_jobs, snapshot_keys):
    """
    Count the approvers that have approved every field of their own job.

    "Done" means the job is approved, or each reviewed field carries an approved
    decision, even if the overall job status has not been flipped yet.
    """
    done = 0
    for sibling in sibling_jobs:
        if sibling.status == ReviewJob.STATUS_APPROVED:
            done += 1
            continue
        if not snapshot_keys:
            continue
        if all(
            ledger.current_status(sibling, k) == ReviewJob.STATUS_APPROVED
            for k in snapshot_keys
        ):
            done += 1
    return done


def get_field_previous_value(field_key, sibling_jobs):
    """
    Return ``(has_previous, value)`` for a field whose value was edited after it
    had been reviewed and that is waiting for a new decision.
    """
    for sibling in sibling_jobs:
        if ledger.current_decision(sibling, field_key):
            continue
        marker = ledger.pending_marker(sibling, field_key)
        if marker is not None:
            value = marker.value
            return True, ("-" if value in (None, "") else value)
    return False, ""


def resubmit_rejected_field(request, job, field_key, new_value):
    """
    Save a corrected value for a rejected field and send it back for review.

    The field goes back to "pending" in EVERY sibling job so all approvers can
    review the new value, and the value it had is remembered.

    Returns ``(outcome, error)`` where ``outcome`` is ``"ok"``, ``"not_rejected"``
    (only rejected fields can be resubmitted), ``"missing"`` (no such field) or
    ``"error"`` (``error`` holds the message to show).
    """
    record = getattr(job, "content_object", None)
    sibling_jobs = _get_sibling_jobs(job)
    if _aggregate_field_status(field_key, sibling_jobs) != ReviewJob.STATUS_REJECTED:
        return "not_rejected", None
    if record is None or not hasattr(record, field_key):
        return "missing", None
    try:
        model_field = record._meta.get_field(field_key)
        if isinstance(model_field, db_models.ForeignKey):
            if not str(new_value).strip():
                setattr(record, field_key, None)
            else:
                rel_obj = model_field.related_model.objects.filter(pk=new_value).first()
                setattr(record, field_key, rel_obj)
        else:
            setattr(record, field_key, model_field.to_python(new_value))
        # This function resets the field itself; don't let the edit trigger repeat it.
        record._review_skip_edit = True
        record.save(update_fields=[field_key, "updated_at"])
    except Exception as e:
        return "error", str(e)

    updated_val = getattr(record, field_key, None)
    updated_val_str = None if updated_val is None else str(updated_val)
    now = timezone.now()
    with transaction.atomic():
        for sibling in sibling_jobs:
            snapshot = dict(sibling.review_fields_snapshot or {})
            previous_value = snapshot.get(field_key)
            # The old decision is superseded and the field waits for a new one.
            ledger.record_resubmit(
                sibling, field_key, previous_value, request.user, at=now
            )
            snapshot[field_key] = updated_val_str
            sibling.review_fields_snapshot = snapshot
            sibling.save(update_fields=["review_fields_snapshot", "updated_at"])

    if job.reviews.notify_on_submission:
        notify_users(
            [s.assigned_to for s in sibling_jobs if getattr(s.assigned_to, "pk", None)],
            _("%(owner)s resubmitted %(field)s in %(process)s for %(record)s.")
            % {
                "owner": str(request.user),
                "field": field_label(record, field_key),
                "process": str(job.reviews),
                "record": str(record or "-"),
            },
            sender=request.user,
            instance=record,
        )
    return "ok", None


def describe_decision(row, record=None):
    """
    ``(who, field label, comment)`` of a ledger row, as the timeline shows it.

    The comment is the reviewer's own comment plus a note that tells what the
    row means for edits, resubmissions and decisions on an earlier value.
    """
    if record is None:
        record = safe_content_object(row.job)
    field = row.field_name
    comment = row.comment or ""
    note = ""
    if row.kind == ReviewDecision.KIND_EDITED:
        comment = _value_changed_note(display_snapshot_value(record, field, row.value))
        note = _("Earlier decisions were reset.")
    elif row.kind == ReviewDecision.KIND_RESUBMITTED:
        comment = _value_changed_note(display_snapshot_value(record, field, row.value))
    elif not row.is_current:
        # A decision that no longer stands: if it was about a value that has
        # since been replaced, say so.
        current_value = (row.job.review_fields_snapshot or {}).get(field)
        if row.value != current_value:
            note = _("Decision on the previous value (%(value)s).") % {
                "value": _display_value(
                    display_snapshot_value(record, field, row.value)
                )
            }
    return (
        row.reviewer or "-",
        field_label(record, field) if field else "-",
        " ".join(str(part) for part in (comment, note) if part).strip(),
    )


def build_review_timeline(job, record):
    """
    Return the decision timeline of a review job, newest first.

    Read straight from the ledger: every decision, the decisions an edit made
    obsolete, the edits and the resubmissions.
    """
    events = []
    for row in ledger.timeline_queryset(job):
        who, field, comment = describe_decision(row, record)
        events.append(
            {
                "who": who,
                "field": field,
                "kind": row.kind,
                "comment": comment,
                "at": row.decided_at,
            }
        )
    events.sort(key=lambda e: e["at"].timestamp() if e["at"] else 0, reverse=True)
    return events


def display_snapshot_value(record, field_name, raw):
    """
    Readable form of a stored review value.

    The snapshot keeps what the database holds: Show the related record's name
    and the choice's label instead; anything else is returned unchanged.
    """
    if raw in (None, "") or record is None:
        return raw
    try:
        field = record._meta.get_field(field_name)
    except Exception:
        return raw
    try:
        if getattr(field, "is_relation", False) and getattr(
            field, "related_model", None
        ):
            if field.many_to_many or field.one_to_many:
                return raw
            related = field.related_model._default_manager.filter(pk=raw).first()
            return str(related) if related is not None else raw
        flat = getattr(field, "flatchoices", None)
        if flat:
            return dict((str(k), v) for k, v in flat).get(str(raw), raw)
    except Exception:
        return raw
    return raw


def _display_value(value):
    return "-" if value in (None, "") else value


def _value_changed_note(previous_value):
    return _("Previous value: %(value)s.") % {"value": _display_value(previous_value)}


def safe_content_object(job):
    """Return the record a review job is about, or ``None`` if it is gone."""
    try:
        return job.content_object
    except Exception:
        return None


def can_open_review_job(user, job):
    """Approvers, users with the Review Job permission and the record's owners."""
    return can_view_review_job(user, job) or _is_record_owned_by_user(
        safe_content_object(job), user
    )
