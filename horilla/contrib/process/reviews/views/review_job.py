"""Views for Review Process job view ."""

# Third-party imports (Django)
# Standard library imports
from functools import cached_property
from urllib.parse import urlencode

from django.contrib import messages

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.generics.views import (
    HorillaListView,
    HorillaNavView,
    HorillaSingleDeleteView,
    HorillaTabView,
    HorillaView,
)
from horilla.contrib.notifications.methods import create_notification
from horilla.db import models as db_models
from horilla.db.models import Exists, OuterRef, Q
from horilla.shortcuts import get_object_or_404, render
from horilla.urls import reverse, reverse_lazy
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required_or_denied,
)
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import TemplateView
from horilla.web import Http404, HttpResponse, ScriptResponse

# Local imports
from .. import ledger
from ..filters import ReviewJobFilter
from ..models import ReviewJob
from ..views.helper import (
    _aggregate_field_status,
    _check_and_complete_all_jobs,
    _get_record_owner_users,
    _get_sibling_jobs,
    _is_record_owned_by_user,
    can_change_review_job,
    can_resubmit_review_field,
    can_view_review_job,
    display_snapshot_value,
    owned_record_jobs_filter,
    resubmit_rejected_field,
    user_has_review_job_own_perm,
    user_has_review_job_perm,
    viewer_field_decision,
)


def review_page_col_attrs(request):
    """
    Make the first column of a review job list open the full-page detail view
    (same HTMX pattern as the approval jobs list).
    """
    query_params = {}
    if "section" in request.GET:
        query_params["section"] = request.GET.get("section")
    query_string = urlencode(query_params)
    hx_get = "{get_page_url}"
    if query_string:
        hx_get = f"{{get_page_url}}?{query_string}"
    return [
        {
            "reviews": {
                "style": "cursor:pointer",
                "class": "hover:text-primary-600",
                "hx-get": hx_get,
                "hx-target": "#mainContent",
                "hx-select": "#mainContent",
                "hx-swap": "outerHTML",
                "hx-push-url": "true",
            }
        }
    ]


class ReviewJobView(LoginRequiredMixin, HorillaView):
    """Main page for logged-in user's review jobs and review history."""

    template_name = "reviews/review_job_view.html"
    nav_url = reverse_lazy("reviews:review_job_navbar_view")
    list_url = reverse_lazy("reviews:review_jobs_tab_view")


@method_decorator(htmx_required, name="dispatch")
class ReviewJobNavbar(LoginRequiredMixin, HorillaNavView):
    """Navbar for review jobs."""

    nav_title = _("My Review Jobs")
    search_url = reverse_lazy("reviews:review_job_list_view")
    main_url = reverse_lazy("reviews:review_job_view")
    filterset_class = ReviewJobFilter
    all_view_types = False
    recently_viewed_option = False
    filter_option = False
    one_view_only = True
    reload_option = False
    border_enabled = False


@method_decorator(htmx_required, name="dispatch")
class ReviewJobsTabView(LoginRequiredMixin, HorillaTabView):
    """Top tabs for review jobs and review history."""

    view_id = "review-jobs-tab-view"

    def setup(self, request, *args, **kwargs):
        """Configure review jobs and history tabs."""
        super().setup(request, *args, **kwargs)
        self.tabs = [
            {
                "title": _("Review Jobs"),
                "url": reverse_lazy("reviews:review_job_list_view"),
                "target": "tab-review-jobs-content",
                "id": "review-jobs",
            },
            {
                "title": _("Review History"),
                "url": reverse_lazy("reviews:review_history_list_view"),
                "target": "tab-review-history-content",
                "id": "review-history",
            },
        ]


def scope_to_assigned_or_owned(queryset, user):
    """
    Jobs assigned to ``user``, plus (with ``view_own``) the jobs of the records
    they own.

    A record has one job per approver, so an owner would otherwise see the same
    review once for every approver (the "0/86 approved" rows). Each review of an
    owned record is listed once, and not at all when ``user`` is one of its
    approvers: they already have their own row.
    """
    assigned = Q(assigned_to=user)
    if not user_has_review_job_own_perm(user):
        return queryset.filter(assigned)
    owned = queryset.exclude(assigned_to=user).filter(
        owned_record_jobs_filter(user, queryset)
    )
    same_review = queryset.order_by().filter(
        reviews_id=OuterRef("reviews_id"),
        review_rule_id=OuterRef("review_rule_id"),
        content_type_id=OuterRef("content_type_id"),
        object_id=OuterRef("object_id"),
    )
    owned = owned.filter(
        ~Exists(same_review.filter(pk__lt=OuterRef("pk")))
        & ~Exists(same_review.filter(assigned_to=user))
    )
    return queryset.filter(assigned | Q(pk__in=owned.values("pk")))


