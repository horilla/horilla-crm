"""
End-to-end test: a component built with the Add Component form keeps the
AND/OR of its conditions, and the KPI counts and links accordingly.
"""

# Standard library imports
from unittest import mock
from urllib.parse import parse_qs, urlparse

# Third-party imports (Django)
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in
from django.test import RequestFactory, TestCase
from django.urls import reverse

# First party imports (Horilla)
from horilla.contrib.core.models import Company, HorillaContentType
from horilla.contrib.dashboard.field_choice_helpers import (
    get_column_choices,
    get_date_bucket_choices,
    get_displayable_field_choices,
    get_extra_condition_field_choices,
    get_extra_grouping_choices,
    get_metric_choices,
    get_sort_choices,
    parse_date_bucket,
    parse_number_range,
    parse_sort,
)
from horilla.contrib.dashboard.model_lookup import get_dashboard_component_models
from horilla.contrib.dashboard.models import Dashboard, DashboardComponent
from horilla.contrib.dashboard.utils import CURRENT_USER, resolve_current_user
from horilla.contrib.dashboard.views.chart import DashboardComponentChartView
from horilla.contrib.dashboard.views.dashboard_helper import (
    get_kpi_data,
    get_table_data,
)
from horilla.contrib.utils.middlewares import _thread_local
from horilla_crm.leads.models import Lead, LeadStatus


