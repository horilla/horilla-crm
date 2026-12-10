"""Condition row widgets of the Add Component form, with the dashboard's own date windows."""

# Third-party imports (Django)
from django.contrib.auth import get_user_model
from django.db import models

# First party imports (Horilla)
from horilla.contrib.generics.views.helpers.condition_widget import (
    GetFieldValueWidgetView,
)
from horilla.urls import reverse
from horilla.utils.html import format_html, format_html_join
from horilla.utils.translation import gettext_lazy as _

# Local imports
from ..models import RELATIVE_DATE_OPERATOR_CHOICES
from ..utils import CURRENT_USER, WINDOW_DATE_OPERATORS


class DashboardFieldValueWidgetView(GetFieldValueWidgetView):
    """
    The generic value widget, plus the date windows (Next 7 Days, In the Past...)
    that only dashboard conditions understand. Those operators take no value, and
    are offered beside the other date operators.
    """

    def _get_operator_oob_html(
        self, row_id, field_name, model_name, condition_model_str, existing_operator
    ):
        html = str(
            super()._get_operator_oob_html(
                row_id, field_name, model_name, condition_model_str, existing_operator
            )
        )
        # the operator select refetches its value box from this view too, for every
        # field (the generic view has no Current User), not only the date ones
        html = html.replace(
            reverse("generics:get_field_value_widget"),
            reverse("dashboard:get_condition_value_widget"),
        )
        # the operator list of date fields ends with the fiscal ones
        if 'value="this_fiscal_year"' not in html:
            return html
        windows = format_html_join(
            "",
            '<option value="{}"{}>{}</option>',
            (
                (value, " selected" if value == existing_operator else "", label)
                for value, label in RELATIVE_DATE_OPERATOR_CHOICES
                if value in WINDOW_DATE_OPERATORS
            ),
        )
        return html.replace(
            '<option value="isnull"', f'{windows}<option value="isnull"', 1
        )

    def _get_value_widget_html(
        self, field_name, model_name, row_id, existing_value="", existing_operator=""
    ):
        if existing_operator in WINDOW_DATE_OPERATORS:
            return self._render_no_value_input(row_id)
        return super()._get_value_widget_html(
            field_name, model_name, row_id, existing_value, existing_operator
        )

    def _get_value_cell_style_html(self, row_id, existing_operator):
        if existing_operator in WINDOW_DATE_OPERATORS:
            existing_operator = "isnull"  # hides the value cell, as for Is Empty
        return super()._get_value_cell_style_html(row_id, existing_operator)

    def _render_relational_field_widget(self, model_field, row_id, existing_value):
        # a field that points to a user also offers "Current User": whoever opens
        # the dashboard, so one component can show everyone their own records
        self._offer_current_user = (
            isinstance(model_field, models.ForeignKey)
            and model_field.related_model is get_user_model()
        )
        try:
            return super()._render_relational_field_widget(
                model_field, row_id, existing_value
            )
        finally:
            self._offer_current_user = False

    def _render_multiselect_input(self, choices, row_id, existing_values=None):
        if getattr(self, "_offer_current_user", False):
            choices = [(CURRENT_USER, _("Current User")), *choices]
        return super()._render_multiselect_input(choices, row_id, existing_values)
