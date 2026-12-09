"""Views for rendering charts and KPIs in dashboard components."""

# Standard library imports
import copy
import logging

# Third-party imports (Django)
from django.contrib import messages
from django.utils.encoding import force_str

from horilla.contrib.generics.views.helpers.queryset_utils import (
    get_queryset_for_module,
)
from horilla.contrib.reports.utils import resolve_report_field
from horilla.contrib.utils.methods import get_section_info_for_model
from horilla.db.models import Avg, Count, ForeignKey, Max, Min, Sum
from horilla.shortcuts import render
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required_or_denied,
)
from horilla.utils.html import js_json

# First party imports (Horilla)
from horilla.views.generic import View

from ..field_choice_helpers import parse_date_bucket, parse_number_range
from ..funnel import stage_reach_counts
from ..model_lookup import get_model_by_name

# Local imports
from ..models import DashboardComponent
from ..table_extras import get_component_queryset
from ..target_charts import TARGET_CHART_TYPES, target_chart_data
from ..utils import (
    DASHBOARD_COMPONENT_FORM_PERMS,
    annotate_component_virtual_fields,
    apply_component_conditions,
    apply_request_date_range,
    component_filter_url,
    date_bucket_chart_data,
    hide_pending_records,
    number_range_chart_data,
    ratio_chart_data,
)
from .dashboard_helper import apply_report_filters, get_kpi_data

