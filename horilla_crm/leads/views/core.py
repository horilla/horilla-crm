"""Views for Lead model."""

# Standard library imports
from urllib.parse import urlencode

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.core.utils import field_readonly_hidden_if, get_allowed_user_ids
from horilla.contrib.generics.mixins import RecentlyViewedMixin
from horilla.contrib.generics.views import (
    HorillaCardView,
    HorillaChartView,
    HorillaDetailView,
    HorillaGroupByView,
    HorillaKanbanView,
    HorillaListView,
    HorillaNavView,
    HorillaSplitView,
    HorillaView,
)
from horilla.contrib.generics.views.timeline import HorillaTimelineView
from horilla.contrib.utils.middlewares import get_current_request
from horilla.db.models import Avg, Count, Max, Min, Sum
from horilla.urls import reverse_lazy
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required,
    permission_required_or_denied,
)
from horilla.utils.functional import cached_property
from horilla.utils.translation import gettext_lazy as _
from horilla.web import RedirectResponse

# Local imports
from horilla_crm.leads.assignment.owner_lock import owner_locked
from horilla_crm.leads.filters import LeadFilter
from horilla_crm.leads.models import Lead, LeadStatus

CONVERT_TARGET_ADD_PERMS = (
    (_("Accounts"), "accounts.add_account", "accounts.add_own_account"),
    (_("Contacts"), "contacts.add_contact", "contacts.add_own_contact"),
    (
        _("Opportunities"),
        "opportunities.add_opportunity",
        "opportunities.add_own_opportunity",
    ),
)


def missing_convert_targets(user):
    """
    Labels of the models (Accounts/Contacts/Opportunities) the user can't
    create, i.e. holds neither the add nor the add-own permission for.
    """
    return [
        label
        for label, full, own in CONVERT_TARGET_ADD_PERMS
        if not (user.has_perm(full) or user.has_perm(own))
    ]


def user_can_create_convert_targets(user):
    """True only if the user can add an Account, a Contact and an Opportunity."""
    if not user or not user.is_authenticated:
        return False
    return not missing_convert_targets(user)


def _convert_action_hidden_if(obj):
    """
    Hide the Convert action unless the user may convert this lead
    (convert_lead, or convert_own_lead on a lead they own). Missing
    Account/Contact/Opportunity add permissions are explained inside the
    convert modal instead of hiding the button.
    """
    request = get_current_request()
    if not request or not request.user.is_authenticated:
        return True
    user = request.user
    can_convert = user.has_perm("leads.convert_lead") or (
        getattr(obj, "lead_owner_id", None) is not None
        and obj.lead_owner_id in get_allowed_user_ids(user)
        and user.has_perm("leads.convert_own_lead")
    )
    return not can_convert


_owner_field_readonly_hidden_if = field_readonly_hidden_if(Lead, "lead_owner")


def _change_owner_hidden_if(obj):
    """
    Hide Change Owner when the owner field is read-only for the user, or when
    the lead's assignment rule does not let this user change its owner.
    """
    if _owner_field_readonly_hidden_if(obj):
        return True
    request = get_current_request()
    user = getattr(request, "user", None)
    return owner_locked(obj, user)


LINK_RECORDS_ACTION = {
    "permission": "leads.convert_lead",
    "own_permission": "leads.convert_own_lead",
    "owner_field": "lead_owner",
    "action": _("Link Records"),
    "src": "assets/icons/link-record.svg",
    "img_class": "w-4 h-4",
    "attrs": """
                hx-get="{get_link_records_url}"
                hx-target="#modalBox"
                hx-swap="innerHTML"
                onclick="openModal()"
                """,
}


def _lead_default_layout(request, default="kanban"):
    """Converted leads are list-only; every other lead view keeps its default.

    Resolved from the view type rather than written into the URL, so switching
    the view type back does not carry a stale layout parameter along.
    """
    if request.GET.get("view_type") == "converted_lead":
        return "list"
    return default


