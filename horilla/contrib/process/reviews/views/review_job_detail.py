"""Full-page detail view of a review job (Details and Decision Timeline tabs)."""

# Third-party imports (Django)
from django.contrib import messages
from django.utils.safestring import mark_safe

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin, login_redirect
from horilla.contrib.generics.templatetags.horilla_tags.display_tags import (
    render_user_chip,
)
from horilla.contrib.generics.views import HorillaListView, HorillaTabView
from horilla.shortcuts import get_object_or_404, render
from horilla.urls import reverse, reverse_lazy
from horilla.utils.decorators import htmx_required, method_decorator
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import TemplateView
from horilla.web import HttpNotFound, HttpResponse, ScriptResponse

# Local imports
from ..ledger import current_status, timeline_queryset
from ..models import ReviewDecision, ReviewJob
from .helper import (
    _aggregate_field_comment,
    _aggregate_field_status,
    _get_sibling_jobs,
    can_change_review_job,
    can_open_review_job,
    can_resubmit_review_field,
    display_snapshot_value,
    field_label,
    get_approvers_done,
    get_field_previous_value,
    resubmit_rejected_field,
    safe_content_object,
    viewer_field_decision,
)

# Fields that are bookkeeping, not part of the record's own details.
EXCLUDED_FIELDS = {
    "id",
    "pk",
    "is_active",
    "additional_info",
    "company",
    "created_at",
    "created_by",
    "updated_at",
    "updated_by",
}

# status -> (label, status_badge variant)
FIELD_STATUS = {
    ReviewJob.STATUS_APPROVED: (_("Approved"), "success"),
    ReviewJob.STATUS_REJECTED: (_("Rejected"), "danger"),
    ReviewJob.STATUS_PENDING: (_("Pending"), "neutral"),
}


def _list_url():
    return f"{reverse_lazy('reviews:review_job_view')}?section=my_jobs"


def _record_fields(record):
    """``[(label, field_name)]`` of the record's own fields (as in the approval Details tab)."""
    if record is None:
        return []
    fields = []
    for field in record._meta.fields:
        if field.name in EXCLUDED_FIELDS:
            continue
        if hasattr(field, "editable") and not field.editable:
            continue
        fields.append((field.verbose_name, field.name))
    return fields


