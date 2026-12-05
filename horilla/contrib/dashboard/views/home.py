"""Views for managing the home page dashboard, including rendering default/dynamic dashboards and saving layout order."""

# Standard library imports
import json
import logging

# Third-party imports (Django)
from django.contrib import messages

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.utils.middlewares import get_active_company
from horilla.shortcuts import redirect
from horilla.utils.date_ranges import get_date_range_choices
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import TemplateView, View
from horilla.web import JsonResponse

from ..get_started import get_onboarding_context

# Local imports
from ..models import Dashboard, DefaultHomeLayoutOrder
from ..scopes import (
    SCOPE_ADMIN,
    SCOPE_ICONS,
    SCOPE_LABELS,
    get_dashboard_scopes,
    get_scope_choices,
    resolve_dashboard_scope,
)
from ..utils import (
    DefaultDashboardGenerator,
    get_date_range_context,
    validate_date_range_request,
)
from ..views import DashboardDetailView

logger = logging.getLogger(__name__)


def _get_default_home_previous_order(user, scope):
    """Return the user's last saved layout of one home dashboard, or None if none saved."""

    layout = DefaultHomeLayoutOrder.objects.filter(
        user=user, dashboard__isnull=True, scope=scope
    ).first()
    if layout and isinstance(layout.order, dict):
        return layout.order
    return None


def _card_groups_layout(card_groups):
    """``{"kpis": [component key, ...], "cards": [...]}`` of the built card groups."""
    return {
        group["id"]: [card["key"] for card in group["cards"]] for group in card_groups
    }


def _apply_saved_order(card_groups, saved):
    """Put each card group's cards in the user's saved order; unknown keys are ignored, new ones go last."""
    for group in card_groups:
        wanted = saved.get(group["id"])
        if isinstance(wanted, list):
            position = {key: i for i, key in enumerate(wanted)}
            group["cards"].sort(key=lambda c: position.get(c["key"], len(position)))
    return card_groups


def _get_default_home_layout(user, scope, date_range=None):
    """The default order of one home dashboard, as ``_card_groups_layout`` gives it."""

    generator = DefaultDashboardGenerator(
        user, get_active_company(), date_range=date_range, scope=scope
    )
    return _card_groups_layout(generator.build_home_card_groups())


class HomePageView(LoginRequiredMixin, TemplateView):
    """View to render the home page, showing default or dynamic dashboard."""

    template_name = "home/home.html"

    def get(self, request, *args, **kwargs):
        """Validate date range, then render default or dynamic dashboard as home."""
        redirect_url = validate_date_range_request(request)
        if redirect_url:
            return redirect(redirect_url)

        try:
            default_dashboard = Dashboard.get_default_dashboard(request.user)

            if default_dashboard:
                return self.render_dashboard_as_home(request, default_dashboard)
        except ImportError:
            logger.warning("Dashboard model not found")

        return self.render_dynamic_default_dashboard(request)

    def render_dashboard_as_home(self, request, dashboard):
        """Render the specified dashboard as the home page."""
        try:
            detail_view = DashboardDetailView()
            detail_view.request = request
            detail_view.object = dashboard
            detail_view.kwargs = {"pk": dashboard.pk}

            mutable_get = request.GET.copy()
            mutable_get["section"] = "home"
            mutable_get["is_home"] = "true"
            if "date_range" in request.GET:
                mutable_get["date_range"] = request.GET["date_range"]
            if "date_from" in request.GET:
                mutable_get["date_from"] = request.GET["date_from"]
            if "date_to" in request.GET:
                mutable_get["date_to"] = request.GET["date_to"]
            request.GET = mutable_get

            context = detail_view.get_context_data(object=dashboard)
            template_name = detail_view.get_template_names()[0]

            return self.render_to_response(context, template_name=template_name)
        except ImportError:
            return self.render_dynamic_default_dashboard(request)

    def render_dynamic_default_dashboard(self, _request):
        """Render a dynamic default dashboard on the home page."""
        context = self.get_dynamic_default_context()
        return self.render_to_response(context, template_name="home/home.html")

    def get_dynamic_default_context(self):
        """Generate context data for a dynamic default dashboard."""
        context = super().get_context_data()

        date_range, date_from, date_to, date_range_base_url = get_date_range_context(
            self.request
        )

        scopes = get_dashboard_scopes(self.request.user)
        scope, denied = resolve_dashboard_scope(self.request, scopes)
        if denied:
            messages.error(self.request, _("You don't have access to that dashboard."))

        generator = DefaultDashboardGenerator(
            self.request.user,
            get_active_company(self.request),
            date_range=date_range,
            date_from=date_from,
            date_to=date_to,
            scope=scope,
        )

        card_groups = generator.build_home_card_groups()

        user_dashboards = []
        try:
            user_dashboards = Dashboard.objects.filter(
                dashboard_owner=self.request.user, is_active=True
            ).order_by("-created_at")[:5]
        except ImportError:
            pass

        user_has_custom_default_home_layout = False
        saved = _get_default_home_previous_order(self.request.user, scope)
        if saved:
            default_layout = _card_groups_layout(card_groups)
            card_groups = _apply_saved_order(card_groups, saved)
            user_has_custom_default_home_layout = (
                _card_groups_layout(card_groups) != default_layout
            )

        context.update(
            {
                "is_default_home": True,
                "is_dynamic_dashboard": True,
                "home_card_groups": card_groups,
                "has_home_content": bool(card_groups),
                "dashboard_scope": scope,
                "dashboard_scope_label": SCOPE_LABELS[scope],
                "dashboard_scope_icon": SCOPE_ICONS[scope],
                "dashboard_scope_choices": (
                    get_scope_choices(self.request, scopes, scope)
                    if len(scopes) > 1
                    else []
                ),
                "user_dashboards": user_dashboards,
                "has_dashboards": bool(user_dashboards),
                "show_create_dashboard_prompt": True,
                "available_models_count": len(generator.models),
                "date_range": date_range,
                "date_range_choices": get_date_range_choices(created=True),
                "date_range_base_url": date_range_base_url,
                "date_from": date_from,
                "date_to": date_to,
                "user_has_custom_default_home_layout": user_has_custom_default_home_layout,
            }
        )
        # The setup guide is for the superuser, on the Admin Dashboard only
        # (``build_onboarding`` itself returns nothing for anyone who is not one).
        if scope == SCOPE_ADMIN:
            context.update(get_onboarding_context(self.request))

        return context

    def render_to_response(self, context, template_name=None, **response_kwargs):
        """Render with optional override of template_name."""
        if template_name:
            self.template_name = template_name
        return super().render_to_response(context, **response_kwargs)