class LeadView(LoginRequiredMixin, HorillaView):
    """
    Render the lead page.
    """

    default_layout = "kanban"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        # Instance-level override keeps `default_layout` a plain class attribute
        # that extensions can read or replace.
        self.default_layout = _lead_default_layout(request, self.default_layout)

    nav_url = reverse_lazy("leads:leads_nav")
    list_url = reverse_lazy("leads:leads_list")
    kanban_url = reverse_lazy("leads:leads_kanban")
    group_by_url = reverse_lazy("leads:leads_group_by")
    card_url = reverse_lazy("leads:leads_card")
    split_view_url = reverse_lazy("leads:leads_split_view")
    chart_url = reverse_lazy("leads:leads_chart")
    timeline_url = reverse_lazy("leads:leads_timeline")

    def dispatch(self, request, *args, **kwargs):
        view_type = request.GET.get("view_type")
        if view_type == "converted_lead" and request.GET.get("layout") in (
            "kanban",
            "group_by",
            "card",
            "split_view",
            "chart",
        ):
            get_params = request.GET.copy()
            get_params.pop("layout", None)
            query_string = get_params.urlencode()
            redirect_url = request.path
            if query_string:
                redirect_url += f"?{query_string}"

            return RedirectResponse(request=request, redirect_to=redirect_url)

        return super().dispatch(request, *args, **kwargs)


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required(["leads.view_lead", "leads.view_own_lead"]), name="dispatch"
)
class LeadNavbar(LoginRequiredMixin, HorillaNavView):
    """Lead Navbar"""

    default_layout = "kanban"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        # Instance-level override keeps `default_layout` a plain class attribute
        # that extensions can read or replace.
        self.default_layout = _lead_default_layout(request, self.default_layout)

    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    filterset_class = LeadFilter
    kanban_url = reverse_lazy("leads:leads_kanban")
    group_by_url = reverse_lazy("leads:leads_group_by")
    card_url = reverse_lazy("leads:leads_card")
    split_view_url = reverse_lazy("leads:leads_split_view")
    chart_url = reverse_lazy("leads:leads_chart")
    timeline_url = reverse_lazy("leads:leads_timeline")
    model_name = "Lead"
    model_app_label = "leads"
    enable_actions = True
    enable_quick_filters = True
    column_selector_exclude_fields = [
        "message_id",
        "is_convert",
        "converted_contact",
        "converted_opportunity",
        "converted_at",
    ]

    @cached_property
    def custom_view_type(self):
        """Custom view type for lead"""
        custom_view_type = {
            "converted_lead": {"name": _("Converted Lead"), "show_list_only": True},
        }
        return custom_view_type

    @cached_property
    def new_button(self):
        """New button for lead"""
        if self.request.user.has_perm("leads.add_lead") or self.request.user.has_perm(
            "leads.add_own_lead"
        ):
            return {
                "url": f"""{reverse_lazy("leads:leads_create_single")}?new=true""",
                "attrs": {"id": "lead-create"},
            }
        return None


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(["leads.view_lead", "leads.view_own_lead"]),
    name="dispatch",
)
class LeadListView(LoginRequiredMixin, HorillaListView):
    """
    Lead List view
    """

    model = Lead
    view_id = "leads-list"
    filterset_class = LeadFilter
    export_exclude = [
        "additional_info",
        "is_convert",
        "message_id",
        "converted_contact",
        "converted_opportunity",
        "converted_at",
    ]
    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    max_visible_actions = 5
    enable_quick_filters = True
    columns = [
        "title",
        "first_name",
        "last_name",
        "email",
        "lead_status",
        "lead_source",
        "industry",
        "annual_revenue",
    ]
    bulk_update_fields = [
        "annual_revenue",
        "no_of_employees",
        "lead_source",
        "lead_owner",
        "industry",
        "lead_status",
    ]

    @cached_property
    def col_attrs(self):
        """Column attributes for lead"""
        query_params = {}
        if "section" in self.request.GET:
            query_params["section"] = self.request.GET.get("section")
        query_string = urlencode(query_params)
        return [
            {
                "title": {
                    "hx-get": f"{{get_detail_url}}?{query_string}",
                    "hx-target": "#mainContent",
                    "hx-swap": "outerHTML",
                    "hx-push-url": "true",
                    "hx-select": "#mainContent",
                    "permission": "leads.view_lead",
                    "own_permission": "leads.view_own_lead",
                    "owner_field": "lead_owner",
                }
            }
        ]

    def no_record_add_button(self):
        """No record add button for lead"""
        if self.request.user.has_perm("leads.add_lead") or self.request.user.has_perm(
            "leads.add_own_lead"
        ):
            return {
                "url": f"""{reverse_lazy("leads:leads_create_single")}?new=true""",
                "attrs": 'id="lead-create"',
            }
        return None

    lead_permission = {
        "permission": "leads.change_lead",
        "own_permission": "leads.change_own_lead",
        "owner_field": "lead_owner",
    }
    actions = [
        {
            **lead_permission,
            "action": "Edit",
            "src": "assets/icons/edit.svg",
            "img_class": "w-4 h-4",
            "attrs": """
                        hx-get="{get_edit_url}?new=true"
                        hx-target="#modalBox"
                        hx-swap="innerHTML"
                        onclick="openModal()"
                        """,
        },
        {
            **lead_permission,
            "action": "Change Owner",
            "src": "assets/icons/a2.svg",
            "img_class": "w-4 h-4",
            "hidden_if": _change_owner_hidden_if,
            "attrs": """
                        hx-get="{get_change_owner_url}"
                        hx-target="#modalBox"
                        hx-swap="innerHTML"
                        onclick="openModal()"
                        """,
        },
        {
            "action": "Convert",
            "src": "assets/icons/a3.svg",
            "img_class": "w-4 h-4",
            "hidden_if": _convert_action_hidden_if,
            "attrs": """
                        hx-get="{get_lead_convert_url}"
                        hx-target="#contentModalBox"
                        hx-swap="innerHTML"
                        onclick="openContentModal()"
                        """,
        },
        {
            "action": _("Duplicate"),
            "src": "assets/icons/duplicate.svg",
            "img_class": "w-4 h-4",
            "permission": "leads.add_lead",
            "owner_field": "lead_owner",
            "own_permission": "leads.add_own_lead",
            "attrs": """
                            hx-get="{get_duplicate_url}?duplicate=true"
                            hx-target="#modalBox"
                            hx-swap="innerHTML"
                            onclick="openModal()"
                            """,
        },
        {
            "action": "Delete",
            "src": "assets/icons/a4.svg",
            "img_class": "w-4 h-4",
            "permission": "leads.delete_lead",
            "owner_field": "lead_owner",
            "own_permission": "leads.delete_own_lead",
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
        queryset = super().get_queryset()
        view_type = self.request.GET.get("view_type") or self.get_default_view_type()
        if view_type == "converted_lead":
            queryset = queryset.filter(is_convert=True)
            self.actions = [LINK_RECORDS_ACTION]
            self.no_record_add_button = False
            self.no_record_msg = _("Not found coverted leads")
            self.bulk_update_option = False
        else:
            queryset = queryset.filter(is_convert=False)
        return queryset


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(["leads.view_lead", "leads.view_own_lead"]),
    name="dispatch",
)
class LeadCardView(LoginRequiredMixin, HorillaCardView):
    """Lead Card (tile) view - same data as list in card layout."""

    model = Lead
    view_id = "leads-card"
    filterset_class = LeadFilter
    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    max_visible_actions = 5
    enable_quick_filters = True
    columns = [
        "title",
        "first_name",
        "email",
        "lead_status",
        "lead_source",
    ]
    actions = LeadListView.actions

    @cached_property
    def col_attrs(self):
        """Column attributes for lead"""
        query_params = {}
        if "section" in self.request.GET:
            query_params["section"] = self.request.GET.get("section")
        query_string = urlencode(query_params)
        return [
            {
                "title": {
                    "hx-get": f"{{get_detail_url}}?{query_string}",
                    "hx-target": "#mainContent",
                    "hx-swap": "outerHTML",
                    "hx-push-url": "true",
                    "hx-select": "#mainContent",
                    "permission": "leads.view_lead",
                    "own_permission": "leads.view_own_lead",
                    "owner_field": "lead_owner",
                }
            }
        ]

    def no_record_add_button(self):
        """No record add button for lead"""
        if self.request.user.has_perm("leads.add_lead") or self.request.user.has_perm(
            "leads.add_own_lead"
        ):
            return {
                "url": f"""{reverse_lazy("leads:leads_create_single")}?new=true""",
                "attrs": 'id="lead-create"',
            }
        return None

    def get_queryset(self):
        queryset = super().get_queryset()
        view_type = self.request.GET.get("view_type") or self.get_default_view_type()
        if view_type == "converted_lead":
            queryset = queryset.filter(is_convert=True)
            self.actions = None
        else:
            queryset = queryset.filter(is_convert=False)
        return queryset


@method_decorator(
    permission_required_or_denied(["leads.view_lead", "leads.view_own_lead"]),
    name="dispatch",
)
class LeadKanbanView(LoginRequiredMixin, HorillaKanbanView):
    """
    Lead Kanban view
    """

    model = Lead
    view_id = "Lead_Kanban"
    group_expand_fields = ("lead_status",)
    filterset_class = LeadFilter
    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    group_by_field = "lead_status"
    columns = [
        "title",
        "first_name",
        "email",
        "lead_source",
        "industry",
        "annual_revenue",
    ]

    actions = LeadListView.actions

    @cached_property
    def kanban_attrs(self):
        """Kanban attributes for lead"""
        query_params = self.request.GET.dict()
        query_params = {}
        if "section" in self.request.GET:
            query_params["section"] = self.request.GET.get("section")
        query_string = urlencode(query_params)

        return {
            "hx-get": f"{{get_detail_url}}?{query_string}",
            "hx-target": "#mainContent",
            "hx-swap": "outerHTML",
            "hx-push-url": "true",
            "hx-select": "#mainContent",
            "permission": "leads.view_lead",
            "own_permission": "leads.view_own_lead",
            "owner_field": "lead_owner",
        }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        group_by = self.get_group_by_field()

        if group_by == "lead_status" and "grouped_items" in context:
            filtered_grouped_items = {}
            link_columns = []
            num_columns = 0

            converted_url_params = {"view_type": "converted_lead"}
            if "section" in self.request.GET:
                converted_url_params["section"] = self.request.GET.get("section")
            converted_url = (
                f"{reverse_lazy('leads:leads_view')}?{urlencode(converted_url_params)}"
            )

            convert_drop_url = str(
                reverse_lazy("leads:convert_lead", kwargs={"pk": 0})
            ).replace("/0/", "/__id__/")
            lost_drop_url = str(
                reverse_lazy("leads:lead_lost_reason", kwargs={"pk": 0})
            ).replace("/0/", "/__id__/")

            for key, group_data in context["grouped_items"].items():
                related = group_data.get("related_obj")
                if related is not None and related.stage_type == "won":
                    # Converted leads never appear on the board (they are read-only),
                    # so show the won stage as a pointer to the Converted Lead list
                    # instead of an empty column.
                    link_columns.append(
                        {
                            "label": group_data.get("label") or related.name,
                            "count": super()
                            .get_queryset()
                            .filter(is_convert=True)
                            .count(),
                            "message": _(
                                "Converted leads are read-only and are listed separately."
                            ),
                            "link_label": _("View Converted Leads"),
                            "url": converted_url,
                            "drop_url": convert_drop_url,
                            "drop_target": "#contentModalBox",
                            "drop_open": "openContentModal",
                        }
                    )
                    continue
                if related is not None and related.stage_type == "lost":
                    # Dropping a card on Lost asks for the lost reason first.
                    group_data["drop_url"] = lost_drop_url
                    group_data["drop_target"] = "#modalBox"
                    group_data["drop_open"] = "openModal"
                filtered_grouped_items[key] = group_data
                num_columns += 1

            context["grouped_items"] = filtered_grouped_items
            context["link_columns"] = link_columns
            context["num_columns"] = num_columns + len(link_columns)

        return context

    def get_queryset(self):
        queryset = super().get_queryset()
        view_type = self.request.GET.get("view_type") or self.get_default_view_type()
        if view_type == "converted_lead":
            queryset = queryset.filter(is_convert=True)
            self.actions = None
        else:
            queryset = queryset.filter(is_convert=False)
        return queryset


@method_decorator(
    permission_required_or_denied(["leads.view_lead", "leads.view_own_lead"]),
    name="dispatch",
)
class LeadGroupByView(LoginRequiredMixin, HorillaGroupByView):
    """
    Lead Group By view
    """

    model = Lead
    view_id = "leads-group-by"
    group_expand_fields = ("lead_status",)
    filterset_class = LeadFilter
    search_url = reverse_lazy("leads:leads_list")
    enable_quick_filters = True
    main_url = reverse_lazy("leads:leads_view")
    group_by_field = "lead_status"
    max_visible_actions = 5

    columns = [
        "first_name",
        "last_name",
        "title",
        "email",
        "lead_status",
        "lead_source",
        "industry",
        "annual_revenue",
    ]
    actions = LeadListView.actions
    bulk_update_fields = LeadListView.bulk_update_fields

    @cached_property
    def col_attrs(self):
        """Column attributes for lead"""
        query_params = {}
        if "section" in self.request.GET:
            query_params["section"] = self.request.GET.get("section")
        query_string = urlencode(query_params)
        return [
            {
                "title": {
                    "hx-get": f"{{get_detail_url}}?{query_string}",
                    "hx-target": "#mainContent",
                    "hx-swap": "outerHTML",
                    "hx-push-url": "true",
                    "hx-select": "#mainContent",
                    "permission": "leads.view_lead",
                    "own_permission": "leads.view_own_lead",
                    "owner_field": "lead_owner",
                }
            }
        ]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        group_by = self.get_group_by_field()

        if group_by == "lead_status" and "grouped_items" in context:
            # One query for all columns instead of LeadStatus.objects.get per key
            status_ids = [k for k in context["grouped_items"] if k is not None]
            final_ids = set(
                LeadStatus.objects.filter(
                    pk__in=status_ids, stage_type="won"
                ).values_list("pk", flat=True)
            )
            filtered_grouped_items = {
                key: group_data
                for key, group_data in context["grouped_items"].items()
                if key not in final_ids
            }
            context["grouped_items"] = filtered_grouped_items

        return context

    def get_queryset(self):
        queryset = super().get_queryset()
        view_type = self.request.GET.get("view_type") or self.get_default_view_type()
        if view_type == "converted_lead":
            queryset = queryset.filter(is_convert=True)
            self.actions = None
        else:
            queryset = queryset.filter(is_convert=False)
        return queryset


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(["leads.view_lead", "leads.view_own_lead"]),
    name="dispatch",
)
class LeadChartView(LoginRequiredMixin, HorillaChartView):
    """Lead chart view: counts by group-by field using same filters as list/kanban."""

    model = Lead
    view_id = "leads-chart"
    filterset_class = LeadFilter
    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    group_by_field = "lead_status"
    exclude_chart_fields = "lead_owner"
    chart_numeric_metrics = {
        "no_of_employees": ["avg", "min", "max"],
        "lead_score": ["avg", "min", "max"],
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        view_type = self.request.GET.get("view_type") or self.get_default_view_type()
        if view_type == "converted_lead":
            queryset = queryset.filter(is_convert=True)
        else:
            queryset = queryset.filter(is_convert=False)
        return queryset

    def build_chart_payload(
        self, queryset, group_by, value_field=None, value_metric=None
    ):
        """
        Omit final lead stages from chart (same as LeadGroupByView grouped_items).
        Supports optional numeric Y-axis (sum) while preserving this filtering.
        """
        if group_by != "lead_status":
            return super().build_chart_payload(queryset, group_by, value_field)

        field = self.model._meta.get_field(group_by)

        # Decide aggregation: metric(value_field) or Count("pk")
        agg_field_name = "_value"
        if value_field:
            metric = (value_metric or "sum").lower()
            agg_map = {
                "sum": Sum,
                "avg": Avg,
                "min": Min,
                "max": Max,
            }
            agg_cls = agg_map.get(metric, Sum)
            num_field = self.model._meta.get_field(value_field)
            if not self._field_is_numeric_for_chart(num_field):
                return None, _("Selected Y-axis field must be numeric.")
            rows = list(
                queryset.values(group_by)
                .annotate(**{agg_field_name: agg_cls(value_field)})
                .order_by(f"-{agg_field_name}")
            )
        else:
            agg_field_name = "_count"
            rows = list(
                queryset.values(group_by)
                .annotate(_count=Count("pk"))
                .order_by("-_count")
            )

        labels, data, urls = [], [], []
        list_url = str(self.search_url) if self.search_url else ""

        for row in rows:
            key = row[group_by]
            if key is not None:
                try:
                    if LeadStatus.objects.filter(pk=key, stage_type="won").exists():
                        continue
                except Exception:
                    pass
            value = row[agg_field_name] or 0
            label = self._label_for_group_key(field, key)
            labels.append(label)
            data.append(value)
            if list_url and key is not None:
                urls.append(self._list_drill_url(group_by, key))
            else:
                urls.append("#")
        return {"labels": labels, "data": data, "urls": urls}, None

    def build_stacked_payload(
        self, queryset, primary, secondary, value_field=None, value_metric=None
    ):
        """
        Drop final lead stages from stacked segments when lead_status is an axis.
        Supports optional numeric Y-axis (sum) while preserving this filtering.
        """

        if primary != "lead_status" and secondary != "lead_status":
            return super().build_stacked_payload(
                queryset, primary, secondary, value_field, value_metric
            )

        def is_final_pk(pk):
            if pk is None:
                return False
            try:
                return LeadStatus.objects.filter(pk=pk, stage_type="won").exists()
            except Exception:
                return False

        # Decide aggregation: metric(value_field) or Count("pk")
        agg_field_name = "_value"
        if value_field:
            metric = (value_metric or "sum").lower()
            agg_map = {
                "sum": Sum,
                "avg": Avg,
                "min": Min,
                "max": Max,
            }
            agg_cls = agg_map.get(metric, Sum)
            num_field = self.model._meta.get_field(value_field)
            if not self._field_is_numeric_for_chart(num_field):
                return None, _("Selected Y-axis field must be numeric.")
            rows = list(
                queryset.values(primary, secondary)
                .annotate(**{agg_field_name: agg_cls(value_field)})
                .order_by()
            )
        else:
            agg_field_name = "_count"
            rows = list(
                queryset.values(primary, secondary)
                .annotate(_count=Count("pk"))
                .order_by()
            )
        filtered = []
        for row in rows:
            pk, sk = row[primary], row[secondary]
            if primary == "lead_status" and is_final_pk(pk):
                continue
            if secondary == "lead_status" and is_final_pk(sk):
                continue
            filtered.append(row)
        if not filtered:
            return None, _("No data after excluding final stages.")

        from collections import defaultdict

        field_p = self.model._meta.get_field(primary)
        field_s = self.model._meta.get_field(secondary)
        pivot = defaultdict(lambda: defaultdict(int))
        primary_keys = []
        secondary_keys_order = []
        seen_p, seen_s = set(), set()
        for row in filtered:
            pk, sk = row[primary], row[secondary]
            pivot[pk][sk] += row[agg_field_name] or 0
            if pk not in seen_p:
                seen_p.add(pk)
                primary_keys.append(pk)
            if sk not in seen_s:
                seen_s.add(sk)
                secondary_keys_order.append(sk)
        categories = [self._label_for_group_key(field_p, k) for k in primary_keys]
        series = []
        list_url = str(self.search_url) if self.search_url else ""
        for sk in secondary_keys_order:
            name = self._label_for_group_key(field_s, sk)
            row_data = []
            for pk in primary_keys:
                v = int(pivot[pk].get(sk, 0))
                if list_url and v > 0:
                    row_data.append(
                        {
                            "value": v,
                            "url": self._list_drill_url_two(primary, pk, secondary, sk),
                        }
                    )
                else:
                    row_data.append(v)
            series.append({"name": name, "data": row_data})
        stacked_data = {"categories": categories, "series": series}
        totals = [sum(pivot[pk].values()) if pivot[pk] else 0 for pk in primary_keys]
        urls = []
        if list_url:
            for pk in primary_keys:
                val = pk if pk is not None else ""
                urls.append(self._list_drill_url(primary, val))
        else:
            urls = ["#"] * len(categories)
        return {
            "stackedData": stacked_data,
            "labels": categories,
            "data": totals,
            "urls": urls,
        }, None

    def no_record_add_button(self):
        """No record add button for lead"""
        if self.request.user.has_perm("leads.add_lead") or self.request.user.has_perm(
            "leads.add_own_lead"
        ):
            return {
                "url": f"""{reverse_lazy("leads:leads_create_single")}?new=true""",
                "attrs": {"id": "lead-create"},
            }
        return None


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(["leads.view_lead", "leads.view_own_lead"]),
    name="dispatch",
)
class LeadSplitView(LoginRequiredMixin, HorillaSplitView):
    """
    Lead Split view: left = tile list, right = simple details on click.
    """

    model = Lead
    view_id = "leads-split"
    filterset_class = LeadFilter
    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    enable_quick_filters = True
    list_column_visibility = False
    split_view_permission = "leads.view_lead"
    split_view_own_permission = "leads.view_own_lead"
    split_view_owner_field = "lead_owner"

    columns = [
        "title",
        "lead_status",
    ]

    no_record_add_button = LeadListView.no_record_add_button
    actions = LeadListView.actions

    def get_queryset(self):
        queryset = super().get_queryset()
        view_type = self.request.GET.get("view_type") or self.get_default_view_type()
        if view_type == "converted_lead":
            queryset = queryset.filter(is_convert=True)
            self.actions = None
            self.no_record_add_button = False
            self.no_record_msg = _("Not found coverted leads")
            self.bulk_update_option = False
        else:
            queryset = queryset.filter(is_convert=False)
        return queryset