def build_job_context(request, job):
    """Everything the review job detail page and its tabs need."""
    user = request.user
    record = safe_content_object(job)
    siblings = _get_sibling_jobs(job)
    snapshot = job.review_fields_snapshot or {}
    snapshot_keys = list(snapshot.keys())
    is_pending = job.status == ReviewJob.STATUS_PENDING

    # Same rules as the review modal: approvers decide, owners fix rejected fields.
    can_decide = can_change_review_job(user, job)
    is_owner = can_resubmit_review_field(user, job, record)

    decided_states = (ReviewJob.STATUS_APPROVED, ReviewJob.STATUS_REJECTED)
    my_jobs = [s for s in siblings if getattr(s, "assigned_to_id", None) == user.pk]

    def decision_of(sibling, key):
        status = current_status(sibling, key)
        return status if status in decided_states else None

    def my_decision(key):
        for mine in my_jobs:
            status = decision_of(mine, key)
            if status:
                return status
        return None

    def review_info(key):
        agg = _aggregate_field_status(key, siblings)
        has_previous, previous = get_field_previous_value(key, siblings)
        can_inline_edit = agg == ReviewJob.STATUS_REJECTED and is_owner and is_pending
        # While other approvers are still to decide, show what this approver decided.
        shown = viewer_field_decision(key, siblings, user)
        label, variant = FIELD_STATUS.get(shown, FIELD_STATUS[ReviewJob.STATUS_PENDING])
        return {
            "status": agg,
            "status_label": label,
            "status_variant": variant,
            "has_previous": has_previous and agg == ReviewJob.STATUS_PENDING,
            "previous_value": display_snapshot_value(record, key, previous),
            "can_edit": can_inline_edit,
            "can_review": can_decide and is_pending and not can_inline_edit,
        }

    rows = []
    body_names = set()
    for label, name in _record_fields(record):
        body_names.add(name)
        row = {"label": label, "name": name, "review": name in snapshot}
        if row["review"]:
            row.update(review_info(name))
        rows.append(row)
    # A reviewed field the record no longer shows (e.g. not editable) is still listed.
    for key in snapshot_keys:
        if key not in body_names:
            rows.append(
                {
                    "label": field_label(record, key),
                    "name": key,
                    "review": True,
                    "snapshot_value": display_snapshot_value(
                        record, key, snapshot.get(key)
                    ),
                    **review_info(key),
                }
            )

    # An approver sees the fields they decided; everybody else sees fully decided fields.
    if my_jobs:
        decided = sum(1 for key in snapshot_keys if my_decision(key))
    else:
        decided = sum(
            1
            for key in snapshot_keys
            if _aggregate_field_status(key, siblings) != ReviewJob.STATUS_PENDING
        )
    total_fields = len(snapshot_keys)
    # Overall progress: every decision made by every approver on every field.
    possible = total_fields * len(siblings)
    made = sum(1 for sib in siblings for key in snapshot_keys if decision_of(sib, key))
    approver_users = {
        s.assigned_to.pk: s.assigned_to
        for s in siblings
        if getattr(s.assigned_to, "pk", None)
    }
    # Same user chip the record detail pages use (avatar + name, linked to the profile).
    approver_chips = [
        mark_safe(render_user_chip(u, request.user))
        for u in sorted(approver_users.values(), key=str)
    ]
    progress = int(made * 100 / possible) if possible else 0
    status_label, status_variant = FIELD_STATUS.get(
        job.status, FIELD_STATUS[ReviewJob.STATUS_PENDING]
    )
    return {
        "job": job,
        "record": record,
        "obj": record,
        "rows": rows,
        "status_label": status_label,
        "status_variant": status_variant,
        "is_finished": not is_pending,
        "summary": [
            (_("Process"), job.reviews),
            (_("Status"), status_label),
            (_("Approvers"), mark_safe("".join(approver_chips)) or "-"),
            (_("Progress"), f"{progress}%"),
            (_("Fields Reviewed"), f"{decided}/{total_fields}"),
        ],
        "approvers_done": get_approvers_done(siblings, snapshot_keys),
        "total_approvers": len(siblings),
        "list_url": _list_url(),
        "tab_url": reverse_lazy(
            "reviews:review_job_detail_tab_view", kwargs={"pk": job.pk}
        ),
    }


def _load_job_or_404(request, pk):
    """Fetch a review job the user may open, or raise a 404-style error."""
    job = get_object_or_404(
        ReviewJob.all_objects.select_related("reviews", "content_type"), pk=pk
    )
    if not can_open_review_job(request.user, job):
        raise HttpNotFound(_("You do not have access to this review job."))
    return job


class ReviewJobPageView(LoginRequiredMixin, TemplateView):
    """Full-page detail view of a review job (pending or finished)."""

    template_name = "reviews/review_job_detail.html"

    def get(self, request, *args, **kwargs):
        """Render the page fragment; direct loads get the page shell that fetches it."""
        job = ReviewJob.all_objects.filter(pk=self.kwargs["pk"]).first()
        if job is None:
            messages.warning(request, str(_("This review job no longer exists.")))
            if request.headers.get("HX-Request") == "true":
                resp = HttpResponse()
                resp["HX-Redirect"] = _list_url()
                return resp
            return HttpResponse(
                f'<html><body><script>window.location.replace("{_list_url()}");</script></body></html>'
            )

        # Direct (non-HTMX) page loads can't render the fragment properly.
        if request.headers.get("HX-Request") != "true":
            query = request.GET.copy()
            query.setdefault("section", "my_jobs")
            return render(
                request,
                "reviews/review_job_detail_page.html",
                {"query_string": query.urlencode()},
            )
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        job = _load_job_or_404(self.request, self.kwargs["pk"])
        context.update(build_job_context(self.request, job))
        return context