@method_decorator(htmx_required, name="dispatch")
class ReviewJobListView(LoginRequiredMixin, HorillaListView):
    """List of review jobs assigned to current user."""

    model = ReviewJob
    view_id = "review-job-list"
    search_url = reverse_lazy("reviews:review_job_list_view")
    main_url = reverse_lazy("reviews:review_job_view")
    filterset_class = ReviewJobFilter
    save_to_list_option = False
    list_column_visibility = False
    bulk_select_option = True
    enable_sorting = False
    columns = ["reviews", "record", "status", "approvers"]

    def get_queryset(self):
        user = self.request.user
        can_see_all = user_has_review_job_perm(user)
        # Users with the Review Job view/change permission see every pending job
        # of the active company; everyone else only sees the jobs assigned to them.
        manager = ReviewJob.objects if can_see_all else ReviewJob.all_objects
        queryset = manager.filter(is_active=True, status=ReviewJob.STATUS_PENDING)
        if not can_see_all:
            queryset = scope_to_assigned_or_owned(queryset, user)
        queryset = queryset.select_related("reviews", "content_type").order_by(
            "-created_at", "-id"
        )
        if self.filterset_class:
            self.filterset = self.filterset_class(
                self.request.GET, queryset=queryset, request=self.request
            )
            queryset = self.filterset.filter_queryset(queryset)
        return queryset

    @cached_property
    def col_attrs(self):
        """Clickable first column opening the full-page detail view."""
        return review_page_col_attrs(self.request)

    actions = [
        {
            "action": _("Review"),
            "src": "assets/icons/review-action.svg",
            "img_class": "w-4 h-4",
            "attrs": """
                        hx-get="{get_review_url}"
                        hx-target="#modalBox"
                        hx-swap="innerHTML"
                        onclick="openModal()"
                        """,
        },
    ]


@method_decorator(htmx_required, name="dispatch")
class ReviewHistoryListView(LoginRequiredMixin, HorillaListView):
    """List of completed (approved) review jobs."""

    model = ReviewJob
    view_id = "review-history-list"
    search_url = reverse_lazy("reviews:review_history_list_view")
    main_url = reverse_lazy("reviews:review_job_view")
    filterset_class = ReviewJobFilter
    save_to_list_option = False
    list_column_visibility = False
    bulk_select_option = True
    table_height_as_class = "h-[400px]"
    bulk_update_option = False
    enable_sorting = False
    columns = [
        "reviews",
        "record",
        "status",
        (_("Approvers"), "approvers_all"),
        "reviewed_by",
        "reviewed_at",
    ]
    actions = [
        {
            "action": _("Delete"),
            "src": "assets/icons/a4.svg",
            "img_class": "w-4 h-4",
            "permission": "reviews.delete_reviewjob",
            "attrs": """
                        hx-post="{get_delete_url}"
                        hx-target="#deleteModeBox"
                        hx-swap="innerHTML"
                        hx-trigger="click"
                        hx-vals='{{"check_dependencies": "true"}}'
                        onclick="openDeleteModeModal()"
                     """,
        },
    ]

    def get_queryset(self):
        user = self.request.user
        can_see_all = user_has_review_job_perm(user)
        manager = ReviewJob.objects if can_see_all else ReviewJob.all_objects
        queryset = manager.filter(is_active=True, status=ReviewJob.STATUS_APPROVED)
        if can_see_all:
            # Every approver has an approved job for the same review; list it once.
            earlier_sibling = ReviewJob.all_objects.filter(
                pk__lt=OuterRef("pk"),
                reviews_id=OuterRef("reviews_id"),
                review_rule_id=OuterRef("review_rule_id"),
                content_type_id=OuterRef("content_type_id"),
                object_id=OuterRef("object_id"),
                is_active=True,
                status=ReviewJob.STATUS_APPROVED,
            )
            queryset = queryset.filter(~Exists(earlier_sibling))
        else:
            queryset = scope_to_assigned_or_owned(queryset, user)
        queryset = queryset.select_related(
            "reviews", "content_type", "reviewed_by"
        ).order_by("-reviewed_at", "-id")
        if self.filterset_class:
            self.filterset = self.filterset_class(
                self.request.GET, queryset=queryset, request=self.request
            )
            queryset = self.filterset.filter_queryset(queryset)
        return queryset

    @cached_property
    def col_attrs(self):
        """Clickable first column opening the (read-only) detail view."""
        return review_page_col_attrs(self.request)


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied("reviews.delete_reviewjob", modal=True),
    name="dispatch",
)
class ReviewHistoryDeleteView(LoginRequiredMixin, HorillaSingleDeleteView):
    """Delete a finished review from the history."""

    model = ReviewJob

    def get_post_delete_response(self):
        return ScriptResponse(reload=True)