@method_decorator(
    permission_required_or_denied(["leads.view_lead", "leads.view_own_lead"]),
    name="dispatch",
)
class LeadTimelineView(LoginRequiredMixin, HorillaTimelineView):
    """Timeline from created_at to updated_at; rows by lead_status."""

    model = Lead
    view_id = "leads-timeline"
    filterset_class = LeadFilter
    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    enable_quick_filters = True
    timeline_start_field = "created_at"
    timeline_end_field = "updated_at"
    timeline_group_by_field = "lead_status"
    timeline_title_field = "title"
    columns = ["title", "first_name", "email", "lead_status"]
    actions = LeadListView.actions

    col_attrs = LeadListView.col_attrs

    def get_queryset(self):
        queryset = super().get_queryset()
        view_type = self.request.GET.get("view_type") or self.get_default_view_type()
        if view_type == "converted_lead":
            queryset = queryset.filter(is_convert=True)
            self.actions = None
        else:
            queryset = queryset.filter(is_convert=False)
        return queryset


@method_decorator(
    permission_required_or_denied(["leads.view_lead", "leads.view_own_lead"]),
    name="dispatch",
)
class LeadDetailView(RecentlyViewedMixin, LoginRequiredMixin, HorillaDetailView):
    """Lead Detail View"""

    model = Lead
    body = [
        "title",
        "first_name",
        "last_name",
        "email",
        "lead_source",
        "industry",
        "lead_owner",
    ]
    excluded_fields = [
        "is_convert",
        "message_id",
        "converted_contact",
        "converted_opportunity",
        "converted_at",
    ]
    pipeline_field = "lead_status"
    tab_url = reverse_lazy("leads:lead_detail_view_tabs")

    @cached_property
    def new_button(self):
        """New button shown in the detail header (same as the list's New)"""
        user = self.request.user
        if user.has_perm("leads.add_lead") or user.has_perm("leads.add_own_lead"):
            return {
                "url": f"""{reverse_lazy("leads:leads_create_single")}?new=true""",
                "attrs": {"id": "lead-detail-create"},
            }
        return None

    def _current_stage_type(self):
        """stage_type of the lead's current stage (None when it has none)."""
        status = getattr(self.get_object(), "lead_status", None)
        return getattr(status, "stage_type", None)

    def get_pipeline_choices(self):
        """
        Pipeline flow for a lead: the open stages in order, then a single
        "Closed" pill, like opportunities. Convert and Lost are the two ways a
        lead closes, so they are chosen in a dialog behind that pill. Once the
        lead is Lost the pill shows that stage in red and the open stages are
        not shown as completed.
        """
        pipeline = super().get_pipeline_choices()
        if not isinstance(pipeline, list):
            return pipeline

        current_type = self._current_stage_type()
        choices, closed_related, lost_current = [], None, None
        for choice in pipeline:
            related = choice.get("related_obj")
            kind = getattr(related, "stage_type", "open")
            if kind == "open":
                choice["is_final"] = False
                if current_type == "lost":
                    choice["is_completed"] = False
                choices.append(choice)
                continue
            closed_related = closed_related or related
            if kind == "lost" and choice["is_current"]:
                lost_current = choice

        if lost_current is not None:
            lost_current.update(
                is_completed=False, is_final=True, use_custom_colors=True
            )
            choices.append(lost_current)
        elif closed_related is not None:
            choices.append(
                self._make_pipeline_choice(
                    _("Closed"),
                    "closed",
                    False,
                    False,
                    related_obj=closed_related,
                )
            )
            choices[-1]["is_final"] = True
        return choices

    def get_pipeline_custom_colors(self):
        """Red pill for the Lost stage, like Closed Lost on opportunities."""
        if self._current_stage_type() == "lost":
            return {
                "bg_color": "bg-red-600",
                "text_color": "text-white",
                "hover_color": None,
            }
        return None

    @cached_property
    def final_stage_action(self):
        """
        Action of the "Closed" pill: opens the dialog where the lead is
        converted or marked lost. It is always a truthy dict, so the pipeline
        template never falls back to its generic hx-post to `update_pipeline`,
        which would set the stage directly (skipping conversion and the lost
        reason).
        """
        return {
            "hx-get": reverse_lazy(
                "leads:close_lead_stage", kwargs={"pk": self.object.pk}
            ),
            "hx-target": "#modalBox",
            "hx-swap": "innerHTML",
            "onclick": "openModal()",
        }

    actions = LeadListView.actions

    def get_context_data(self, **kwargs):
        obj = self.get_object()
        context = super().get_context_data(**kwargs)
        if obj.is_convert:
            self.pipeline_field = None
            # A converted lead is read-only; the only thing left is to connect it
            # to the records it belongs to.
            self.actions = [LINK_RECORDS_ACTION]
            context["pipeline_field"] = self.pipeline_field
            context["actions"] = self.actions
        return context
