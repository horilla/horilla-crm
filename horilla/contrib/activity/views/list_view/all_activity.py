"""
AllActivityListView and ActivityStatusUpdateView.
"""

# Standard library imports
from urllib.parse import urlencode

# Third-party imports (Django)
from django.contrib import messages

from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.generics.views import HorillaListView

# First-party imports (Horilla)
from horilla.urls import reverse_lazy
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required_or_denied,
)
from horilla.utils.functional import cached_property  # type: ignore
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import View
from horilla.web import HttpResponse, ScriptResponse

from ...filters import ActivityFilter
from ...methods import hide_unless_can_change_activity, hide_unless_can_delete_activity

# Local imports (Horilla)
from ...models import Activity


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(
        ["activity.view_activity", "activity.view_own_activity"]
    ),
    name="dispatch",
)
class AllActivityListView(LoginRequiredMixin, HorillaListView):
    """Activity List view."""

    model = Activity
    view_id = "activity-list"
    filterset_class = ActivityFilter
    search_url = reverse_lazy("activity:activity_list_view")
    main_url = reverse_lazy("activity:activity_view")
    bulk_update_fields = ["status"]
    header_attrs = [
        {"subject": {"style": "width: 300px;"}},
    ]

    @cached_property
    def no_record_add_button(self):
        """
        Get the configuration for the "Add" button when no record exist.
        """
        if self.request.user.has_perm(
            "activity.add_activity"
        ) or self.request.user.has_perm("activity.add_own_activity"):
            return {
                "url": f"""{reverse_lazy("activity:activity_create_form")}?new=true""",
            }
        return None

    @cached_property
    def col_attrs(self):
        """Return col_attrs with HTMX attrs for navigating to the activity detail."""
        query_params = {}
        if "section" in self.request.GET:
            query_params["section"] = self.request.GET.get("section")
        query_string = urlencode(query_params)
        attrs = {
            "hx-get": f"{{get_detail_url}}?{query_string}",
            "hx-target": "#mainContent",
            "hx-swap": "outerHTML",
            "hx-push-url": "true",
            "hx-select": "#mainContent",
            "permission": "activity.view_activity",
            "own_permission": "activity.view_own_activity",
            "owner_field": ["owner", "assigned_to"],
        }
        return [{"subject": {**attrs}}]

    columns = [
        "subject",
        "activity_type",
        (_("Related To"), "related_object_col"),
        ("status", "status_col"),
    ]

    actions = [
        {
            "action": "Edit",
            "src": "assets/icons/edit.svg",
            "img_class": "w-4 h-4",
            # The activity's own permission, or the record it is listed on.
            "disabled_if": hide_unless_can_change_activity,
            "attrs": """
                        hx-get="{get_activity_edit_url}?new=true"
                        hx-target="#modalBox"
                        hx-swap="innerHTML"
                        onclick="openModal()"
                        """,
        },
        {
            "action": _("Duplicate"),
            "src": "assets/icons/duplicate.svg",
            "img_class": "w-4 h-4",
            "permission": "activity.add_activity",
            "attrs": """
                            hx-get="{get_activity_edit_url}?duplicate=true"
                            hx-target="#modalBox"
                            hx-swap="innerHTML"
                            onclick="openModal()"
                            """,
        },
        {
            "action": "Delete",
            "src": "assets/icons/a4.svg",
            "img_class": "w-4 h-4",
            "disabled_if": hide_unless_can_delete_activity,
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


@method_decorator(htmx_required, name="dispatch")
class ActivityStatusUpdateView(LoginRequiredMixin, View):
    """
    Inline status update view for activities.
    Handles HTMX POST requests from the status select dropdown in the list view.
    """

    def post(self, request, *args, **kwargs):
        """Update the activity status inline and return an appropriate response."""
        status = request.POST.get("status")
        valid_statuses = [choice[0] for choice in Activity.STATUS_CHOICES]
        if status not in valid_statuses:
            messages.error(request, _("Invalid status."))
            return HttpResponse(status=400)

        try:
            activity = Activity.objects.get(pk=kwargs["pk"])
        except Activity.DoesNotExist:
            messages.error(request, _("Activity not found."))
            return HttpResponse(status=404)

        from horilla.contrib.generics.history import is_record_locked

        from ...methods import can_change_activity

        if not can_change_activity(request.user, activity):
            # Hand back the cell as it is (read-only for this user) so the
            # dropdown snaps back instead of staying on the refused value.
            messages.error(
                request, _("You don't have permission to change this activity.")
            )
            script = ScriptResponse(msgs=True).content.decode()
            return HttpResponse(f"{activity.status_col()}{script}")

        if is_record_locked(activity.related_object):
            messages.error(request, _("This record is read-only."))
            return HttpResponse(status=403)

        labels = dict(Activity.STATUS_CHOICES)
        old_label = labels.get(activity.status, activity.status)
        activity.status = status
        activity.save(update_fields=["status"])
        messages.success(
            request,
            _("Status changed from %(old)s to %(new)s.")
            % {"old": old_label, "new": labels.get(status, status)},
        )

        # Return only the refreshed status cell (the form swaps itself via
        # outerHTML) plus a script that shows the message; no table reload.
        script = ScriptResponse(msgs=True).content.decode()
        return HttpResponse(f"{activity.status_col()}{script}")
