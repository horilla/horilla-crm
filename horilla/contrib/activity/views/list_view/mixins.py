"""
Shared mixins and constants for activity list views.
"""

from urllib.parse import urlencode

from horilla.auth.mixins import login_redirect
from horilla.contrib.core.models import HorillaContentType
from horilla.contrib.generics.history import (
    guard_foreign_row_action,
    history_parent,
    history_q,
    is_record_locked,
    remember_history_parent,
)
from horilla.contrib.generics.views.details import (
    check_child_delete_access,
    check_record_access,
    check_record_change_access,
)
from horilla.contrib.utils.methods import get_section_info_for_model
from horilla.db.models import Q
from horilla.shortcuts import render
from horilla.urls import resolve
from horilla.utils.functional import cached_property  # type: ignore
from horilla.utils.translation import gettext_lazy as _
from horilla.web import HttpResponse

from ...filters import ActivityFilter
from ...methods import hide_unless_can_change_activity, hide_unless_can_delete_activity
from ...models import Activity


def scope_to_parent_history(view, queryset):
    """
    Limit ``queryset`` to the listed record's own rows plus the rows of any
    record it declares as a history source.
    """
    parent = view._get_parent_object()
    if parent is None:
        return queryset.none()
    remember_history_parent(view.request, parent)
    return queryset.filter(history_q(parent, view.request.user))


def add_source_column_if_needed(view, queryset):
    """
    Add the "Related To" column only when ``queryset`` (the tab's final rows)
    holds a row that comes from a history source, so tabs without one don't
    carry a column of "Self". Call it last in ``get_queryset``.
    """
    parent = history_parent(view.request)
    if not parent:
        return queryset
    own = Q(content_type_id=parent[0], object_id=parent[1])
    column = (str(_("Related To")), "history_source_col")
    if column not in view.columns and queryset.exclude(own).exists():
        view.columns = [*view.columns, column]
    return queryset


guard_foreign_rows = guard_foreign_row_action


_ACTIVITY_TYPE_TO_TAB = {
    "task": "tab-tasks",
    "meeting": "tab-meetings",
    "log_call": "tab-calls",
    "event": "tab-events",
}

# ---------------------------------------------------------------------------
# Shared action / col-attr constants used by global type list views
# ---------------------------------------------------------------------------

# The subject opens the activity's detail page: shown when the user may open it,
# by the activity's own view permission or through the record it is listed on
# (see Activity.can_user_view).
COMMON_COL_ATTRS_KWARGS = dict(
    own_permission="activity.view_own_activity",
    owner_method="can_user_view",
)