@method_decorator(htmx_required, name="dispatch")
class ReviewJobDetailTabView(HorillaTabView):
    """Tab container (Details, Decision Timeline) of the review job detail page."""

    view_id = "review-job-detail-tab-view"

    def dispatch(self, request, *args, **kwargs):
        """Ensure the user is authenticated before rendering tabs."""
        if not request.user.is_authenticated:
            return login_redirect(request)
        return TemplateView.dispatch(self, request, *args, **kwargs)

    def setup(self, request, *args, **kwargs):
        """Configure the review job detail tabs."""
        super().setup(request, *args, **kwargs)
        self.tabs = [
            {
                "title": _("Details"),
                "url": reverse_lazy("reviews:review_job_detail_details_tab_view"),
                "target": "tab-review-job-details-content",
                "id": "review-job-details",
            },
            {
                "title": _("Decision Timeline"),
                "url": reverse_lazy("reviews:review_job_detail_timeline_tab_view"),
                "target": "tab-review-job-timeline-content",
                "id": "review-job-timeline",
            },
        ]


class ReviewJobDetailDetailsTabView(LoginRequiredMixin, TemplateView):
    """Details tab: the record's fields, with a review icon next to reviewed ones."""

    template_name = "reviews/review_tabs/job_details_tab.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        job = _load_job_or_404(self.request, self.request.GET.get("pk"))
        context.update(build_job_context(self.request, job))
        return context


@method_decorator(htmx_required, name="dispatch")
class ReviewJobDetailTimelineTabView(LoginRequiredMixin, HorillaListView):
    """Decision Timeline tab: every decision, edit and resubmission, newest first."""

    model = ReviewDecision
    view_id = "review-job-timeline-list"
    search_url = reverse_lazy("reviews:review_job_detail_timeline_tab_view")
    main_url = reverse_lazy("reviews:review_job_detail_timeline_tab_view")
    owner_filtration = False
    save_to_list_option = False
    list_column_visibility = False
    bulk_select_option = False
    bulk_export_option = False
    bulk_update_option = False
    bulk_delete_enabled = False
    filterset_class = None
    enable_sorting = False
    columns = [
        "reviewer",
        "get_field_label",
        "get_kind_display",
        "get_timeline_comment",
        "decided_at",
    ]

    def get_queryset(self):
        job = _load_job_or_404(self.request, self.request.GET.get("pk"))
        # Read-only: the timeline is the ledger itself, nothing is rebuilt here.
        return timeline_queryset(job, super().get_queryset()).order_by(
            "-decided_at", "-id"
        )


class ReviewJobEditFieldView(LoginRequiredMixin, TemplateView):
    """Small modal where the record owner corrects a rejected field and resubmits it."""

    template_name = "reviews/review_job_edit_field_modal.html"

    def _get_job(self):
        job = get_object_or_404(
            ReviewJob.all_objects.select_related("reviews"), pk=self.kwargs["pk"]
        )
        record = safe_content_object(job)
        if not can_resubmit_review_field(self.request.user, job, record):
            raise HttpNotFound(_("You do not have access to this review job."))
        return job, record

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        job, record = self._get_job()
        field_key = (self.request.GET.get("field") or "").strip()
        snapshot = job.review_fields_snapshot or {}
        if field_key not in snapshot:
            raise HttpNotFound(_("This field is not part of the review."))
        siblings = _get_sibling_jobs(job)
        context.update(
            {
                "job": job,
                "field_key": field_key,
                "field_label": field_label(record, field_key),
                "field_value": snapshot.get(field_key) or "",
                "rejection_comment": _aggregate_field_comment(field_key, siblings),
            }
        )
        return context

    def post(self, request, *args, **kwargs):
        """Save the corrected value and send the field back to the approvers."""
        job, record = self._get_job()
        field_key = (request.POST.get("field_key") or "").strip()
        new_value = request.POST.get("field_value", "")
        outcome, error = resubmit_rejected_field(request, job, field_key, new_value)
        if outcome == "ok":
            messages.success(
                request,
                _("%(field)s was resubmitted for review.")
                % {"field": field_label(record, field_key)},
            )
        elif outcome == "error":
            messages.error(request, _(error))
        elif outcome == "not_rejected":
            messages.warning(request, _("Only rejected fields can be resubmitted."))
        else:
            messages.error(request, _("This field could not be found."))
        page_url = reverse("reviews:review_job_page_view", kwargs={"pk": job.pk})
        return ScriptResponse(
            close=True,
            extra=f"htmx.ajax('GET', '{page_url}', {{target:'#mainContent', swap:'outerHTML'}});",
        )