logger = logging.getLogger(__name__)


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(DASHBOARD_COMPONENT_FORM_PERMS),
    name="dispatch",
)
class ChartPreviewView(View):
    """View to return a preview of the chart based on selected type and component type."""

    def get(self, request, *args, **kwargs):
        """Handle GET request to return chart preview HTML."""
        chart_type = request.GET.get("chart_type", "")
        component_type = request.GET.get("component_type", "")

        if component_type is None or component_type == "None":
            component_type = ""
        if chart_type is None or chart_type == "None":
            chart_type = ""

        if component_type == "kpi":
            return render(
                request,
                "chart/preview_kpi.html",
                {"title": "Total", "value": "574.34"},
            )

        if component_type == "table_data":
            return render(request, "chart/preview_table.html")

        valid_chart_types = (
            "column",
            "bar",
            "pie",
            "donut",
            "line",
            "stacked_vertical",
            "stacked_horizontal",
            "funnel",
            "scatter",
            "heatmap",
            "treemap",
            "area",
            "sankey",
            "radar",
        ) + TARGET_CHART_TYPES
        if (
            component_type == "chart" or (not component_type and chart_type)
        ) and chart_type in valid_chart_types:
            return render(
                request,
                "chart/preview_chart.html",
                {"chart_type": chart_type},
            )

        message = (
            "Select component type to see preview"
            if not component_type and not chart_type
            else (
                f"Preview for {component_type} component"
                if component_type and component_type != "chart" and not chart_type
                else (
                    "Select chart type to see preview"
                    if component_type == "chart" and not chart_type
                    else "Chart type not supported"
                )
            )
        )
        return render(
            request,
            "partials/centered_message.html",
            {"message": message},
        )


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(
        ["dashboard.view_dashboard", "dashboard.view_own_dashboard"]
    ),
    name="dispatch",
)
class DashboardComponentChartView(View):
    """
    View to render chart data for dashboard components using ECharts.
    Handles chart components with ECharts and KPIs with custom HTML.
    """

    def get_chart_data(self, component):
        """
        Retrieve chart data based on component configuration.
        Handles only chart-type components.
        Uses Count aggregation by default, or the configured y-axis metric when set.
        """
        model = None
        module_name = component.module.model if component.module else None
        model = get_model_by_name(module_name)

        if not model or component.component_type != "chart":
            return None

        try:
            queryset = hide_pending_records(
                get_component_queryset(self.request.user, model)
            )
            conditions = component.conditions.all().order_by("sequence", "pk")

            queryset = apply_request_date_range(queryset, model, self.request)

            if component.chart_type in TARGET_CHART_TYPES:
                return self.get_target_data(queryset, component, conditions, model)

            if component.divide_by_id:
                return self.get_ratio_data(component)

            # Chart types that need primary + secondary grouping → stackedData
            two_group_chart_types = [
                "stacked_vertical",
                "stacked_horizontal",
                "heatmap",
                "sankey",
                "radar",
            ]
            use_two_groupings = component.chart_type in two_group_chart_types and bool(
                component.secondary_grouping
            )

            x_axis_label = (
                component.grouping_field.replace("_", " ").title()
                if component.grouping_field
                else "Category"
            )

            if component.grouping_field:
                # A date grouped by period, or a number grouped into ranges
                date_bucket = parse_date_bucket(model, component.grouping_field)
                range_field = parse_number_range(model, component.grouping_field)
                if (date_bucket or range_field) and not use_two_groupings:
                    return self.get_bucketed_data(
                        queryset, component, conditions, model, date_bucket, range_field
                    )

                field = resolve_report_field(model, component.grouping_field)

                if use_two_groupings:
                    return self.get_stacked_chart_data(
                        queryset, component, conditions, field, x_axis_label, model
                    )

                queryset = apply_component_conditions(queryset, conditions)
                queryset = annotate_component_virtual_fields(queryset, model, component)

                # A funnel of stages counts the records that reached each stage,
                # like the Deals by Stage chart on the home page
                if component.chart_type == "funnel" and self.is_stage_field(field):
                    return self.get_stage_funnel_data(
                        queryset, component, conditions, model, x_axis_label
                    )

                # Determine aggregation for Y-axis: default count, or numeric metric when configured.
                y_metric = (component.y_axis_metric_type or "").strip()
                agg_func = Count
                agg_field_name = "id"
                if y_metric and y_metric != "count":
                    try:
                        agg_key, field_name = y_metric.split("__", 1)
                    except ValueError:
                        agg_key, field_name = "", ""

                    agg_map = {
                        "sum": Sum,
                        "average": Avg,
                        "min": Min,
                        "max": Max,
                    }
                    if agg_key in agg_map and field_name:
                        agg_func = agg_map[agg_key]
                        agg_field_name = field_name

                if field.is_relation and hasattr(field.remote_field.model, "name"):
                    queryset = queryset.values(
                        f"{component.grouping_field}__name",
                        f"{component.grouping_field}_id",
                    ).annotate(value=agg_func(agg_field_name))
                else:
                    if field.is_relation:
                        queryset = queryset.values(
                            component.grouping_field, f"{component.grouping_field}_id"
                        ).annotate(value=agg_func(agg_field_name))
                    else:
                        queryset = queryset.values(component.grouping_field).annotate(
                            value=agg_func(agg_field_name)
                        )

                # "Top N": the groups with the highest value, biggest first
                if component.row_limit:
                    queryset = queryset.order_by("-value")[: component.row_limit]

                labels = []
                data = []
                urls = []
                section_info = get_section_info_for_model(model)

                for item in queryset:
                    label = item.get(
                        f"{component.grouping_field}__name"
                        if field.is_relation
                        and hasattr(field.remote_field.model, "name")
                        else component.grouping_field
                    )

                    try:
                        if hasattr(field, "choices") and field.choices:
                            original_label = label
                            for choice_value, choice_label in field.choices:
                                if choice_value == original_label:
                                    label = choice_label
                                    break
                        elif field.is_relation and label is not None:
                            if not hasattr(field.remote_field.model, "name"):
                                try:
                                    related_obj = field.remote_field.model.objects.get(
                                        pk=label
                                    )
                                    label = str(related_obj)
                                except Exception:
                                    pass
                    except Exception:
                        pass

                    if isinstance(label, (list, dict)):
                        label = str(label)
                    elif label is None:
                        label = "None"

                    labels.append(str(label))
                    # Some aggregations (e.g. Sum on all-null groups) may yield None; treat as 0
                    value = item.get("value")
                    data.append(float(value) if value is not None else 0.0)

                    filter_value = label
                    if field.is_relation:
                        filter_value = item.get(f"{component.grouping_field}_id")
                    else:
                        filter_value = item.get(component.grouping_field)

                    urls.append(
                        component_filter_url(
                            section_info,
                            conditions,
                            [(component.grouping_field, "exact", filter_value)],
                        )
                    )

                return {
                    "labels": labels,
                    "data": data,
                    "urls": urls,
                    "labelField": component.grouping_field.replace("_", " ").title(),
                    "x_axis_label": x_axis_label,
                    "is_condition_based": conditions.exists(),
                }

            return None
        except Exception:
            return None

    def get_ratio_data(self, component):
        """A chart whose values are divided by another chart's, group by group."""
        divisor = component.divide_by
        own, other = copy.copy(component), copy.copy(divisor)
        own.divide_by = other.divide_by = None  # one division only
        return ratio_chart_data(
            self.get_chart_data(own),
            self.get_chart_data(other),
            component.name,
            divisor.name,
        )

    def get_target_data(self, queryset, component, conditions, model):
        """A chart that compares the component's value with a target (gauge, ...)."""
        queryset = apply_component_conditions(queryset, conditions)
        queryset = annotate_component_virtual_fields(queryset, model, component)

        def plain_chart(**changes):
            plain = copy.copy(component)
            plain.chart_type = "column"
            for name, value in changes.items():
                setattr(plain, name, value)
            return self.get_chart_data(plain)

        return target_chart_data(
            component, queryset, conditions, self.request.user, plain_chart
        )

    def get_bucketed_data(
        self, queryset, component, conditions, model, date_bucket, range_field
    ):
        """
        A date field grouped by week, month, quarter or year (oldest first, like a trend),
        or a number field grouped into equal ranges (value bands).
        """
        queryset = apply_component_conditions(queryset, conditions)
        queryset = annotate_component_virtual_fields(queryset, model, component)
        if date_bucket:
            data = date_bucket_chart_data(queryset, component, conditions, *date_bucket)
        else:
            data = number_range_chart_data(queryset, component, conditions, range_field)
        if not data:
            return None
        return {
            **data,
            "x_axis_label": data["labelField"],
            "is_condition_based": conditions.exists(),
        }

    @staticmethod
    def is_stage_field(field):
        """Whether ``field`` points to stages: a related model with an order and a type."""
        if not field.is_relation or not field.related_model:
            return False
        names = {f.name for f in field.related_model._meta.get_fields()}
        return {"stage_type", "order"} <= names

    def get_stage_funnel_data(
        self, queryset, component, conditions, model, x_axis_label
    ):
        """
        Funnel of the records that reached each stage, like the home page's Deals by
        Stage chart: a record counts at every stage up to the one it got to.
        Sum of a field is used when the Y-axis asks for it, a count otherwise.
        """
        value_field = None
        agg_key, _sep, field_name = (component.y_axis_metric_type or "").partition("__")
        if agg_key == "sum" and field_name:
            value_field = field_name

        rows = [
            row
            for row in stage_reach_counts(
                queryset, component.grouping_field, value_field
            )
            if row["count"]
        ]
        if not rows:
            return None

        section_info = get_section_info_for_model(model)
        return {
            "labels": [row["name"] for row in rows],
            "data": [
                float(row["total"] if value_field else row["count"]) for row in rows
            ],
            "urls": [
                component_filter_url(
                    section_info,
                    conditions,
                    [
                        (
                            component.grouping_field,
                            "exact",
                            ",".join(str(pk) for pk in sorted(row["ids"])),
                        )
                    ],
                )
                for row in rows
            ],
            "labelField": component.grouping_field.replace("_", " ").title(),
            "x_axis_label": x_axis_label,
            "is_condition_based": conditions.exists(),
        }

    def get_stacked_chart_data(
        self, queryset, component, conditions, field, x_axis_label, model
    ):
        """
        Handle stacked chart data.
        Uses Count aggregation by default, or the configured y-axis metric when set.
        """
        try:
            queryset = apply_component_conditions(queryset, conditions)
            queryset = annotate_component_virtual_fields(queryset, model, component)

            section_info = get_section_info_for_model(model)

            if field.is_relation and hasattr(field.remote_field.model, "name"):
                category_keys = list(
                    queryset.values_list(f"{component.grouping_field}__name", flat=True)
                    .distinct()
                    .order_by(f"{component.grouping_field}__name")
                )
            else:
                category_keys = list(
                    queryset.values_list(component.grouping_field, flat=True)
                    .distinct()
                    .order_by(component.grouping_field)
                )

            # Keep raw keys for grouped_dict lookup; build display labels separately.
            # Otherwise CharField+choices stores "finance" but labels are "Finance" —
            # grouped_dict.get("Finance", 0) is always 0 and stacked bars disappear.
            category_keys = [c for c in category_keys if c is not None]
            try:
                if hasattr(field, "choices") and field.choices:
                    category_display = {}
                    for choice_value, choice_label in field.choices:
                        category_display[choice_value] = force_str(choice_label)
                    category_labels = [
                        force_str(category_display.get(cat, cat))
                        for cat in category_keys
                    ]
                else:
                    category_labels = [force_str(cat) for cat in category_keys]
            except Exception:
                category_labels = [force_str(cat) for cat in category_keys]

            is_relation_name = field.is_relation and hasattr(
                field.remote_field.model, "name"
            )

            secondary_field = (
                resolve_report_field(model, component.secondary_grouping)
                if component.secondary_grouping
                else None
            )
            if not secondary_field:
                return None

            # Determine aggregation for Y-axis: default count, or numeric metric when configured.
            y_metric = (component.y_axis_metric_type or "").strip()
            agg_func = Count
            agg_field_name = "id"
            if y_metric and y_metric != "count":
                try:
                    agg_key, field_name = y_metric.split("__", 1)
                except ValueError:
                    agg_key, field_name = "", ""

                agg_map = {
                    "sum": Sum,
                    "average": Avg,
                    "min": Min,
                    "max": Max,
                }
                if agg_key in agg_map and field_name:
                    agg_func = agg_map[agg_key]
                    agg_field_name = field_name

            if secondary_field.is_relation and hasattr(
                secondary_field.remote_field.model, "name"
            ):
                secondary_values = list(
                    queryset.values_list(
                        f"{component.secondary_grouping}__name", flat=True
                    ).distinct()
                )
            else:
                secondary_values = list(
                    queryset.values_list(
                        component.secondary_grouping, flat=True
                    ).distinct()
                )

            secondary_values = [val for val in secondary_values if val is not None]

            if not secondary_values:
                return None

            series_data = []

            for secondary_value in secondary_values:
                display_value = secondary_value

                if secondary_field.is_relation and hasattr(
                    secondary_field.remote_field.model, "name"
                ):
                    related_obj = secondary_field.remote_field.model.objects.filter(
                        name=secondary_value
                    ).first()
                    if related_obj:
                        display_value = str(related_obj)
                elif isinstance(secondary_field, ForeignKey):
                    related_obj = secondary_field.remote_field.model.objects.filter(
                        pk=secondary_value
                    ).first()
                    if related_obj:
                        display_value = str(related_obj)
                elif hasattr(secondary_field, "choices") and secondary_field.choices:
                    for choice_value, choice_label in secondary_field.choices:
                        if choice_value == secondary_value:
                            display_value = force_str(choice_label)
                            break

                if secondary_field.is_relation and hasattr(
                    secondary_field.remote_field.model, "name"
                ):
                    filter_field = f"{component.secondary_grouping}__name"
                elif isinstance(secondary_field, ForeignKey):
                    filter_field = f"{component.secondary_grouping}_id"
                else:
                    filter_field = component.secondary_grouping

                filtered_queryset = queryset.filter(**{filter_field: secondary_value})

                if is_relation_name:
                    grouped_data = filtered_queryset.values(
                        f"{component.grouping_field}__name"
                    ).annotate(value=agg_func(agg_field_name))
                    grouped_dict = {}
                    for item in grouped_data:
                        k = item[f"{component.grouping_field}__name"]
                        if k is not None:
                            value = item.get("value")
                            grouped_dict[k] = float(value) if value is not None else 0.0
                else:
                    grouped_data = filtered_queryset.values(
                        component.grouping_field
                    ).annotate(value=agg_func(agg_field_name))
                    grouped_dict = {}
                    for item in grouped_data:
                        k = item[component.grouping_field]
                        if k is not None:
                            # Same key type as category_keys from values_list
                            value = item.get("value")
                            grouped_dict[k] = float(value) if value is not None else 0.0

                series_values = []
                for cat_key in category_keys:
                    series_values.append(float(grouped_dict.get(cat_key, 0)))

                series_data.append(
                    {
                        "name": force_str(display_value),
                        "data": series_values,
                    }
                )

            urls = []
            if field.is_relation and hasattr(field.remote_field.model, "name"):
                original_categories = list(
                    queryset.values_list(f"{component.grouping_field}_id", flat=True)
                    .distinct()
                    .order_by(f"{component.grouping_field}__name")
                )
            else:
                original_categories = list(
                    queryset.values_list(component.grouping_field, flat=True)
                    .distinct()
                    .order_by(component.grouping_field)
                )
                original_categories = [
                    cat for cat in original_categories if cat is not None
                ]

            for filter_value in original_categories:
                urls.append(
                    component_filter_url(
                        section_info,
                        conditions,
                        [(component.grouping_field, "exact", filter_value)],
                    )
                )

            return {
                "labels": category_labels,
                "data": [],
                "urls": urls,
                "stackedData": {
                    "categories": category_labels,
                    "series": series_data,
                },
                "labelField": component.grouping_field.replace("_", " ").title(),
                "x_axis_label": x_axis_label,
                "hasMultipleGroups": True,
                "is_condition_based": conditions.exists(),
            }

        except Exception as e:
            messages.error(self.request, e)
            return None

    def get_report_chart_data(self, component):
        """
        Retrieve chart data for report-based components.
        Always uses Count aggregation.
        """
        try:
            report = component.reports
            if not report:
                logger.warning("No report found for component %s", component.id)
                return None

            model = None

            module_name = component.module.model if component.module else None

            model = get_model_by_name(module_name)

            if not model:
                logger.warning(
                    "Model not found for component %s, module: %s",
                    component.id,
                    component.module,
                )
                return None

            if not component.grouping_field:
                logger.warning("No grouping field for component %s", component.id)
                return None

            queryset = apply_report_filters(
                get_queryset_for_module(self.request.user, model), report
            )

            conditions = component.conditions.all().order_by("sequence", "pk")
            queryset = apply_component_conditions(queryset, conditions)
            queryset = annotate_component_virtual_fields(queryset, model, component)

            if queryset.count() == 0:
                logger.warning("Empty queryset for component %s", component.id)
                return None

            field = resolve_report_field(model, component.grouping_field)

            two_group_chart_types = [
                "stacked_vertical",
                "stacked_horizontal",
                "heatmap",
                "sankey",
                "radar",
            ]
            use_two_groupings = component.chart_type in two_group_chart_types and bool(
                component.secondary_grouping
            )

            x_axis_label = (
                component.grouping_field.replace("_", " ").title()
                if component.grouping_field
                else "Category"
            )

            if use_two_groupings:
                logger.info("Processing two-group chart for component %s", component.id)
                return self.get_stacked_chart_data(
                    queryset, component, conditions, field, x_axis_label, model
                )

            if field.is_relation and hasattr(field.remote_field.model, "name"):
                aggregated_data = queryset.values(
                    f"{component.grouping_field}__name",
                    f"{component.grouping_field}_id",
                ).annotate(value=Count("id"))
                field_name = f"{component.grouping_field}__name"
                id_field_name = f"{component.grouping_field}_id"
            else:
                aggregated_data = queryset.values(component.grouping_field).annotate(
                    value=Count("id")
                )
                field_name = component.grouping_field
                id_field_name = None

            labels = []
            data = []
            urls = []
            section_info = get_section_info_for_model(model)

            for item in aggregated_data:
                if field.is_relation and id_field_name:
                    filter_value = item.get(id_field_name)  # Use ID for relations
                    label = item.get(field_name)
                else:
                    filter_value = item.get(field_name)
                    label = filter_value

                try:
                    field_obj = model._meta.get_field(component.grouping_field)
                    if hasattr(field_obj, "choices") and field_obj.choices:
                        for choice_value, choice_label in field_obj.choices:
                            if choice_value == label:
                                label = choice_label
                                break
                except Exception:
                    pass

                if isinstance(label, (list, dict)):
                    label = str(label)
                elif label is None:
                    label = "None"
                else:
                    label = str(label)

                labels.append(label)
                data.append(float(item["value"]) if item["value"] is not None else 0)

                urls.append(
                    component_filter_url(
                        section_info,
                        conditions,
                        [(component.grouping_field, "exact", filter_value)],
                    )
                )

            return {
                "labels": labels,
                "data": data,
                "urls": urls,
                "labelField": component.grouping_field.replace("_", " ").title(),
                "x_axis_label": x_axis_label,
                "is_condition_based": conditions.exists(),
                "is_from_report": True,
                "report_name": report.name,
            }
        except Exception as e:
            logger.error(
                "Failed to generate report chart for component %s: %s",
                component.id,
                e,
                exc_info=True,
            )
            return None

    def get(self, request, *args, **kwargs):
        """
        Handle GET request to render the chart or KPI component.
        Uses ECharts for charts and custom HTML for KPIs with modern card design.
        """
        component_id = kwargs.get("component_id")
        try:
            component = DashboardComponent.objects.get(id=component_id)
            if component.component_type == "kpi":
                kpi_data = get_kpi_data(component, request)
                if not kpi_data:
                    return render(
                        request,
                        "partials/centered_message.html",
                        {"message": "No KPI data available"},
                    )

                bg_colors = [
                    "bg-[#FFF3E0]",  # Light orange
                    "bg-[#E8F5E8]",  # Light green
                    "bg-[#FFE1F4]",  # Light pink
                    "bg-[#E3F2FD]",  # Light blue
                    "bg-[#F3E5F5]",  # Light purple
                    "bg-[#E0F2F1]",  # Light teal
                ]

                icon_colors = [
                    "text-orange-500",  # Orange
                    "text-green-500",  # Green
                    "text-pink-500",  # Pink
                    "text-blue-500",  # Blue
                    "text-purple-500",  # Purple
                    "text-teal-500",  # Teal
                ]

                bg_color = bg_colors[component.id % len(bg_colors)]
                icon_color = icon_colors[component.id % len(icon_colors)]

                formatted_value = f"{int(kpi_data['value']):,}"

                referer = request.META.get("HTTP_REFERER", "")
                is_home_view = "section=home" in referer

                context = {
                    "component_id": component_id,
                    "component_name": component.name,
                    "kpi_url": kpi_data["url"],
                    "section": kpi_data["section"],
                    "formatted_value": formatted_value,
                    "bg_color": bg_color,
                    "icon_color": icon_color,
                    "icon_url": component.icon.url if component.icon else None,
                    "is_home_view": is_home_view,
                    "query_string": request.GET.urlencode(),
                    # the card's menu checks who owns the dashboard
                    "instance": component.dashboard,
                }

                return render(request, "kpi_components.html", context)

            if component.component_type == "chart":
                if component.reports:
                    chart_data = self.get_report_chart_data(component)
                else:
                    chart_data = self.get_chart_data(component)

                if not chart_data:
                    return render(
                        request,
                        "partials/centered_message.html",
                        {"message": "No data available"},
                    )

                conditions = component.conditions.all().order_by("sequence", "pk")
                if conditions.exists():
                    parts = []
                    for index, cond in enumerate(conditions):
                        operator = cond.get_operator_display()
                        text = f"{cond.field} {operator} {cond.value}"
                        if index:
                            text = f"{cond.get_logical_operator_display()} {text}"
                        parts.append(text)
                    condition_text = "Conditions: " + " ".join(parts)
                    chart_data["title"] = {
                        "subtext": condition_text,
                        "subtextStyle": {"fontSize": 12},
                        "bottom": 0,
                    }

                chart_config = {"type": component.chart_type, **chart_data}
                chart_config_json = js_json(chart_config)
                return render(
                    request,
                    "chart/component_chart.html",
                    {
                        "component_id": component.id,
                        "chart_config_json": chart_config_json,
                    },
                )
            return None

        except DashboardComponent.DoesNotExist:
            return render(
                request,
                "partials/centered_message.html",
                {"message": "Component not found"},
            )
        except Exception as e:
            return render(
                request,
                "partials/centered_message.html",
                {"message": f"Error: {e}"},
            )