class SaveDefaultHomeLayoutOrderView(LoginRequiredMixin, View):
    """Save the layout of one home dashboard (admin, manager or my) for the current user."""

    def _error_response(self, request, message, previous_order):
        messages.error(request, message)
        return JsonResponse(
            {
                "success": False,
                "message": message,
                "order": previous_order,
            }
        )

    def post(self, request, *args, **kwargs):
        """Validate and save one dashboard's card order; return JSON success or error."""
        try:
            # ---- Parse request body ----
            if request.content_type and "application/json" in request.content_type:
                body = json.loads(request.body or "{}")
            else:
                body = request.POST.dict()

            scope = body.get("scope")
            if scope not in get_dashboard_scopes(request.user):
                return self._error_response(
                    request, _("You don't have access to that dashboard."), None
                )
            previous_order = _get_default_home_previous_order(request.user, scope)

            card_groups = body.get("order")
            if not isinstance(card_groups, dict) or not card_groups:
                return self._error_response(
                    request, _("The layout is missing in the request"), previous_order
                )
            if not all(
                isinstance(keys, list) and all(isinstance(key, str) for key in keys)
                for keys in card_groups.values()
            ):
                return self._error_response(
                    request, _("The layout is invalid."), previous_order
                )

            date_range = body.get("date_range") or request.GET.get("date_range")
            if date_range == "all":
                date_range = None
            default_layout = _get_default_home_layout(
                request.user, scope, date_range=date_range
            )
            # A card can be moved inside its card group, not out of it or removed.
            if set(card_groups) != set(default_layout) or any(
                sorted(card_groups[group_id]) != sorted(default_layout[group_id])
                for group_id in default_layout
            ):
                return self._error_response(
                    request,
                    _(
                        "Invalid layout: the components must match the ones on the dashboard."
                    ),
                    previous_order,
                )

            is_custom_layout = card_groups != default_layout
            if not is_custom_layout:
                DefaultHomeLayoutOrder.objects.filter(
                    user=request.user, dashboard__isnull=True, scope=scope
                ).delete()
            else:
                DefaultHomeLayoutOrder.objects.update_or_create(
                    user=request.user,
                    dashboard=None,
                    scope=scope,
                    defaults={"order": card_groups},
                )

            messages.success(request, _("Layout order saved successfully"))
            return JsonResponse(
                {
                    "success": True,
                    "message": _("Layout order saved."),
                    "is_custom": is_custom_layout,
                }
            )

        except Exception as e:
            messages.error(request, e)
            return JsonResponse({"success": False, "message": str(e)})


class ResetDefaultHomeLayoutOrderView(LoginRequiredMixin, View):
    """Remove the current user's saved layout of one home dashboard and revert to its default."""

    def post(self, request, *args, **kwargs):
        """Delete the user's layout order of one home dashboard and return a JSON response."""
        try:
            scope = request.POST.get("scope") or request.GET.get("scope")
            if scope not in get_dashboard_scopes(request.user):
                messages.error(request, _("You don't have access to that dashboard."))
                return JsonResponse(
                    {
                        "success": False,
                        "message": _("You don't have access to that dashboard."),
                    }
                )
            DefaultHomeLayoutOrder.objects.filter(
                user=request.user, dashboard__isnull=True, scope=scope
            ).delete()
            messages.success(self.request, _("Layout reset to default."))
            return JsonResponse(
                {"success": True, "message": _("Layout reset to default.")}
            )
        except Exception as e:
            messages.error(self.request, e)
            return JsonResponse({"success": False, "message": str(e)})
