"""Forms for dashboards app."""

# Standard library imports
import json
import logging

# Third-party imports (Django)
from django import forms
from django.core.exceptions import NON_FIELD_ERRORS

from horilla.contrib.generics.forms import HorillaModelForm, HorillaSelect

# Local imports
from horilla.contrib.generics.forms.condition_fields import get_model_field_choices

# First party imports (Horilla)
from horilla.urls import reverse_lazy
from horilla.utils.translation import gettext_lazy as _

from .field_choice_helpers import (
    add_current_metric_choice,
    filter_company_column,
    get_column_choices,
    get_displayable_field_choices,
    get_extra_condition_field_choices,
    get_extra_grouping_choices,
    get_metric_choices,
    get_sort_choices,
)
from .model_lookup import (
    get_dashboard_component_models,
    get_model_by_name,
    resolve_model_from_module,
)
from .models import ComponentCriteria, Dashboard, DashboardComponent, DashboardFolder
from .table_extras import has_own_records
from .target_charts import TARGET_CHART_TYPES, has_target_provider
from .utils import NO_VALUE_CONDITION_OPERATORS

# Charts with one value per group, which another chart can divide
RATIO_CHART_TYPES = ("column", "bar", "line", "area")

logger = logging.getLogger(__name__)


SORT_BY_HELP = _(
    "The order the rows are listed in. Clicking a column header sorts by that "
    "column instead"
)


def _columns_widget():
    """The multi-select of a table component's columns."""
    return forms.SelectMultiple(
        attrs={
            "class": "js-example-basic-multiple conditionMultiSelect headselect",
            "id": "id_columns",
            "name": "columns",
            "data-placeholder": _("Add Columns"),
            "tabindex": "-1",
            "aria-hidden": "true",
            "multiple": True,
        }
    )