COMMON_ACTIONS = [
    {
        "action": "Edit",
        "src": "assets/icons/edit.svg",
        "img_class": "w-4 h-4",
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


class ActivityTabListMixin:
    """
    Mixin for activity tab list views (Task, Meeting, Call, Event).
    Provides a col_attrs cached_property that includes referrer params so that
    clicking a row navigates to the Activity detail view with the correct
    breadcrumb pointing back to the parent object.

    Also rewrites Edit/Delete actions based on the parent record's change/delete
    permissions — same pattern as HorillaRelatedListSectionView.
    """

    _col_attrs_first_field = "title"

    def dispatch(self, request, *args, **kwargs):
        """Require activity permission or access to the parent record before listing.

        Mirrors EmailListView.dispatch(): a user who only has full CRUD
        permission on the parent record (e.g. Lead) but no explicit
        ``activity.*`` grant must still be able to see its Activity tabs,
        the same way the Add Task/Meeting/Call/Event buttons already allow.
        """
        user = request.user
        if not user.is_authenticated:
            return login_redirect(request)

        activity_perms = ["activity.view_activity", "activity.view_own_activity"]
        if any(user.has_perm(p) for p in activity_perms):
            return super().dispatch(request, *args, **kwargs)

        self.kwargs = kwargs
        self.request = request
        parent_obj = self._get_parent_object()
        if parent_obj and check_record_access(user, parent_obj):
            # Access here comes from the parent record, not from an activity
            # permission, so the per-row activity ownership filter would hide
            # every row (even ones the user just added). The tab lists the
            # activities of the record the user is allowed to open.
            self.owner_filtration = False
            return super().dispatch(request, *args, **kwargs)

        return render(request, "403.html", status=403)

    @property
    def main_session_id(self):
        """
        Swap target for column-sort clicks.

        These tab lists render inside a detail-view tab, not the top-level
        page — there is no "#mainSession" element in their response, so the
        sort click must target the list's own root instead (set as
        ``self.view_id`` by each view's ``get_queryset()``).
        """
        return self.view_id

    @property
    def main_url(self):
        """
        URL the sort-click reloads, carrying the params ``get_queryset()`` needs.

        The sort click only appends the top-level page's own query string
        (e.g. "?section=sales"), not this fragment's — so content_type_id and
        view_type (required to scope the queryset to this object/tab) must be
        baked into the URL itself or the resulting request queryset.none()s.
        """
        base_url = str(self.get_search_url())
        content_type_id = self.request.GET.get("content_type_id")
        view_type = self.request.GET.get("view_type")
        params = {}
        if content_type_id:
            params["content_type_id"] = content_type_id
        if view_type:
            params["view_type"] = view_type
        if not params:
            return base_url
        return f"{base_url}?{urlencode(params)}"

    def _get_parent_object(self):
        """Resolve the parent object from object_id + content_type_id in the request."""
        object_id = self.kwargs.get("object_id")
        content_type_id = self.request.GET.get("content_type_id")
        if not object_id or not content_type_id:
            return None
        try:
            ct = HorillaContentType.objects.get(id=content_type_id)
            model_class = ct.model_class()
            return model_class.objects.get(pk=object_id)
        except Exception:
            return None

    def _filter_tab_actions(self, actions, parent_obj):
        """
        Rewrite actions based on parent record permissions — mirrors
        HorillaRelatedListSectionView._filter_actions_for_user().

        - Global Change on parent → Edit shown for all rows (no permission keys)
        - Change Own on parent → Edit shown only for own/subordinate rows (disabled_if)
        - No change access → Edit removed
        - Delete follows the same logic with delete access
        - No parent object → return actions unchanged (fallback to activity perms)
        """
        if not parent_obj:
            return actions

        user = self.request.user
        app = parent_obj._meta.app_label
        model = parent_obj._meta.model_name
        locked = is_record_locked(parent_obj)
        has_global_change = not locked and (
            user.is_superuser or user.has_perm(f"{app}.change_{model}")
        )
        has_global_delete = not locked and (
            user.is_superuser or user.has_perm(f"{app}.delete_{model}")
        )
        can_change = has_global_change or check_record_change_access(user, parent_obj)
        can_delete = has_global_delete or check_child_delete_access(
            user, parent_obj, strict_grants=True
        )

        _CHANGE_KEYWORDS = {"edit", "change", "update"}
        _DELETE_KEYWORDS = {"delete", "remove"}
        _STRIP_KEYS = {"permission", "own_permission", "owner_field", "owner_method"}

        rewritten = []
        for action in actions:
            if not isinstance(action, dict):
                rewritten.append(action)
                continue
            label = str(action.get("action", "")).lower()
            if any(k in label for k in _CHANGE_KEYWORDS):
                action = {k: v for k, v in action.items() if k not in _STRIP_KEYS}
                if not can_change and not locked:
                    # Not changeable through the record: a row still shows the
                    # action when the activity's own permission allows it.
                    action["disabled_if"] = hide_unless_can_change_activity
            elif any(k in label for k in _DELETE_KEYWORDS):
                action = {k: v for k, v in action.items() if k not in _STRIP_KEYS}
                if not can_delete and not locked:
                    action["disabled_if"] = hide_unless_can_delete_activity
            if any(k in label for k in _CHANGE_KEYWORDS | _DELETE_KEYWORDS):
                action = guard_foreign_rows(action, parent_obj)
            rewritten.append(action)
        return rewritten

    def get_context_data(self, **kwargs):
        """Filter tab actions by parent record access and add them to the context."""
        context = super().get_context_data(**kwargs)
        parent_obj = self._get_parent_object()
        if parent_obj and hasattr(self, "actions") and self.actions:
            self.actions = self._filter_tab_actions(list(self.actions), parent_obj)
            context["actions"] = self.actions
            # Rows render from visible_actions, which the base view already
            # built from the unfiltered actions, so rebuild it.
            if len(self.actions) > self.max_visible_actions:
                context["visible_actions"] = self.actions[: self.max_visible_actions]
                context["dropdown_actions"] = self.actions[self.max_visible_actions :]
            else:
                context["visible_actions"] = self.actions
                context["dropdown_actions"] = []
        return context

    @cached_property
    def col_attrs(self):
        """Return col_attrs with HTMX referrer params for navigating to the activity detail."""
        object_id = self.kwargs.get("object_id")
        content_type_id = self.request.GET.get("content_type_id")

        activity_section = get_section_info_for_model(Activity).get("section", "")

        referrer_params = ""
        if object_id and content_type_id:
            try:
                content_type = HorillaContentType.objects.get(id=content_type_id)
                parent_model_class = content_type.model_class()
                app_label = parent_model_class._meta.app_label
                model_name = parent_model_class._meta.model_name

                parent_obj = parent_model_class.objects.filter(pk=object_id).first()
                referrer_url = ""
                if parent_obj and hasattr(parent_obj, "get_detail_url"):
                    try:
                        detail_path = str(parent_obj.get_detail_url())
                        resolved = resolve(detail_path)
                        referrer_url = resolved.url_name or ""
                    except Exception:
                        pass

                referrer_params = (
                    f"referrer_app={app_label}"
                    f"&referrer_model={model_name}"
                    f"&referrer_id={object_id}"
                    f"&referrer_url={referrer_url}"
                )
            except Exception:
                pass

        section_param = f"&section={activity_section}" if activity_section else ""
        if referrer_params:
            hx_get = f"{{get_detail_url}}?{referrer_params}{section_param}"
        else:
            hx_get = (
                f"{{get_detail_url}}?{section_param.lstrip('&')}"
                if section_param
                else "{get_detail_url}"
            )

        return [
            {
                self._col_attrs_first_field: {
                    "hx-get": hx_get,
                    "hx-target": "#mainContent",
                    "hx-swap": "outerHTML",
                    "hx-push-url": "true",
                    "hx-select": "#mainContent",
                    "hx-select-oob": "#sideMenuContainer",
                    "permission": "activity.view_activity",
                    "own_permission": "activity.view_own_activity",
                    "owner_field": ["owner", "assigned_to"],
                }
            }
        ]


class GlobalTypeListMixin:
    """
    Shared base for global per-type list views (not tied to a parent object).
    Filters the queryset to a single activity_type and wires up the HTMX
    col_attrs so clicking a row opens the activity detail page.
    """

    _activity_type: str = ""

    filterset_class = ActivityFilter
    model = Activity
    bulk_update_fields = ["status"]
    actions = COMMON_ACTIONS

    def get_main_url(self):
        """
        Return the outer shell URL so the filter panel's hx-select="#mainSession"
        finds the element it needs. The shell (ActivityView / HorillaView) renders
        base.html which contains #mainSession, and it forwards all GET params
        (including apply_filter) to the tabbed list view.
        """
        from horilla.urls import reverse_lazy as _reverse_lazy

        return _reverse_lazy("activity:activity_view")

    @cached_property
    def col_attrs(self):
        """Return col_attrs with HTMX attrs for navigating to the activity detail."""
        query_params = {}
        if "section" in self.request.GET:
            query_params["section"] = self.request.GET.get("section")
        query_string = urlencode(query_params)
        return [
            {
                "subject": {
                    "hx-get": f"{{get_detail_url}}?{query_string}",
                    "hx-target": "#mainContent",
                    "hx-swap": "outerHTML",
                    "hx-push-url": "true",
                    "hx-select": "#mainContent",
                    **COMMON_COL_ATTRS_KWARGS,
                }
            }
        ]

    def get_queryset(self):
        """Filter the queryset to only this mixin's activity type."""
        return super().get_queryset().filter(activity_type=self._activity_type)

    @property
    def search_url(self):
        """Return the search URL for this global list view."""
        return self.get_search_url()

    @property
    def main_url(self):
        """Return the main URL for this global list view."""
        return self.get_main_url()

    def post(self, request, *args, **kwargs):
        """
        Intercept bulk action responses and replace the generic #reloadButton trigger
        with a tab-specific click so the correct tab reloads instead of always
        reverting to the first tab.
        """
        response = super().post(request, *args, **kwargs)
        tab_id = _ACTIVITY_TYPE_TO_TAB.get(self._activity_type)
        if (
            tab_id
            and isinstance(response, HttpResponse)
            and b"$('#reloadButton').click()" in response.content
        ):
            patched = response.content.replace(
                b"$('#reloadButton').click()",
                f"htmx.trigger('#{tab_id}','click')".encode(),
            )
            return HttpResponse(patched, content_type="text/html")
        return response