class ComponentFormOrConditionsTests(TestCase):
    """Add Component form -> saved conditions -> KPI value and drill-down link."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The login-history receiver reads a user agent the test login has none of
        from login_history.models import post_login

        user_logged_in.disconnect(post_login)
        cls.addClassCleanup(user_logged_in.connect, post_login)

    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.company = Company.objects.create(name="Test Co")
        cls.admin = user_model.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pw",
            company=cls.company,
        )
        for first_name in ("Alice", "Bob", "Carol"):
            Lead.objects.create(
                first_name=first_name,
                last_name="Smith",
                email=f"{first_name.lower()}@example.com",
                lead_owner=cls.admin,
                company=cls.company,
            )
        cls.dashboard = Dashboard.objects.create(
            name="Test", dashboard_owner=cls.admin, company=cls.company
        )
        cls.module = HorillaContentType.objects.get(
            app_label=Lead._meta.app_label, model=Lead._meta.model_name
        )

    def post_component(self, rows, **extra):
        """Submit the form with condition ``rows`` of (field, operator, value, logic)."""
        data = {
            "name": "Two leads",
            "component_type": "kpi",
            "module": self.module.pk,
            "metric_type": "count",
            "dashboard": self.dashboard.pk,
            "sequence": 1,
            "component_owner": self.admin.pk,
            "company": self.company.pk,
            **extra,
        }
        for index, (field, operator, value, logic) in enumerate(rows):
            data[f"field_{index}"] = field
            data[f"operator_{index}"] = operator
            if operator == "between":
                # a range posts its two dates, with no single value
                start, _separator, end = value.partition(",")
                data[f"value_start_{index}"] = start
                data[f"value_end_{index}"] = end
            else:
                data[f"value_{index}"] = value
            data[f"logical_operator_{index}"] = logic
        self.client.force_login(self.admin)
        return self.client.post(
            reverse("dashboard:component_create"), data, HTTP_HX_REQUEST="true"
        )

    def test_or_conditions_are_saved_and_counted(self):
        """OR between two first names counts both, and the link says OR too."""
        response = self.post_component(
            [
                ("first_name", "exact", "Alice", "and"),
                ("first_name", "exact", "Bob", "or"),
            ]
        )
        self.assertEqual(response.status_code, 200, response.content[:500])
        component = DashboardComponent.objects.get(name="Two leads")
        self.assertEqual(
            list(component.conditions.values_list("value", "logical_operator")),
            [("Alice", "and"), ("Bob", "or")],
        )

        request = type("R", (), {"user": self.admin, "GET": {}})()
        kpi = get_kpi_data(component, request)
        self.assertEqual(kpi["value"], 2.0)
        params = parse_qs(urlparse(kpi["url"]).query)
        self.assertEqual(params["logic"], ["AND", "OR"])

    def test_records_pending_review_are_not_counted(self):
        """Like the lists, a component leaves out records waiting for review."""
        self.post_component([("first_name", "exact", "Alice", "and")])
        component = DashboardComponent.objects.get(name="Two leads")
        request = type("R", (), {"user": self.admin, "GET": {}})()
        self.assertEqual(get_kpi_data(component, request)["value"], 1.0)

        with mock.patch(
            "horilla.contrib.dashboard.utils.exclude_pending_review_records",
            side_effect=lambda queryset: queryset.none(),
        ):
            self.assertEqual(get_kpi_data(component, request)["value"], 0.0)

    def test_added_condition_row_targets_its_own_value_cell(self):
        """A row added with "Add More" loads its value widget into its own row."""
        self.client.force_login(self.admin)
        response = self.client.get(
            reverse("dashboard:component_create"),
            {"add_condition_row": "1", "row_id": "next", "module": self.module.pk},
            HTTP_HX_REQUEST="true",
        )
        html = response.content.decode()
        self.assertIn('hx-target="#id_value_1_container"', html)
        self.assertNotIn("#id_value_0_container", html)

    def test_added_condition_row_offers_the_extra_fields_too(self):
        """ "Add More" lists the same fields as the first row, flags and related numbers included."""
        self.client.force_login(self.admin)
        html = self.client.get(
            reverse("dashboard:component_create"),
            {"add_condition_row": "1", "row_id": "next", "module": self.module.pk},
            HTTP_HX_REQUEST="true",
        ).content.decode()
        self.assertIn('<option value="is_convert"', html)
        self.assertIn('<option value="lead_status__probability"', html)

    def test_edit_form_keeps_a_saved_extra_field_selected(self):
        """A saved "Lead Stage - Probability" row still shows its field when editing."""
        self.post_component([("lead_status__probability", "gt", "0", "and")])
        component = DashboardComponent.objects.get(name="Two leads")
        html = self.client.get(
            reverse("dashboard:component_update", args=[component.pk]),
            HTTP_HX_REQUEST="true",
        ).content.decode()
        self.assertIn('<option value="lead_status__probability" selected', html)

    def test_between_dates_are_saved(self):
        """A Between condition saves its two dates as "start,end"."""
        response = self.post_component(
            [
                ("first_name", "exact", "Alice", "and"),
                ("created_at", "between", "2026-01-01,2026-01-31", "and"),
            ]
        )
        self.assertEqual(response.status_code, 200, response.content[:500])
        component = DashboardComponent.objects.get(name="Two leads")
        self.assertEqual(
            list(component.conditions.values_list("operator", "value")),
            [("exact", "Alice"), ("between", "2026-01-01,2026-01-31")],
        )

    def test_rows_after_an_error_load_their_own_value_widget(self):
        """With another error, row 1's field select asks for row 1's widget, not row 0's."""
        data = {
            "component_type": "kpi",
            "module": self.module.pk,
            "metric_type": "count",
            "dashboard": self.dashboard.pk,
            "sequence": 1,
            "component_owner": self.admin.pk,
            "company": self.company.pk,
            "field_0": "first_name",
            "operator_0": "exact",
            "value_0": "Alice",
            "logical_operator_0": "and",
            "field_1": "created_at",
            "operator_1": "between",
            "value_start_1": "2026-01-01",
            "value_end_1": "2026-01-31",
            "logical_operator_1": "and",
        }  # no name: the form comes back with its rows
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("dashboard:component_create"), data, HTTP_HX_REQUEST="true"
        )
        html = response.content.decode()
        self.assertIn('hx-target="#id_value_1_container"', html)
        self.assertIn("[name='operator_1']", html)
        # the row keeps its field choices, with the chosen field selected
        row = html.split('name="field_1"', 1)[1].split("</select>", 1)[0]
        self.assertRegex(row, r'<option value="created_at"\s+selected')
        self.assertIn('<option value="first_name"', row)

    def test_table_row_limit(self):
        """A table with a row limit lists only that many rows."""
        response = self.post_component(
            [("last_name", "exact", "Smith", "and")],
            component_type="table_data",
            columns="first_name",
            row_limit=2,
        )
        self.assertEqual(response.status_code, 200, response.content[:500])
        component = DashboardComponent.objects.get(name="Two leads")
        self.assertEqual(component.row_limit, 2)

        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        _model, context = get_table_data(component, request)
        self.assertEqual(context["total_records_count"], 2)

        component.row_limit = None
        _model, context = get_table_data(component, request)
        self.assertEqual(context["total_records_count"], 3)

    def test_a_relative_date_condition_is_saved(self):
        """ "Created At Today" (an operator only dates offer) passes the form's check."""
        response = self.post_component([("created_at", "today", "", "and")])
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertNotIn(b"valid choice for the operator", response.content)
        condition = DashboardComponent.objects.get(name="Two leads").conditions.get()
        self.assertEqual(condition.operator, "today")

    def test_a_date_window_condition_needs_no_value(self):
        """ "Created At Next 7 Days" is saved without a value, and the row offers it."""
        response = self.post_component([("created_at", "next_7_days", "", "and")])
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertNotIn(b"Value is required", response.content)
        condition = DashboardComponent.objects.get(name="Two leads").conditions.get()
        self.assertEqual(condition.operator, "next_7_days")

        widget = self.client.get(
            reverse("dashboard:get_condition_value_widget"),
            {
                "row_id": "0",
                "field_0": "created_at",
                "model_name": "lead",
                "condition_model": "dashboard.componentcriteria",
                "operator_0": "last_7_days",
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertContains(widget, 'value="in_the_past"')
        self.assertContains(widget, 'value="last_7_days" selected')
        self.assertContains(widget, reverse("dashboard:get_condition_value_widget"))
        self.assertContains(widget, 'type="hidden" name="value_0"')

    def test_a_table_loads_every_page_when_scrolled(self):
        """The table shows 10 rows and the next ones on scroll: page 2 is not an error."""
        for index in range(12):
            Lead.objects.create(
                first_name=f"Extra{index}",
                last_name="Smith",
                email=f"extra{index}@example.com",
                lead_owner=self.admin,
                company=self.company,
            )
        self.post_component([], component_type="table_data", columns="first_name")
        component = DashboardComponent.objects.get(name="Two leads")
        pages = []
        for page in ("1", "2"):
            request = RequestFactory().get("/", {"page": page, "section": "x"})
            request.user = self.admin
            request.session = {}
            _model, context = get_table_data(component, request)
            pages.append((len(context["queryset"]), context["has_next"]))
            self.assertEqual(context["search_params"], "section=x")
        self.assertEqual(pages, [(10, True), (5, False)])

    def test_table_is_sorted_by_its_saved_order_before_the_limit(self):
        """ "Sort By Last Name High to Low" with a limit keeps the first rows of that order."""
        for index, last_name in enumerate(("Adams", "Zed", "Moore")):
            Lead.objects.filter(first_name=("Alice", "Bob", "Carol")[index]).update(
                last_name=last_name
            )
        response = self.post_component(
            [],
            component_type="table_data",
            columns="first_name,last_name",
            grouping_field="last_name:desc",
            row_limit=2,
        )
        self.assertEqual(response.status_code, 200, response.content[:500])
        component = DashboardComponent.objects.get(name="Two leads")
        self.assertEqual(component.grouping_field, "last_name:desc")
        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        _model, context = get_table_data(component, request)
        self.assertEqual(
            [lead.last_name for lead in context["queryset"]], ["Zed", "Moore"]
        )

    def test_sort_choices_list_each_plain_column_both_ways(self):
        choices = dict(get_sort_choices(Lead))
        self.assertIn("annual_revenue:desc", choices)
        self.assertIn("annual_revenue:asc", choices)
        self.assertEqual(
            parse_sort(Lead, "annual_revenue:desc"), ("annual_revenue", "desc")
        )
        self.assertEqual(choices["created_at:desc"], "Created At (Descending)")
        self.assertIsNone(parse_sort(Lead, "annual_revenue"))
        self.assertIsNone(parse_sort(Lead, "lead_owner:desc"))

    def test_conditions_can_use_a_flag_and_a_related_number(self):
        """ "Is Converted" (non-editable) and "Lead Stage - Probability" are offered."""
        names = dict(get_extra_condition_field_choices(Lead, set()))
        self.assertIn("is_convert", names)
        self.assertIn("lead_status__probability", names)
        response = self.post_component(
            [
                ("is_convert", "exact", "False", "and"),
                ("lead_status__probability", "gt", "0", "and"),
            ]
        )
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertEqual(
            DashboardComponent.objects.get(name="Two leads").conditions.count(), 2
        )

    def test_fields_explain_themselves(self):
        """A table's Sort By carries a hint behind the "i" icon, like the generic forms."""
        self.client.force_login(self.admin)
        grouping = self.client.get(
            reverse("dashboard:get_grouping_field_choices"),
            {"module": self.module.pk, "component_type": "table_data"},
            HTTP_HX_REQUEST="true",
        ).content.decode()
        self.assertIn("Sort By", grouping)
        self.assertIn("The order the rows are listed in", grouping)

    def test_edit_form_restores_between_dates(self):
        """Editing a component asks for its Between row's widget with the saved dates."""
        self.post_component(
            [
                ("first_name", "exact", "Alice", "and"),
                ("created_at", "between", "2026-01-01,2026-01-31", "and"),
            ]
        )
        component = DashboardComponent.objects.get(name="Two leads")
        html = self.client.get(
            reverse("dashboard:component_update", args=[component.pk]),
            HTTP_HX_REQUEST="true",
        ).content.decode()
        row = html[html.index('id="condition-row-1"') :]
        # The value box is a date input a range does not fit, so the browser would
        # blank it: the saved range goes in the request's own values (escapejs'd)
        self.assertIn('"operator_1": "between"', row)
        self.assertIn("2026\\u002D01\\u002D01,2026\\u002D01\\u002D31", row)

    def test_a_table_can_show_a_number_column(self):
        """Annual Revenue can be a table column, without becoming a chart grouping."""
        Lead.objects.filter(first_name="Alice").update(annual_revenue=5000)
        self.assertIn("annual_revenue", dict(get_column_choices(Lead)))
        self.assertNotIn("annual_revenue", dict(get_displayable_field_choices(Lead)))
        self.assertNotIn("id", dict(get_column_choices(Lead)))

        response = self.post_component(
            [("first_name", "exact", "Alice", "and")],
            component_type="table_data",
            columns=["first_name", "annual_revenue"],
        )
        self.assertEqual(response.status_code, 200, response.content[:500])
        component = DashboardComponent.objects.get(name="Two leads")
        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        _model, context = get_table_data(component, request)
        self.assertEqual(
            [field for _label, field in context["columns"]],
            ["first_name", "annual_revenue"],
        )
        self.assertEqual(context["queryset"][0].annual_revenue, 5000)

    def test_a_current_user_condition_shows_each_viewer_their_own_records(self):
        """ "Lead Owner is Current User" counts the records of whoever opens the dashboard."""
        other = get_user_model().objects.create_superuser(
            username="other",
            email="other@example.com",
            password="pw",
            company=self.company,
        )
        Lead.objects.create(
            first_name="Dan",
            last_name="Smith",
            email="dan@example.com",
            lead_owner=other,
            company=self.company,
        )
        response = self.post_component([("lead_owner", "exact", CURRENT_USER, "and")])
        self.assertEqual(response.status_code, 200, response.content[:500])
        component = DashboardComponent.objects.get(name="Two leads")

        for user, expected in ((self.admin, 3.0), (other, 1.0)):
            request = RequestFactory().get("/")
            request.user = user
            _thread_local.request = request
            self.addCleanup(setattr, _thread_local, "request", None)
            kpi = get_kpi_data(component, request)
            self.assertEqual(kpi["value"], expected)
            # the list the KPI opens is narrowed to the same user
            self.assertEqual(
                parse_qs(urlparse(kpi["url"]).query)["value"], [str(user.pk)]
            )
        # the saved condition keeps the marker, not one user's id
        self.assertEqual(component.conditions.get().value, CURRENT_USER)

        # nobody signed in: never everyone's records
        _thread_local.request = None
        self.assertEqual(resolve_current_user(CURRENT_USER), "0")
        self.assertEqual(resolve_current_user(f"5,{CURRENT_USER}"), "5,0")

    def test_the_value_box_of_a_user_field_offers_current_user(self):
        self.client.force_login(self.admin)
        params = {
            "row_id": "0",
            "field_0": "lead_owner",
            "model_name": "lead",
            "condition_model": "dashboard.componentcriteria",
            "operator_0": "exact",
        }
        widget = self.client.get(
            reverse("dashboard:get_condition_value_widget"),
            params,
            HTTP_HX_REQUEST="true",
        )
        self.assertContains(widget, f'<option value="{CURRENT_USER}"')
        # changing the operator refetches the value box from this same view, not the
        # generic one, so the box keeps offering Current User
        self.assertContains(widget, reverse("dashboard:get_condition_value_widget"))
        self.assertNotContains(widget, reverse("generics:get_field_value_widget"))
        # a field that is not about users does not
        widget = self.client.get(
            reverse("dashboard:get_condition_value_widget"),
            {**params, "field_0": "lead_status"},
            HTTP_HX_REQUEST="true",
        )
        self.assertNotContains(widget, CURRENT_USER)

    def test_a_review_table_offers_the_record_column_and_the_review_button(self):
        from horilla.contrib.process.reviews.models import ReviewJob

        self.assertIn("record", dict(get_column_choices(ReviewJob)))
        module = HorillaContentType.objects.get(
            app_label=ReviewJob._meta.app_label, model=ReviewJob._meta.model_name
        )
        component = DashboardComponent.objects.create(
            name="Reviews",
            component_type="table_data",
            module=module,
            columns='["status", "record"]',
            dashboard=self.dashboard,
            component_owner=self.admin,
            company=self.company,
        )
        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        _model, context = get_table_data(component, request)
        self.assertEqual(
            [field for _label, field in context["columns"]],
            ["get_status_display", "record"],
        )
        self.assertEqual(
            [str(action["action"]) for action in context["visible_actions"]], ["Review"]
        )

        # a model that registered nothing keeps showing no row actions
        component.module = self.module
        component.columns = '["first_name"]'
        _model, context = get_table_data(component, request)
        self.assertEqual(context["visible_actions"], [])

    def test_a_model_can_hand_a_user_only_their_own_records(self):
        """A model with ``own_records`` is offered to every user, who then reads only those."""
        from horilla.contrib.dashboard import table_extras
        from horilla.contrib.dashboard.forms import DashboardCreateForm

        plain = get_user_model().objects.create_user(
            username="plain",
            email="plain@example.com",
            password="pw",
            company=self.company,
        )
        request = RequestFactory().get("/")
        request.user = plain
        request.session = {}
        form = DashboardCreateForm(request=request)
        self.assertNotIn("lead", [key for key, _label in form.fields["module"].choices])
        self.assertEqual(table_extras.get_component_queryset(plain, Lead).count(), 0)

        extras = {
            Lead: {
                "columns": [],
                "actions": [],
                "own_records": lambda user, qs: qs.filter(first_name="Alice"),
            }
        }
        with mock.patch.dict(table_extras._EXTRAS, extras):
            form = DashboardCreateForm(request=request)
            self.assertIn(
                "lead", [key for key, _label in form.fields["module"].choices]
            )
            self.assertEqual(
                [
                    lead.first_name
                    for lead in table_extras.get_component_queryset(plain, Lead)
                ],
                ["Alice"],
            )
            component = DashboardComponent.objects.create(
                name="Mine",
                component_type="table_data",
                module=self.module,
                columns='["first_name"]',
                dashboard=self.dashboard,
                component_owner=self.admin,
                company=self.company,
            )
            _model, context = get_table_data(component, request)
            self.assertEqual(context["total_records_count"], 1)


class StageFunnelTests(TestCase):
    """A funnel of stages counts the records that reached each stage, not those sitting there."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Test Co")
        cls.admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pw",
            company=cls.company,
        )
        statuses = [
            LeadStatus.objects.create(
                name=name,
                order=order,
                probability=10,  # a 0% stage is saved as a lost one
                stage_type="open",
                company=cls.company,
            )
            for order, name in enumerate(("New", "Contacted", "Qualified"), start=1)
        ]
        # one lead sits in each stage
        for index, status in enumerate(statuses):
            Lead.objects.create(
                first_name=f"Lead{index}",
                last_name="Smith",
                email=f"lead{index}@example.com",
                lead_owner=cls.admin,
                company=cls.company,
                lead_status=status,
            )
        dashboard = Dashboard.objects.create(
            name="Test", dashboard_owner=cls.admin, company=cls.company
        )
        cls.module = HorillaContentType.objects.get(
            app_label=Lead._meta.app_label, model=Lead._meta.model_name
        )
        cls.dashboard = dashboard

    def funnel(self, **extra):
        component = DashboardComponent.objects.create(
            **{
                "dashboard": self.dashboard,
                "name": "Leads by stage",
                "component_type": "chart",
                "chart_type": "funnel",
                "module": self.module,
                "grouping_field": "lead_status",
                "company": self.company,
                "component_owner": self.admin,
                **extra,
            }
        )
        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        view = DashboardComponentChartView()
        view.request = request
        return view.get_chart_data(component)

    def test_a_funnel_counts_a_record_at_every_stage_it_reached(self):
        data = self.funnel()
        self.assertEqual(data["labels"], ["New", "Contacted", "Qualified"])
        self.assertEqual(data["data"], [3.0, 2.0, 1.0])
        # the link opens the list at that stage
        self.assertIn("field=lead_status", data["urls"][0])

    def test_other_chart_types_count_each_stage_on_its_own(self):
        data = self.funnel(chart_type="column")
        self.assertEqual(sorted(data["data"]), [1.0, 1.0, 1.0])

    def test_a_chart_can_group_by_a_field_of_the_related_stage(self):
        """Group by "Lead Stage - Stage Type": one bar per type, not per stage."""
        data = self.funnel(
            chart_type="column", grouping_field="lead_status__stage_type"
        )
        self.assertEqual(data["data"], [3.0])
        self.assertEqual(data["labels"], ["Open"])
        self.assertIn("lead_status__stage_type", data["urls"][0])

    def test_a_number_can_be_grouped_into_ranges(self):
        for lead, revenue in zip(Lead.objects.order_by("pk"), (5000, 15000, 120000)):
            Lead.objects.filter(pk=lead.pk).update(annual_revenue=revenue)
        data = self.funnel(chart_type="column", grouping_field="annual_revenue:range")
        # round 50,000-wide ranges: 5,000 and 15,000 | none | 120,000
        self.assertEqual(data["data"], [2.0, 0.0, 1.0])
        self.assertEqual(data["labels"][0], "0 - 50.00K")
        params = parse_qs(urlparse(data["urls"][0]).query)
        self.assertEqual(params["operator"], ["gte", "lt"])

    def test_the_form_offers_ranges_and_related_groupings(self):
        choices = dict(get_extra_grouping_choices(Lead))
        self.assertIn("annual_revenue:range", choices)
        self.assertIn("lead_status__stage_type", choices)
        self.assertEqual(
            parse_number_range(Lead, "annual_revenue:range"), "annual_revenue"
        )
        self.assertIsNone(parse_number_range(Lead, "first_name:range"))

    def test_review_jobs_bookings_and_targets_can_be_a_component_module(self):
        names = {model.__name__ for _key, model in get_dashboard_component_models()}
        self.assertLessEqual({"ReviewJob", "Booking", "ForecastTarget"}, names)

    def test_a_target_can_be_summed_per_owner_for_the_current_period(self):
        """ "Targets by Owner": Sum of Target Amount by Assigned To, for the current period."""
        from horilla_crm.forecast.models import ForecastTarget

        self.assertIn(
            "assigned_to", dict(get_displayable_field_choices(ForecastTarget))
        )
        conditions = dict(get_extra_condition_field_choices(ForecastTarget, set()))
        self.assertIn("period__is_current", conditions)
        metrics = dict(get_metric_choices(ForecastTarget, ()))
        self.assertIn("sum__target_amount", metrics)


class DateBucketTests(TestCase):
    """A chart can group a date field by month, quarter or year."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Test Co")
        cls.admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pw",
            company=cls.company,
        )
        # two leads in January, none in February, one in March
        for index, created in enumerate(("2026-01-05", "2026-01-20", "2026-03-10")):
            lead = Lead.objects.create(
                first_name=f"Lead{index}",
                last_name="Smith",
                email=f"lead{index}@example.com",
                lead_owner=cls.admin,
                company=cls.company,
            )
            Lead.objects.filter(pk=lead.pk).update(
                created_at=f"{created} 12:00:00+00:00"
            )
        cls.dashboard = Dashboard.objects.create(
            name="Test", dashboard_owner=cls.admin, company=cls.company
        )
        cls.module = HorillaContentType.objects.get(
            app_label=Lead._meta.app_label, model=Lead._meta.model_name
        )

    def test_a_window_condition_shows_its_empty_months_too(self):
        """ "Last 6 Months" charts July to December, even for the months with no record."""
        from datetime import date

        from horilla.contrib.dashboard.models import ComponentCriteria
        from horilla.contrib.dashboard.utils import (
            _window_range,
            date_bucket_chart_data,
        )

        conditions = [ComponentCriteria(field="created_at", operator="last_6_months")]
        component = DashboardComponent(metric_type="count")
        with mock.patch(
            "horilla.contrib.dashboard.utils.timezone.localdate",
            return_value=date(2026, 12, 10),
        ):
            self.assertEqual(
                _window_range(conditions, "created_at"),
                (date(2026, 7, 1), date(2026, 12, 31)),
            )
            # a window with no start (In the Past) adds nothing
            past = [ComponentCriteria(field="created_at", operator="in_the_past")]
            self.assertEqual(_window_range(past, "created_at"), (None, None))
            data = date_bucket_chart_data(
                Lead.objects.none(), component, conditions, "created_at", "month"
            )
        self.assertEqual(
            data["labels"],
            ["Jul 2026", "Aug 2026", "Sep 2026", "Oct 2026", "Nov 2026", "Dec 2026"],
        )

    def chart(self, grouping_field, **extra):
        component = DashboardComponent.objects.create(
            dashboard=self.dashboard,
            name="Leads over time",
            component_type="chart",
            chart_type="line",
            module=self.module,
            grouping_field=grouping_field,
            company=self.company,
            component_owner=self.admin,
            **extra,
        )
        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        view = DashboardComponentChartView()
        view.request = request
        return view.get_chart_data(component)

    def test_month_grouping_lists_every_month_in_order(self):
        data = self.chart("created_at:month")
        self.assertEqual(data["labels"], ["Jan 2026", "Feb 2026", "Mar 2026"])
        self.assertEqual(data["data"], [2.0, 0.0, 1.0])

    def test_week_grouping_starts_each_week_on_monday(self):
        data = self.chart("created_at:week")
        self.assertEqual(len(data["labels"]), 10)
        self.assertEqual((data["labels"][0], data["labels"][-1]), ("05 Jan", "09 Mar"))
        self.assertEqual(
            (data["data"][0], data["data"][2], data["data"][-1]), (1, 1, 1)
        )

    def test_quarter_and_year_grouping(self):
        quarter = self.chart("created_at:quarter")
        self.assertEqual(quarter["labels"], ["Q1 2026"])
        self.assertEqual(quarter["data"], [3.0])
        self.assertEqual(self.chart("created_at:year")["labels"], ["2026"])

    def test_a_period_links_to_the_list_for_its_dates(self):
        params = parse_qs(urlparse(self.chart("created_at:month")["urls"][0]).query)
        self.assertEqual(params["field"], ["created_at"])
        self.assertEqual(params["operator"], ["between"])
        self.assertEqual(params["start_value"], ["2026-01-01"])
        self.assertEqual(params["end_value"], ["2026-01-31"])

    def test_the_form_offers_the_periods_of_each_date_field(self):
        choices = dict(get_date_bucket_choices(Lead))
        self.assertEqual(choices["created_at:month"], "Created At (Month)")
        self.assertEqual(
            parse_date_bucket(Lead, "created_at:year"), ("created_at", "year")
        )
        self.assertIsNone(parse_date_bucket(Lead, "first_name:month"))
        self.assertIsNone(parse_date_bucket(Lead, "created_at"))

    def test_a_chart_can_show_only_its_top_groups(self):
        """ "Top 1" keeps the group with the most records (Smith has two)."""
        Lead.objects.filter(first_name="Lead2").update(last_name="Jones")
        self.assertCountEqual(self.chart("last_name")["labels"], ["Smith", "Jones"])
        self.assertEqual(self.chart("last_name", row_limit=1)["labels"], ["Smith"])


