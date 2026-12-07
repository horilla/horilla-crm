"""Views for managing dashboard actions like toggling default/favorite status, creating, and deleting dashboards."""

# Standard library imports
import logging

# Third-party imports (Django)
from django.contrib import messages

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.generics.views import (
    HorillaSingleDeleteView,
    HorillaSingleFormView,
)
from horilla.contrib.utils.middlewares import get_active_company
from horilla.shortcuts import get_object_or_404, render
from horilla.urls import reverse_lazy
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required_or_denied,
)
from horilla.utils.functional import cached_property
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import View
from horilla.web import HttpResponse, HxTriggerResponse, ScriptResponse

# Local imports
from ..forms import DashboardForm
from ..models import Dashboard, DefaultHomeLayoutOrder
from ..utils import user_can_change_dashboard

logger = logging.getLogger(__name__)

SHOW_MESSAGES_SCRIPT = "<script>$('#reloadMessagesButton').click();</script>"


@method_decorator(htmx_required, name="dispatch")
class DashboardDefaultToggleView(LoginRequiredMixin, View):
    """Toggle default dashboard for the current user via HTMX"""

    def post(self, request, *args, **kwargs):
        """Toggle `is_default` and swap only this row's switch."""
        try:
            dashboard = Dashboard.objects.get(pk=kwargs["pk"])
        except Dashboard.DoesNotExist:
            messages.error(request, _("This dashboard no longer exists."))
            return ScriptResponse(reload=True)
        if user_can_change_dashboard(request.user, dashboard):
            # Dashboard.save() already clears any other default dashboard.
            dashboard.is_default = not dashboard.is_default
            dashboard.save()
            if dashboard.is_default:
                messages.success(
                    request, _("%(name)s set as default.") % {"name": dashboard.name}
                )
            else:
                messages.success(
                    request,
                    _("%(name)s removed from default.") % {"name": dashboard.name},
                )
        else:
            messages.error(
                request, _("You don't have permission to change this dashboard.")
            )
        # Swap only this row's switch instead of reloading the table.
        return HttpResponse(f"{dashboard.is_default_col()}{SHOW_MESSAGES_SCRIPT}")

    def get(self, request, *args, **kwargs):
        """Handle GET request to return the 403 page for non-POST requests."""
        return render(request, "403.html")


@method_decorator(htmx_required, name="dispatch")
class DashboardFavoriteToggleView(LoginRequiredMixin, View):
    """Toggle favorite status of a dashboard for the logged-in user."""

    def post(self, request, *args, **kwargs):
        """Handle POST requests to toggle favorite status of a dashboard folder."""
        try:
            dashboard = Dashboard.objects.get(pk=kwargs["pk"])
        except Dashboard.DoesNotExist:
            messages.error(request, _("This dashboard no longer exists."))
            return ScriptResponse(reload=True)

        user = request.user
        if not user_can_change_dashboard(user, dashboard):
            messages.error(
                request, _("You don't have permission to change this dashboard.")
            )
            return ScriptResponse(reload=True)
        if user in dashboard.favourited_by.all():
            dashboard.favourited_by.remove(user)
        else:
            dashboard.favourited_by.add(user)
        # The star is toggled in the browser; no need to reload the table.
        return HttpResponse("")

    def get(self, request, *args, **kwargs):
        """Handle GET request to return 403 error for non-POST requests."""
        return render(request, "403.html")


@method_decorator(htmx_required, name="dispatch")
class DashboardCreateFormView(LoginRequiredMixin, HorillaSingleFormView):
    """View to handle creation and updating of dashboard."""

    model = Dashboard
    form_class = DashboardForm
    modal_height = False
    full_width_fields = ["name", "description", "folder", "dashboard_owner"]
    hidden_fields = ["dashboard_owner"]
    save_and_new = False

    @cached_property
    def form_url(self):
        """Determine the form URL based on whether it's a create or update operation."""
        pk = self.kwargs.get("pk") or self.request.GET.get("id")
        if pk:
            return reverse_lazy("dashboard:dashboard_update", kwargs={"pk": pk})
        return reverse_lazy("dashboard:dashboard_create")

    def get_initial(self):
        """Set initial company and dashboard_owner; merge GET params into initial."""
        initial = super().get_initial()

        company = get_active_company()
        initial["company"] = company
        initial["dashboard_owner"] = self.request.user

        initial.update(self.request.GET.dict())
        return initial


@method_decorator(htmx_required, name="dispatch")
class DashboardDeleteView(LoginRequiredMixin, HorillaSingleDeleteView):
    """View to handle deletion of dashboard."""

    model = Dashboard

    def get_post_delete_response(self):
        """Return HTMX trigger script to reload after delete."""
        return HxTriggerResponse()


@method_decorator(
    permission_required_or_denied(
        ["dashboard.change_dashboard", "dashboard.change_own_dashboard"]
    ),
    name="dispatch",
)
class ResetDashboardLayoutOrderView(LoginRequiredMixin, View):
    """Remove the current user's saved layout order for this dashboard so default order is used."""

    def post(self, request, *args, **kwargs):
        """Delete user's layout order for the given dashboard; the message shows after reload."""
        dashboard_id = kwargs.get("dashboard_id")
        dashboard = Dashboard.objects.filter(id=dashboard_id).first()
        if dashboard is None:
            messages.error(
                request,
                _("%(model)s matching query does not exist.")
                % {"model": Dashboard._meta.verbose_name},
            )
            return ScriptResponse(reload=True)
        try:
            DefaultHomeLayoutOrder.objects.filter(
                user=request.user, dashboard=dashboard
            ).delete()
            messages.success(request, _("Dashboard layout reset to default order."))
        except Exception:
            logger.exception("Could not reset the layout of dashboard %s", dashboard_id)
            messages.error(request, _("Could not reset the dashboard layout."))
        return ScriptResponse(reload=True)
