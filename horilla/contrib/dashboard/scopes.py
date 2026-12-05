"""
The home dashboards of the default home page: Admin, Manager and My.

Who may open which one:

- **Admin Dashboard**: a user who can view all records (``view_<model>``) of the
  models the home page reports on. It shows data for the whole company.
- **Manager Dashboard**: a user who can only view their own records but has
  subordinates in the role hierarchy. It shows their team, which is what such a
  user already saw on the single home page before the dashboards were split.
- **My Dashboard**: everyone. It shows only records the user owns.

An admin can switch between Admin and My, a manager between Manager and My, and
everyone else only has My.
"""

# First party imports (Horilla)
from horilla.contrib.core.utils import get_allowed_user_ids
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .models import DefaultHomeScopePreference
from .utils import DefaultDashboardGenerator

SCOPE_ADMIN = "admin"
SCOPE_MANAGER = "manager"
SCOPE_MY = "my"

SCOPE_LABELS = {
    SCOPE_ADMIN: _("Admin Dashboard"),
    SCOPE_MANAGER: _("Manager Dashboard"),
    SCOPE_MY: _("My Dashboard"),
}

SCOPE_ICONS = {
    SCOPE_ADMIN: "fa-shield-halved",
    SCOPE_MANAGER: "fa-people-group",
    SCOPE_MY: "fa-user",
}


def get_dashboard_scopes(user):
    """
    The home dashboards ``user`` may open, the one they land on first.

    An admin (a superuser, or anyone who can view all records of a model the home
    page reports on) gets Admin and My, a user with subordinates gets Manager and
    My, anyone else only My.
    """
    can_view_all = user.is_superuser or any(
        user.has_perm(
            f"{info['model']._meta.app_label}.view_{info['model']._meta.model_name}"
        )
        for info in DefaultDashboardGenerator.extra_models
    )
    if can_view_all:
        return [SCOPE_ADMIN, SCOPE_MY]
    if len(get_allowed_user_ids(user)) > 1:
        return [SCOPE_MANAGER, SCOPE_MY]
    return [SCOPE_MY]


def resolve_dashboard_scope(request, allowed=None):
    """
    Pick the home dashboard to show for ``request``.

    Returns ``(scope, denied)``. The ``?dashboard=`` parameter wins when the user
    may open it and is remembered as their choice. Otherwise the remembered
    choice is used while it is still allowed, and then the first dashboard the
    user may open. ``denied`` is True when a dashboard was asked for that the
    user may not open, so the view can say so. ``allowed`` saves working out
    ``get_dashboard_scopes`` again when the caller already has it.
    """
    user = request.user
    allowed = allowed or get_dashboard_scopes(user)
    requested = request.GET.get("dashboard")

    if requested in allowed:
        DefaultHomeScopePreference.objects.update_or_create(
            user=user, defaults={"scope": requested}
        )
        return requested, False

    saved = (
        DefaultHomeScopePreference.objects.filter(user=user)
        .values_list("scope", flat=True)
        .first()
    )
    return (saved if saved in allowed else allowed[0]), requested in SCOPE_LABELS


def get_scope_choices(request, scopes, active):
    """
    The entries of the dashboard switch: one per dashboard the user may open.

    Each link keeps the page's other query parameters (the date range), and drops
    the ones that only make sense inside the previous dashboard (paging, sorting).
    """
    team = len(get_allowed_user_ids(request.user)) - 1
    descriptions = {
        SCOPE_ADMIN: _("All records across the company"),
        SCOPE_MANAGER: _("You and the %(count)d people who report to you")
        % {"count": team},
        SCOPE_MY: _("Only the records you own"),
    }
    choices = []
    for scope in scopes:
        params = request.GET.copy()
        for name in ("dashboard", "page", "sort", "direction"):
            params.pop(name, None)
        params["dashboard"] = scope
        choices.append(
            {
                "scope": scope,
                "label": SCOPE_LABELS[scope],
                "description": descriptions[scope],
                "icon": SCOPE_ICONS[scope],
                "url": f"{request.path}?{params.urlencode()}",
                "active": scope == active,
            }
        )
    return choices