class TargetChartTests(TestCase):
    """A chart type can compare the component's value with a target a module provides."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Test Co")
        cls.admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pw",
            company=cls.company,
        )
        for index, (created, revenue) in enumerate(
            (("2026-01-05", 100), ("2026-03-10", 200))
        ):
            lead = Lead.objects.create(
                first_name=f"Lead{index}",
                last_name="Smith",
                email=f"lead{index}@example.com",
                lead_owner=cls.admin,
                company=cls.company,
                annual_revenue=revenue,
            )
            Lead.objects.filter(pk=lead.pk).update(
                created_at=f"{created} 12:00:00+00:00"
            )
        cls.dashboard = Dashboard.objects.create(
            name="Test", dashboard_owner=cls.admin, company=cls.company
        )
        cls.module = HorillaContentType.objects.get(
            app_label=Lead._meta.app_label, model=Lead._meta.model_name
        )

    def setUp(self):
        from datetime import date
        from decimal import Decimal

        from horilla.contrib.dashboard import target_charts

        target = target_charts.Target(
            total=Decimal("1000"),
            start=date(2026, 1, 1),
            end=date(2026, 12, 31),
            label="FY 2026",
            by_owner={self.admin.pk: Decimal("600")},
        )
        target_charts.register_target_provider(Lead, lambda user: target)
        self.addCleanup(target_charts._PROVIDERS.pop, Lead, None)
        self.target_charts = target_charts

    def chart(self, chart_type, grouping_field="", **extra):
        component = DashboardComponent.objects.create(
            dashboard=self.dashboard,
            name="Against target",
            component_type="chart",
            chart_type=chart_type,
            module=self.module,
            grouping_field=grouping_field,
            y_axis_metric_type="sum__annual_revenue",
            company=self.company,
            component_owner=self.admin,
            **extra,
        )
        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        view = DashboardComponentChartView()
        view.request = request
        return view.get_chart_data(component)

    def test_a_gauge_shows_the_percent_of_the_target_reached(self):
        data = self.chart("gauge")
        self.assertEqual(data["data"], [30])  # 300 of 1,000
        self.assertIn("target", data["labels"][0])

    def test_target_vs_achieved_pairs_each_owner_with_a_target(self):
        data = self.chart("clustered_column", "lead_owner")
        series = data["stackedData"]["series"]
        self.assertEqual(series[0]["data"][0]["value"], 600.0)  # the owner's target
        self.assertEqual(series[1]["data"][0]["value"], 300.0)  # what they reached

    def test_cumulative_adds_up_against_a_pro_rated_target(self):
        data = self.chart("multi_line", "created_at:month")
        series = data["stackedData"]["series"]
        # one step for every month of the target's year, not only months with leads
        self.assertEqual(len(series[0]["data"]), 12)
        self.assertEqual(
            [p["value"] for p in series[0]["data"][:3]], [100.0, 100.0, 300.0]
        )
        # the target line rises evenly: 31 of 365 days by the end of January
        self.assertAlmostEqual(series[1]["data"][0]["value"], 1000 * 31 / 365, places=1)

    def test_stacked_column_puts_the_groups_against_the_target_line(self):
        data = self.chart("stacked_target", "last_name")
        stacked = data["stackedData"]
        self.assertEqual(stacked["target"], 1000.0)
        self.assertEqual(stacked["series"][0]["name"], "Smith")
        self.assertEqual(stacked["series"][0]["data"][0]["value"], 300.0)

    def test_a_field_of_the_same_records_can_be_the_target(self):
        self.target_charts._PROVIDERS.pop(Lead)
        field = {"target_metric": "max__annual_revenue"}  # the biggest lead: 200
        self.assertEqual(self.chart("gauge", **field)["data"], [150])  # 300 of 200
        clustered = self.chart("clustered_column", "last_name", **field)
        series = clustered["stackedData"]["series"]
        self.assertEqual(
            [series[0]["data"][0]["value"], series[1]["data"][0]["value"]],
            [200.0, 300.0],
        )
        # each bar is called by its field, not "Target" and "Achieved"
        self.assertEqual(
            [series[0]["name"], series[1]["name"]],
            ["Maximum of Annual Revenue", "Annual Revenue"],
        )
        stacked = self.chart("stacked_target", "last_name", **field)
        self.assertEqual(stacked["stackedData"]["target"], 200.0)
        cumulative = self.chart("multi_line", "created_at:month", **field)
        plan = cumulative["stackedData"]["series"][1]["data"]
        self.assertEqual(plan[-1]["value"], 200.0)  # reached at the end of the range

    def test_the_form_offers_the_fields_of_the_module_as_the_target(self):
        from login_history.models import post_login

        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.client.force_login(self.admin)
        response = self.client.get(
            reverse("dashboard:component_create"),
            {
                "component_type": "chart",
                "chart_type": "gauge",
                "module": self.module.pk,
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertContains(response, 'id="id_target_metric"')
        self.assertContains(response, "Maximum of Annual Revenue")
        data = {
            "name": "Against target",
            "component_type": "chart",
            "chart_type": "gauge",
            "module": self.module.pk,
            "dashboard": self.dashboard.pk,
            "sequence": 1,
            "component_owner": self.admin.pk,
            "target_metric": "max__annual_revenue",
        }
        self.target_charts._PROVIDERS.pop(Lead)
        self.client.post(
            reverse("dashboard:component_create"), data, HTTP_HX_REQUEST="true"
        )
        self.assertEqual(
            DashboardComponent.objects.get().target_metric, "max__annual_revenue"
        )

    def test_the_form_asks_for_a_target_when_the_module_has_none(self):
        from login_history.models import post_login

        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.target_charts._PROVIDERS.pop(Lead)
        self.client.force_login(self.admin)
        data = {
            "name": "Against target",
            "component_type": "chart",
            "chart_type": "gauge",
            "module": self.module.pk,
            "dashboard": self.dashboard.pk,
            "sequence": 1,
            "component_owner": self.admin.pk,
        }
        url = reverse("dashboard:component_create")
        response = self.client.post(url, data, HTTP_HX_REQUEST="true")
        self.assertContains(response, "Pick a target field")
        data["target_metric"] = "max__annual_revenue"
        self.client.post(url, data, HTTP_HX_REQUEST="true")
        self.assertEqual(
            DashboardComponent.objects.get().target_metric, "max__annual_revenue"
        )

    def test_a_chart_can_be_divided_by_another_chart(self):
        def component(name, y_axis, **extra):
            return DashboardComponent.objects.create(
                dashboard=self.dashboard,
                name=name,
                component_type="chart",
                chart_type="column",
                module=self.module,
                grouping_field="last_name",
                y_axis_metric_type=y_axis,
                company=self.company,
                component_owner=self.admin,
                **extra,
            )

        count = component("Leads", "count", is_active=False)
        revenue = component("Revenue", "sum__annual_revenue", divide_by=count)
        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        view = DashboardComponentChartView()
        view.request = request
        data = view.get_chart_data(revenue)
        self.assertEqual(data["labels"], ["Smith"])
        self.assertEqual(data["data"], [150.0])  # 300 revenue over 2 leads
        self.assertEqual(data["labelField"], "Revenue ÷ Leads")

    def test_no_target_means_no_chart(self):
        self.target_charts._PROVIDERS.pop(Lead)
        self.assertIsNone(self.chart("gauge"))

    def test_every_target_chart_type_has_a_preview(self):
        from login_history.models import post_login

        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.client.force_login(self.admin)
        for chart_type in self.target_charts.TARGET_CHART_TYPES:
            response = self.client.get(
                reverse("dashboard:preview_chart"),
                {"component_type": "chart", "chart_type": chart_type},
                HTTP_HX_REQUEST="true",
            )
            self.assertContains(response, f"preview-chart-{chart_type}")

    def test_the_form_offers_the_target_chart_types(self):
        types = dict(DashboardComponent.CHART_TYPES)
        self.assertLessEqual(
            {"gauge", "clustered_column", "multi_line", "stacked_target"}, set(types)
        )