@method_decorator(htmx_required, name="dispatch")
class ReviewJobDetailView(LoginRequiredMixin, TemplateView):
    """Approve or reject a review job in modal."""

    template_name = "reviews/review_job_modal.html"

    def _field_label(self, record, field_name):
        label = str(field_name).replace("_", " ").title()
        if record is not None:
            try:
                model_field = record._meta.get_field(field_name)
                verbose = getattr(model_field, "verbose_name", None)
                if verbose:
                    label = str(verbose).title()
            except Exception:
                pass
        return label

    def _notify(self, users, message, sender=None, instance=None):
        for user in users:
            if not getattr(user, "pk", None):
                continue
            create_notification(
                user=user,
                message=message,
                sender=sender,
                instance=instance,
            )

    def _can_view_job(self, job):
        user_id = getattr(self.request.user, "id", None)
        if not user_id:
            return False
        if can_view_review_job(self.request.user, job):
            return True
        record = getattr(job, "content_object", None)
        return _is_record_owned_by_user(record, self.request.user)

    def _build_record_details(self, record):
        """Build a compact, model-agnostic details list for the linked record."""
        if not record:
            return []

        details = []
        record_name = str(record).strip()

        skip_fields = {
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

        def _append_field(field):
            if len(details) >= 5:
                return
            field_name = getattr(field, "name", "")
            if not field_name or field_name in skip_fields:
                return
            display_getter = getattr(record, f"get_{field_name}_display", None)
            if callable(display_getter):
                value = display_getter()
            else:
                value = getattr(record, field_name, None)
                if isinstance(field, db_models.ForeignKey):
                    value = str(value) if value else None

            if value in (None, "", record_name):
                return

            label = getattr(field, "verbose_name", None) or field_name.replace("_", " ")
            details.append((str(label).title(), value))

        model_fields = list(record._meta.fields)

        # Prioritize identity-like fields first in a model-agnostic way.
        priority_keywords = ("name", "title", "subject", "code", "number", "reference")
        priority_fields = [
            f
            for f in model_fields
            if any(k in getattr(f, "name", "").lower() for k in priority_keywords)
        ]

        added_names = set()
        for field in priority_fields:
            _append_field(field)
            added_names.add(getattr(field, "name", ""))

        for field in model_fields:
            if getattr(field, "name", "") in added_names:
                continue
            _append_field(field)
            if len(details) >= 5:  # keep modal concise
                break

        return details

    def _build_field_values(self, job, record, sibling_jobs):
        """
        Return field rows with verbose label and AGGREGATED per-field review status.

        The status shown to the user is the aggregate across all approvers:
          - "approved"  → every approver approved this field
          - "rejected"  → at least one approver rejected this field
          - ""          → pending / not yet reviewed by everyone

        The comment shown is a combined string of all reviewers' comments.

        `can_inline_edit` is still scoped to the job owned by the record owner,
        and only shown when the aggregate status is "rejected".
        """
        snapshot = job.review_fields_snapshot or {}
        is_owner = can_resubmit_review_field(self.request.user, job, record)
        rows = []
        for field_name, field_value in snapshot.items():
            label = self._field_label(record, field_name)
            agg_status = _aggregate_field_status(field_name, sibling_jobs)
            shown_status = viewer_field_decision(
                field_name, sibling_jobs, self.request.user
            )
            rows.append(
                {
                    "key": field_name,
                    "label": label,
                    "value": display_snapshot_value(record, field_name, field_value),
                    "status": shown_status,
                    "can_inline_edit": (
                        agg_status == ReviewJob.STATUS_REJECTED
                        and is_owner
                        and job.status == ReviewJob.STATUS_PENDING
                    ),
                }
            )
        return rows

    def _build_modal_context(self, job):
        record = job.content_object
        sibling_jobs = _get_sibling_jobs(job)
        snapshot = job.review_fields_snapshot or {}

        # Approvers and users with the Review Job change permission can decide.
        # A record owner (or view-only user) opening the modal cannot.
        can_decide = can_change_review_job(self.request.user, job)

        # For the approver's modal, also surface how many parallel approvers exist.
        # "done" means this approver has personally approved ALL their assigned fields,
        # regardless of whether the overall job status has been flipped yet.
        total_approvers = len(sibling_jobs)
        snapshot_keys = list(snapshot.keys())

        def _approver_finished_all(sibling):
            """True if this approver has approved every field in their own job."""
            if sibling.status == ReviewJob.STATUS_APPROVED:
                return True
            if not snapshot_keys:
                return False
            return all(
                ledger.current_status(sibling, k) == ReviewJob.STATUS_APPROVED
                for k in snapshot_keys
            )

        approvers_done = sum(1 for s in sibling_jobs if _approver_finished_all(s))

        return {
            "job": job,
            "can_decide": can_decide,
            "field_values": self._build_field_values(job, record, sibling_jobs),
            "record_details": self._build_record_details(record),
            "total_approvers": total_approvers,
            "approvers_done": approvers_done,
        }

    def get(self, request, *args, **kwargs):
        """Override get to handle missing/uninstalled content-type model gracefully."""
        try:
            return super().get(request, *args, **kwargs)
        except Exception:
            messages.error(
                request,
                _("The module for this review record is no longer available."),
            )
            return ScriptResponse(
                reload=True,
                close=True,
                msgs=True,
            )

    def get_context_data(self, **kwargs):
        """Build context with the review job details and approval status."""
        context = super().get_context_data(**kwargs)
        job = get_object_or_404(
            ReviewJob.all_objects.select_related("reviews"),
            pk=self.kwargs["pk"],
        )
        if not self._can_view_job(job):
            raise Http404
        context.update(self._build_modal_context(job))
        return context

    def post(self, request, *args, **kwargs):
        """
        post is only used for inline editing of rejected fields by the record owner
        """
        job = get_object_or_404(ReviewJob.all_objects, pk=self.kwargs["pk"])
        record = getattr(job, "content_object", None)

        action = (request.POST.get("action") or "").strip().lower()
        if action == "edit_rejected_field":
            if not can_resubmit_review_field(request.user, job, record):
                return render(request, "403.html", {"modal": True})
            field_key = (request.POST.get("field_key") or "").strip()
            new_value = request.POST.get("field_value", "")

            outcome, error = resubmit_rejected_field(request, job, field_key, new_value)
            if outcome == "missing":
                return render(request, "404.html", status=404)
            if outcome == "error":
                messages.error(request, _(error))
                return ScriptResponse(reload=True)
            # "not_rejected" leaves the field untouched; either way show the modal again.
            return render(request, self.template_name, self._build_modal_context(job))

        if not can_change_review_job(request.user, job):
            return render(request, "403.html", {"modal": True})
        return render(request, self.template_name, self._build_modal_context(job))


@method_decorator(htmx_required, name="dispatch")
class ReviewJobFieldReviewView(LoginRequiredMixin, TemplateView):
    """Field-level review modal for a single field in a review job."""

    template_name = "reviews/review_job_field_modal.html"

    def _field_label(self, record, field_key):
        label = str(field_key).replace("_", " ").title()
        if record is not None:
            try:
                model_field = record._meta.get_field(field_key)
                verbose = getattr(model_field, "verbose_name", None)
                if verbose:
                    label = str(verbose).title()
            except Exception:
                pass
        return label

    def _notify(self, users, message, sender=None, instance=None):
        for user in users:
            if not getattr(user, "pk", None):
                continue
            create_notification(
                user=user,
                message=message,
                sender=sender,
                instance=instance,
            )

    def _get_job(self):
        return get_object_or_404(ReviewJob.all_objects, pk=self.kwargs["pk"])

    def _build_field_context(self, job, field_key):
        snapshot = job.review_fields_snapshot or {}
        if field_key not in snapshot:
            raise Http404
        record = job.content_object
        label = self._field_label(record, field_key)

        # Show THIS approver's own decision in the field modal (not the aggregate),
        # so they can see what they personally chose and change it if needed.
        current = ledger.current_decision(job, field_key)

        # Also compute aggregate so we can show a hint if another approver already rejected.
        sibling_jobs = _get_sibling_jobs(job)
        agg_status = _aggregate_field_status(field_key, sibling_jobs)

        return {
            "job": job,
            "field_key": field_key,
            "field_label": label,
            "field_value": display_snapshot_value(
                record, field_key, snapshot.get(field_key)
            ),
            "field_status": current.kind if current else "",
            "field_comment": current.comment if current else "",
            "agg_status": agg_status,
            "total_approvers": len(sibling_jobs),
        }

    def get_context_data(self, **kwargs):
        """
        fucntion is only used for showing the field review modal for approvers
        """
        context = super().get_context_data(**kwargs)
        job = self._get_job()
        if not can_change_review_job(self.request.user, job):
            raise Http404
        field_key = (self.request.GET.get("field") or "").strip()
        context.update(self._build_field_context(job, field_key))
        # "page" when opened from the full-page detail view (reload that page after saving).
        context["source"] = (self.request.GET.get("source") or "").strip()
        return context

    @staticmethod
    def _page_reload_response(job):
        """Close the field modal and reload the full-page detail view in place."""
        url = reverse("reviews:review_job_page_view", kwargs={"pk": job.pk})
        return ScriptResponse(
            extra=[
                "closeDetailModal();",
                f"htmx.ajax('GET', '{url}', {{target:'#mainContent', swap:'outerHTML'}});",
            ],
        )

    def post(self, request, *args, **kwargs):
        """Handle approve/reject decision for a single field in this review job."""
        job = self._get_job()
        if not can_change_review_job(request.user, job):
            return render(request, "403.html", {"modal": True})
        field_key = (request.POST.get("field_key") or "").strip()
        decision = (request.POST.get("field_decision") or "").strip().lower()

        if decision not in (ReviewJob.STATUS_APPROVED, ReviewJob.STATUS_REJECTED):
            messages.error(request, _("Invalid decision."))
            return ScriptResponse(reload=True, msgs=True)

        if field_key not in (job.review_fields_snapshot or {}):
            return render(request, "404.html", status=404)

        # Save THIS approver's decision on their own job.
        ledger.record_decision(
            job,
            field_key,
            decision,
            request.POST.get("field_comment", "").strip(),
            request.user,
        )
        from_page = (request.POST.get("source") or "").strip() == "page"

        # Check if THIS approver has now approved ALL their fields.
        snapshot_keys = list((job.review_fields_snapshot or {}).keys())
        this_approver_all_approved = snapshot_keys and all(
            ledger.current_status(job, k) == ReviewJob.STATUS_APPROVED
            for k in snapshot_keys
        )

        record = job.content_object
        owners = _get_record_owner_users(record)
        label = self._field_label(record, field_key)

        # Send per-field notifications.
        if decision == ReviewJob.STATUS_APPROVED and job.reviews.notify_on_approval:
            self._notify(
                owners,
                _(
                    "%(field)s was approved in %(process)s by %(approver)s. Comment: %(comment)s"
                )
                % {
                    "field": label,
                    "process": str(job.reviews),
                    "approver": str(request.user),
                    "comment": request.POST.get("field_comment", "").strip() or "-",
                },
                sender=request.user,
                instance=record,
            )
        if decision == ReviewJob.STATUS_REJECTED and job.reviews.notify_on_rejection:
            self._notify(
                owners,
                _(
                    "%(field)s was rejected in %(process)s by %(approver)s. Reason: %(comment)s"
                )
                % {
                    "field": label,
                    "process": str(job.reviews),
                    "approver": str(request.user),
                    "comment": request.POST.get("field_comment", "").strip() or "-",
                },
                sender=request.user,
                instance=record,
            )

        # Only attempt global completion if this approver just finished all their fields.
        all_jobs_completed = False
        if this_approver_all_approved:
            all_jobs_completed = _check_and_complete_all_jobs(
                job, request.user, request
            )

        if all_jobs_completed:
            messages.success(
                request,
                _(
                    "All approvers have approved all review fields. Review completed successfully."
                ),
            )
            if from_page:
                return self._page_reload_response(job)
            return ScriptResponse(
                extra="closeDetailModal();",
                close=True,
                reload=True,
                msgs=True,
            )

        # If this approver finished all their fields but others haven't yet,
        # show a friendly message and close the field modal.
        if this_approver_all_approved:
            messages.info(
                request,
                _(
                    "You have approved all fields. Waiting for other approvers to complete their review."
                ),
            )
            if from_page:
                return self._page_reload_response(job)
            detail_url = reverse(
                "reviews:review_job_detail_view",
                kwargs={"pk": job.pk},
            )
            return HttpResponse(
                "<script>"
                "closeDetailModal();"
                f"htmx.ajax('GET', '{detail_url}', {{target:'#modalBox', swap:'innerHTML'}});"
                "$('#reloadMessagesButton').click();"
                "</script>"
            )

        if from_page:
            return self._page_reload_response(job)
        detail_url = reverse(
            "reviews:review_job_detail_view",
            kwargs={"pk": job.pk},
        )
        return HttpResponse(
            "<script>"
            "closeDetailModal();"
            f"htmx.ajax('GET', '{detail_url}', {{target:'#modalBox', swap:'innerHTML'}});"
            "</script>"
        )