class DashboardForm(HorillaModelForm):
    """Form for creating and and editing dashboards"""

    field_order = [
        "name",
        "description",
        "folder",
        "is_default",
        "dashboard_owner",
    ]

    class Meta:
        """Meta options for DashboardForm."""

        model = Dashboard
        fields = "__all__"
        exclude = ["favourited_by"]
        widgets = {
            # The Yes/No toggle shows "data_help" as its hint, not help_text.
            "is_default": forms.CheckboxInput(
                attrs={
                    "data_help": _(
                        "Turn this on to show the dashboard on your Home page. Only "
                        "one dashboard can be the default, so your current default is "
                        "turned off."
                    )
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["folder"].queryset = (
            DashboardFolder.objects.all()
            if self.request.user.is_superuser
            else DashboardFolder.objects.filter(folder_owner=self.request.user)
        )


# Chart types drawn from two groupings, so they also need a secondary one.
TWO_GROUP_CHART_TYPES = (
    "stacked_vertical",
    "stacked_horizontal",
    "radar",
    "heatmap",
    "sankey",
)


class DashboardCreateForm(HorillaModelForm):
    """Dashboard Create Form"""

    htmx_field_choices_url = "dashboard:get_module_field_choices"

    def get_extra_choices(self, model, purpose):
        """
        Extra ``(name, label)`` pairs for a field picker, for fields that aren't
        model columns. ``purpose`` is "detail" (table column), "grouping"
        (chart grouping) or "numeric" (metric). Extensions override this.
        """
        return []

    field_order = [
        "name",
        "description",
        "component_type",
        "chart_type",
        "module",
        "grouping_field",
        "secondary_grouping",
        "metric_type",
        "y_axis_metric_type",
        "columns",
        "row_limit",
        "divide_by",
        "target_metric",
        "icon",
        "dashboard",
        "sequence",
        "component_owner",
        "reports",
    ]

    class Meta:
        """Meta class for DashboardCreateForm"""

        model = DashboardComponent
        fields = "__all__"
        help_texts = {
            "grouping_field": _(
                "One bar or slice per value of this field. Pick a date with "
                "(Month), (Quarter) or (Year), a number with (Range), or a related "
                "field such as Stage - Stage Type"
            ),
            "secondary_grouping": _(
                "Splits each bar or slice by a second field (stacked, radar, "
                "heatmap and sankey charts)"
            ),
            "metric_type": _(
                "What the number shows: a count of records, or the sum, average, "
                "minimum or maximum of a number field"
            ),
            "y_axis_metric_type": _(
                "What each bar or slice measures: a count of records, or the sum, "
                "average, minimum or maximum of a number field"
            ),
            "columns": _("The fields shown as the columns of the table"),
        }
        widgets = {
            "component_type": HorillaSelect(
                attrs={
                    "id": "id_component_type",
                }
            ),
            "description": forms.TextInput(
                attrs={"placeholder": _("Enter a short description")}
            ),
        }

    def __init__(self, *args, **kwargs):
        # Read, not pop: the base form takes it too, to build the condition row's
        # field select for this row instead of row 0
        self.row_id = kwargs.get("row_id", "0")
        kwargs["condition_model"] = ComponentCriteria
        self.instance_obj = kwargs.get("instance")
        request = kwargs.get("request")
        self.request = request

        super().__init__(*args, **kwargs)
        self._use_dashboard_widget_view()

        if self.instance_obj and self.instance_obj.pk and self.instance_obj.columns:
            if isinstance(self.instance_obj.columns, str):
                try:
                    parsed = json.loads(self.instance_obj.columns)
                    if isinstance(parsed, list):
                        self.instance_obj.columns = parsed
                except json.JSONDecodeError:
                    pass

        # Get model_name after base class initialization
        model_name = getattr(self, "model_name", None)

        # The model allows a blank module (report-based components), but a
        # component built in this form has nothing to show without one.
        if "module" in self.fields:
            self.fields["module"].required = True

        if "module" in self.fields and request and hasattr(request, "user"):
            user = request.user
            allowed_modules = []

            for module_key, model_cls in get_dashboard_component_models():
                app_label = model_cls._meta.app_label
                meta_model_name = model_cls._meta.model_name

                view_perm = f"{app_label}.view_{meta_model_name}"
                view_own_perm = f"{app_label}.view_own_{meta_model_name}"

                if (
                    user.has_perm(view_perm)
                    or user.has_perm(view_own_perm)
                    or has_own_records(model_cls)
                ):
                    label = model_cls._meta.verbose_name
                    allowed_modules.append((module_key, label))

            if not self.instance_obj or not self.instance_obj.pk:
                self.fields["module"].choices = allowed_modules
                self.fields["module"].initial = ""
            else:
                self.fields["module"].choices = allowed_modules

        def hide_fields(field_list, nullify=False):
            for name in field_list:
                if name in self.fields:
                    self.fields[name].widget = forms.HiddenInput(
                        attrs={"required": False}
                    )
                    if nullify:
                        self.fields[name].initial = None
                        if self.data:
                            self.data = self.data.copy()
                            self.data[name] = None

        # Hide fields based on component_type.
        if (
            hasattr(self, "request")
            and getattr(self.request, "method", "").upper() == "POST"
        ):
            component_type = (
                self.data.get("component_type")
                or self.request.POST.get("component_type")
                or (self.instance_obj.component_type if self.instance_obj else "")
            )

        else:
            component_type = self.request.GET.get("component_type") or (
                self.instance_obj.component_type if self.instance_obj else ""
            )

        nullify_values = (
            self.request.method == "GET" if hasattr(self, "request") else True
        )
        if component_type != "chart":
            # A table keeps the grouping field: it holds the order of its rows
            hide_fields(
                [
                    "chart_type",
                    "secondary_grouping",
                    "y_axis_metric_type",
                    "divide_by",
                    "target_metric",
                    *(["grouping_field"] if component_type != "table_data" else []),
                ],
                nullify=nullify_values,
            )
        else:
            # Hide secondary_grouping unless chart type uses two groupings
            two_group_chart_types = [
                "stacked_vertical",
                "stacked_horizontal",
                "radar",
                "heatmap",
                "sankey",
            ]
            if (
                hasattr(self, "request")
                and getattr(self.request, "method", "").upper() == "POST"
            ):
                chart_type = (
                    self.data.get("chart_type")
                    or self.request.POST.get("chart_type")
                    or (
                        getattr(self.instance_obj, "chart_type", None)
                        if self.instance_obj
                        else ""
                    )
                )
            else:
                chart_type = self.request.GET.get("chart_type") or (
                    getattr(self.instance_obj, "chart_type", None)
                    if self.instance_obj
                    else ""
                )
            if chart_type not in two_group_chart_types:
                hide_fields(["secondary_grouping"], nullify=nullify_values)
            if chart_type not in TARGET_CHART_TYPES:
                hide_fields(["target_metric"], nullify=nullify_values)
            if chart_type not in RATIO_CHART_TYPES:
                hide_fields(["divide_by"], nullify=nullify_values)
            elif "divide_by" in self.fields:
                # the other charts of the same dashboard
                dashboard_id = (
                    self.data.get("dashboard")
                    or self.request.GET.get("dashboard")
                    or getattr(self.instance_obj, "dashboard_id", None)
                )
                others = DashboardComponent.objects.filter(
                    dashboard_id=dashboard_id or None, component_type="chart"
                ).exclude(pk=getattr(self.instance_obj, "pk", None))
                self.fields["divide_by"].queryset = others
            if chart_type == "gauge":
                # one dial for the whole value: nothing to group by
                hide_fields(["grouping_field"], nullify=nullify_values)

        if component_type == "kpi":
            # A KPI tile has no room for a subtitle.
            hide_fields(["description"])

        if component_type != "kpi":
            hide_fields(["icon", "metric_type"], nullify=nullify_values)
        else:
            if "metric_type" in self.fields:
                model = self._resolve_current_model()

                metric_choices = get_metric_choices(
                    model, self.get_extra_choices(model, "numeric") if model else ()
                )

                current_metric = (
                    (self.data.get("metric_type") or "").strip()
                    if hasattr(self, "data")
                    else ""
                )
                if (
                    not current_metric
                    and self.instance_obj
                    and getattr(self.instance_obj, "metric_type", None)
                ):
                    current_metric = (self.instance_obj.metric_type or "").strip()
                if not current_metric:
                    current_metric = (
                        (self.initial.get("metric_type") or "").strip()
                        if hasattr(self, "initial")
                        else ""
                    )

                add_current_metric_choice(metric_choices, current_metric)

                self.fields["metric_type"] = forms.ChoiceField(
                    choices=metric_choices,
                    required=False,
                    initial=current_metric or "count",
                    widget=HorillaSelect(
                        attrs={
                            "id": "id_metric_type",
                            "name": "metric_type",
                        }
                    ),
                )

        # For chart components, provide a y-axis metric selector that mirrors KPI metric choices.
        if component_type == "chart":
            if "y_axis_metric_type" in self.fields:
                model = self._resolve_current_model()

                y_metric_choices = get_metric_choices(
                    model, self.get_extra_choices(model, "numeric") if model else ()
                )

                current_y_metric = (
                    (self.data.get("y_axis_metric_type") or "").strip()
                    if hasattr(self, "data")
                    else ""
                )
                if (
                    not current_y_metric
                    and self.instance_obj
                    and getattr(self.instance_obj, "y_axis_metric_type", None)
                ):
                    current_y_metric = (
                        self.instance_obj.y_axis_metric_type or ""
                    ).strip()
                if not current_y_metric:
                    current_y_metric = (
                        (self.initial.get("y_axis_metric_type") or "").strip()
                        if hasattr(self, "initial")
                        else ""
                    )

                add_current_metric_choice(y_metric_choices, current_y_metric)

                self.fields["y_axis_metric_type"] = forms.ChoiceField(
                    choices=y_metric_choices,
                    required=False,
                    initial=current_y_metric or "count",
                    widget=HorillaSelect(
                        attrs={
                            "id": "id_y_axis_metric_type",
                            "name": "y_axis_metric_type",
                        }
                    ),
                )

                if chart_type in TARGET_CHART_TYPES and "target_metric" in self.fields:
                    # any field of the same records can be the target (Sum, Average...)
                    old = self.fields["target_metric"]
                    self.fields["target_metric"] = forms.ChoiceField(
                        choices=[
                            ("", "---------"),
                            *(c for c in y_metric_choices if c[0] != "count"),
                        ],
                        required=False,
                        label=old.label,
                        help_text=old.help_text,
                        widget=HorillaSelect(
                            attrs={"id": "id_target_metric", "name": "target_metric"}
                        ),
                    )

        if component_type == "table_data":
            hide_fields(
                ["metric_field", "metric_type", "y_axis_metric_type"],
                nullify=nullify_values,
            )
            if "grouping_field" in self.fields:
                self.fields["grouping_field"].label = _("Sort By")
                self.fields["grouping_field"].help_text = SORT_BY_HELP

        if component_type not in ("table_data", "chart"):
            hide_fields(["row_limit"], nullify=True)
        if component_type == "chart" and "row_limit" in self.fields:
            # On a chart the limit keeps the biggest groups ("top 10 accounts")
            self.fields["row_limit"].label = _("Top N")
            self.fields["row_limit"].help_text = _(
                "Show only the groups with the highest values, biggest first"
            )
        if component_type != "table_data":
            hide_fields(["columns"], nullify=True)
        else:
            if "columns" in self.fields:
                if (
                    self.instance_obj
                    and self.instance_obj.pk
                    and self.instance_obj.columns
                ):
                    instance_model_name = None
                    if self.instance_obj.module:
                        instance_model_name = self.instance_obj.module.model

                    if instance_model_name:
                        if isinstance(self.instance_obj.columns, str):
                            if self.instance_obj.columns.startswith("["):
                                columns_list = json.loads(self.instance_obj.columns)
                            else:
                                columns_list = [
                                    col.strip()
                                    for col in self.instance_obj.columns.split(",")
                                    if col.strip()
                                ]
                        else:
                            columns_list = (
                                self.instance_obj.columns
                                if isinstance(self.instance_obj.columns, list)
                                else []
                            )

                        model = get_model_by_name(instance_model_name)

                        if model:
                            column_choices = self._column_choices(model, columns_list)

                            # Recreate the field with choices
                            if self.request.method == "GET":
                                self.fields["columns"] = forms.MultipleChoiceField(
                                    choices=column_choices,
                                    required=False,
                                    widget=_columns_widget(),
                                )

                            # Set the initial value with the saved columns
                            self.initial["columns"] = columns_list
                else:
                    # New instance - set up empty multi-select
                    self.fields["columns"].widget = _columns_widget()

        if "module" in self.fields:
            module_field = self.fields.get("module")
            if module_field and hasattr(module_field.widget, "attrs"):
                module_field.widget.attrs.update(
                    {
                        "hx-get-grouping": reverse_lazy(
                            "dashboard:get_grouping_field_choices"
                        ),
                        "hx-target-grouping": "#id_grouping_field_container",
                        "hx-get-columns": reverse_lazy(
                            "dashboard:get_columns_field_choices"
                        ),
                        "hx-target-columns": "#columns_container",
                        "hx-get-secondary-grouping": reverse_lazy(
                            "dashboard:get_secondary_grouping_field_choices"
                        ),
                        "hx-target-secondary-grouping": "#id_secondary_grouping_container",
                    }
                )

        if self.instance_obj and self.instance_obj.pk and model_name:
            self._initialize_select_fields_for_edit(model_name)
        elif self.instance_obj and self.instance_obj.pk and self.instance_obj.module_id:
            self._initialize_select_fields_for_edit(str(self.instance_obj.module_id))
        else:
            module_value = ""
            if hasattr(self, "data") and self.data:
                module_value = (self.data.get("module") or "").strip()
            if not module_value and hasattr(self, "request"):
                module_value = (self.request.GET.get("module") or "").strip() or (
                    self.request.POST.get("module") or ""
                ).strip()
            if module_value:
                self._initialize_select_fields_for_edit(module_value)

        self._require_fields_for_component_type(component_type)
        # the rows of an edited or re-shown form list the same fields as a new row
        model = self._resolve_current_model()
        field_choices = getattr(self, "condition_field_choices", None) or {}
        if model and len(field_choices.get("field", ())) > 1:
            field_choices["field"] = self._get_model_field_choices(
                model._meta.model_name
            )
        if "field" in field_choices:
            # a saved or just submitted field always stays selectable
            saved = {
                value.strip()
                for key, value in self.data.items()
                if key.startswith("field_") and value
            }
            if self.instance_obj and self.instance_obj.pk:
                saved |= set(
                    self.instance_obj.conditions.values_list("field", flat=True)
                )
            known = {name for name, _label in field_choices["field"]}
            field_choices["field"] = list(field_choices["field"]) + [
                (name, name.replace("__", " - ").replace("_", " ").title())
                for name in sorted(saved - known)
            ]
            if hasattr(self.fields.get("field"), "choices"):
                # the first row's select is the form field itself
                self.fields["field"].choices = field_choices["field"]
        # fields rebuilt above (the select lists) lose the Meta hints
        for name, text in self.Meta.help_texts.items():
            if name in self.fields and not self.fields[name].help_text:
                self.fields[name].help_text = text

    def _require_fields_for_component_type(self, component_type):
        """Mark the fields this component type cannot work without as required.

        Runs last, because earlier steps rebuild some of these fields with
        ``required=False``. A field hidden for the chosen type is skipped.
        """
        needed = []
        if component_type == "chart":
            needed.append("grouping_field")
            chart_type = (
                (self.data.get("chart_type") if self.is_bound else None)
                or self.request.GET.get("chart_type")
                or getattr(self.instance_obj, "chart_type", None)
                or ""
            )
            if chart_type in TWO_GROUP_CHART_TYPES:
                needed.append("secondary_grouping")
        elif component_type == "table_data":
            needed.append("columns")

        for name in needed:
            field = self.fields.get(name)
            if field is not None and not field.widget.is_hidden:
                field.required = True

    def _column_choices(self, model, selected=()):
        """Table column choices for ``model``, as the list views would show them."""
        choices = get_column_choices(model)
        choices.extend(self.get_extra_choices(model, "detail"))
        return filter_company_column(choices, self.request, selected)

    def _resolve_current_model(self):
        """Model the component form currently points at, or None.

        Prefers the saved instance's module (edit flow), then the ``module``
        value submitted with the form or request (create flow).
        """
        module = getattr(self.instance_obj, "module", None)
        if module is not None and getattr(module, "model", None):
            model = get_model_by_name(module.model)
            if model:
                return model

        module_value = (
            (self.data.get("module") or "").strip() if hasattr(self, "data") else ""
        )
        if not module_value and hasattr(self, "request"):
            module_value = (
                self.request.GET.get("module") or self.request.POST.get("module") or ""
            )
        return resolve_model_from_module(module_value)

    def _initialize_select_fields_for_edit(self, model_name):
        """Initialize select fields in edit mode by mimicking HTMX view behavior"""
        try:
            # Get component_type / chart_type to check which fields should be visible
            component_type = self.request.GET.get("component_type") or (
                self.instance_obj.component_type if self.instance_obj else ""
            )
            chart_type = self.request.GET.get("chart_type") or (
                getattr(self.instance_obj, "chart_type", None)
                if self.instance_obj
                else ""
            )

            model = resolve_model_from_module(model_name)

            if not model:
                return

            # A table needs its column choices from the chosen module too. Without
            # this, switching the type to table after picking a module shows an
            # empty Table Columns list (the choices only load on a module change).
            if (
                "columns" in self.fields
                and component_type == "table_data"
                and not isinstance(self.fields["columns"], forms.MultipleChoiceField)
            ):
                saved = self.data.getlist("columns") if self.is_bound else []
                if not saved:
                    saved = getattr(self.instance_obj, "get_columns_list", None) or []
                column_choices = self._column_choices(model, saved)
                self.fields["columns"] = forms.MultipleChoiceField(
                    choices=column_choices,
                    required=False,
                    widget=_columns_widget(),
                )

            # Only initialize grouping_field if component_type is 'chart'
            if (
                "grouping_field" in self.fields
                and component_type == "chart"
                and chart_type != "gauge"
            ):
                grouping_fields = get_displayable_field_choices(model)
                grouping_fields.extend(self.get_extra_choices(model, "grouping"))
                grouping_fields.extend(get_extra_grouping_choices(model))

                current_value = (
                    getattr(self.instance_obj, "grouping_field", "")
                    if self.instance_obj
                    else ""
                )
                self.fields["grouping_field"] = forms.ChoiceField(
                    choices=grouping_fields,
                    required=False,
                    initial=current_value,
                    widget=HorillaSelect(
                        attrs={
                            "id": "id_grouping_field",
                            "name": "grouping_field",
                        }
                    ),
                )

            # A table's "grouping field" is the order its rows come in
            if "grouping_field" in self.fields and component_type == "table_data":
                self.fields["grouping_field"] = forms.ChoiceField(
                    choices=[("", "---------"), *get_sort_choices(model)],
                    required=False,
                    label=_("Sort By"),
                    help_text=SORT_BY_HELP,
                    initial=getattr(self.instance_obj, "grouping_field", "") or "",
                    widget=HorillaSelect(
                        attrs={
                            "id": "id_grouping_field",
                            "name": "grouping_field",
                        }
                    ),
                )

            # Only initialize secondary_grouping if component_type is 'chart'
            # AND the chart type actually supports a second grouping axis.
            two_group_chart_types = [
                "stacked_vertical",
                "stacked_horizontal",
                "radar",
                "heatmap",
                "sankey",
            ]
            if (
                "secondary_grouping" in self.fields
                and component_type == "chart"
                and (chart_type or "") in two_group_chart_types
            ):
                secondary_grouping_fields = get_displayable_field_choices(model)
                secondary_grouping_fields.extend(
                    self.get_extra_choices(model, "grouping")
                )

                if self.instance_obj:
                    current_value = (
                        getattr(self.instance_obj, "secondary_grouping", None) or ""
                    )
                else:
                    current_value = ""
                self.fields["secondary_grouping"] = forms.ChoiceField(
                    choices=secondary_grouping_fields,
                    required=False,
                    initial=current_value,
                    widget=HorillaSelect(
                        attrs={
                            "id": "id_secondary_grouping",
                            "name": "secondary_grouping",
                        }
                    ),
                )

        except Exception as e:
            logger.error("Error initializing select fields for edit: {%s}", e)

    def clean(self):
        """Process columns field and extract condition_rows"""
        cleaned_data = super().clean()
        self._accept_extra_condition_fields()
        self._accept_date_windows()
        self._require_target(cleaned_data)

        # Extract condition_rows using base class method
        if self.condition_fields:
            condition_rows = self._extract_condition_rows()
            cleaned_data["condition_rows"] = condition_rows
            # Conditions are optional: without any, the component counts every
            # record the user can see. Rows missing a field or operator are
            # dropped by the extraction.
            # Everything reported at this point comes from the condition
            # rows, so the template shows it beside them instead of at the top.
            self.condition_errors = [str(error) for error in self.non_field_errors()]

        return cleaned_data

    def _use_dashboard_widget_view(self):
        """Point the condition rows at the dashboard's own value widget view, which
        also knows the date windows (Next 7 Days...)."""
        generic_url = str(reverse_lazy("generics:get_field_value_widget"))
        for name in ("field", "operator"):
            attrs = self.fields[name].widget.attrs if name in self.fields else {}
            if str(attrs.get("hx-get")) == generic_url:
                attrs["hx-get"] = reverse_lazy("dashboard:get_condition_value_widget")

    def _accept_date_windows(self):
        """The generic check asks a value of every operator but its own list of
        value-less ones; a date window (Next 7 Days...) takes none."""
        message = str(_("Value is required when a field and operator are selected."))
        errors = [str(error) for error in self._errors.get(NON_FIELD_ERRORS, [])]
        if message not in errors:
            return
        for key, field in self.data.items():
            if not (key.startswith("field_") and key[6:].isdigit() and field):
                continue
            row_id = key[6:]
            operator = self.data.get(f"operator_{row_id}", "")
            value = self.data.get(f"value_{row_id}", "").strip()
            if operator == "between" and not value:
                value = self.data.get(f"value_start_{row_id}", "").strip()
                value = value or self.data.get(f"value_end_{row_id}", "").strip()
            if operator and operator not in NO_VALUE_CONDITION_OPERATORS and not value:
                return  # a row that really lacks its value
        errors.remove(message)
        if errors:
            self._errors[NON_FIELD_ERRORS] = self.error_class(
                errors, error_class="nonfield"
            )
        else:
            del self._errors[NON_FIELD_ERRORS]

    def _require_target(self, cleaned_data):
        """A chart against a target needs one: a Target Field, or targets from the module."""
        module = cleaned_data.get("module")
        if (
            cleaned_data.get("component_type") == "chart"
            and cleaned_data.get("chart_type") in TARGET_CHART_TYPES
            and not cleaned_data.get("target_metric")
            and module
            and not has_target_provider(resolve_model_from_module(module.model))
        ):
            self.add_error(
                "target_metric",
                _("Pick a target field: this module has no targets of its own"),
            )

    def _get_model_field_choices(self, model_name):
        """Field list of an added condition row: the generic list plus this form's
        extra fields, the same as the first row's picker offers."""
        choices = get_model_field_choices(self, model_name)
        model = resolve_model_from_module(model_name)
        if model:
            existing = {name for name, _label in choices}
            choices += get_extra_condition_field_choices(model, existing)
        return choices

    def _accept_extra_condition_fields(self):
        """Let the module's extra condition fields (``get_extra_condition_field_choices``)
        pass the generic "not one of the available fields" check, which only knows
        the generic list."""
        message = _(
            "Select a valid field. That choice is not one of the available fields."
        )
        errors = [str(error) for error in self._errors.get(NON_FIELD_ERRORS, [])]
        model = self._resolve_current_model()
        if str(message) not in errors or not model:
            return
        allowed = {
            name for name, _l in get_model_field_choices(self, model._meta.model_name)
        } | {name for name, _l in get_extra_condition_field_choices(model, set())}
        submitted = {
            value.strip()
            for key, value in self.data.items()
            if key.startswith("field_") and key[6:].isdigit() and value
        }
        if submitted <= allowed:
            errors.remove(str(message))
            if errors:
                self._errors[NON_FIELD_ERRORS] = self.error_class(
                    errors, error_class="nonfield"
                )
            else:
                del self._errors[NON_FIELD_ERRORS]

    condition_errors = ()

    @property
    def error_summary_count(self):
        """Number of entries in the error summary: failing fields plus the conditions."""
        failing = sum(
            1 for field in self.visible_fields() if self.errors.get(field.name)
        )
        return failing + (1 if self.condition_errors else 0)

    @property
    def other_non_field_errors(self):
        """Form-level errors that are not about the condition rows."""
        return [
            error
            for error in self.non_field_errors()
            if str(error) not in self.condition_errors
        ]

    def clean_columns(self):
        """Clean the columns field to store as JSON list string."""

        component_type = (self.data.get("component_type") or "").strip()
        if not component_type and self.instance_obj:
            component_type = getattr(self.instance_obj, "component_type", "") or ""
        if component_type and component_type != "table_data":
            return ""

        raw_columns = self.data.getlist("columns")
        columns = self.cleaned_data.get("columns")

        if raw_columns:
            columns = raw_columns

        elif isinstance(columns, str):
            columns = [col.strip() for col in columns.split(",") if col.strip()]

        elif not isinstance(columns, (list, tuple)):
            columns = raw_columns if raw_columns else [columns]

        if not columns:
            return ""

        column_list = []
        for col in columns:
            if not col:
                continue
            s = str(col).strip()
            # Avoid nested JSON strings from bad double-submit (preview include)
            if s.startswith("[") and s.endswith("]") and len(s) > 80:
                try:
                    parsed = json.loads(s)
                    if isinstance(parsed, list):
                        column_list.extend(str(x) for x in parsed if x)
                        continue
                except json.JSONDecodeError:
                    pass
            if s and s not in column_list:
                column_list.append(s)

        if not column_list:
            return ""

        return json.dumps(column_list)
