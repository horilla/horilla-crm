"""
Tests for what a dashboard component groups, filters and is called: names instead of
ids, "Not Equals" with several values, one series per value, dates in the user's
calendar, and labels in the user's language.
"""

# Standard library imports
from datetime import date, timedelta
from unittest import mock

# Third-party imports (Django)
from django.test import RequestFactory, TestCase

# First party imports (Horilla)
from horilla.auth.models import User
from horilla.contrib.activity.filters import ActivityFilter
from horilla.contrib.activity.models import Activity
from horilla.contrib.core.models import Company, HorillaContentType
from horilla.contrib.dashboard.field_choice_helpers import (
    get_extra_grouping_choices,
    get_grouping_label,
    get_metric_choices,
)
from horilla.contrib.dashboard.models import (
    ComponentCriteria,
    Dashboard,
    DashboardComponent,
)
from horilla.contrib.dashboard.target_charts import _metric_name
from horilla.contrib.dashboard.utils import (
    apply_component_conditions,
    date_bucket_series,
)
from horilla.contrib.dashboard.views.chart import DashboardComponentChartView
from horilla.contrib.dashboard.views.dashboard_helper import get_kpi_data
from horilla.contrib.generics.formatting import DateTimeFormatter
from horilla.db.models import Avg, Count
from horilla.utils.translation import override
from horilla.web import QueryDict
from horilla_crm.accounts.models import Account
from horilla_crm.opportunities.models import Opportunity, OpportunityStage


class ActivityComponentTestCase(TestCase):
    """Activities of two owners in every status, and components that show them."""

    STATUSES = ("not_started", "in_progress", "completed", "cancelled")

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Test Co")
        cls.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pw",
            first_name="Ada",
            last_name="Admin",
            company=cls.company,
        )
        cls.other = User.objects.create(
            username="bob", first_name="Bob", last_name="Other", company=cls.company
        )
        # Two of each owner and status, each created on its own day
        for index in range(16):
            activity = Activity.objects.create(
                subject=f"Activity {index}",
                activity_type="task",
                status=cls.STATUSES[index % 4],
                owner=(cls.admin, cls.other)[index // 4 % 2],
                company=cls.company,
            )
            Activity.objects.filter(pk=activity.pk).update(
                created_at=f"{date(2026, 1, 1) + timedelta(days=index)} 12:00:00+00:00"
            )
        cls.dashboard = Dashboard.objects.create(
            name="Test", dashboard_owner=cls.admin, company=cls.company
        )
        cls.module = HorillaContentType.objects.get(
            app_label="activity", model="activity"
        )

    def component(self, conditions=(), **fields):
        """A saved component of the activities, with ``(field, operator, value)`` rows."""
        fields = {
            "name": "Activities",
            "component_type": "chart",
            "chart_type": "column",
            "module": self.module,
            **fields,
        }
        component = DashboardComponent.objects.create(
            dashboard=self.dashboard,
            company=self.company,
            component_owner=self.admin,
            **fields,
        )
        for sequence, (field, operator, value) in enumerate(conditions, start=1):
            ComponentCriteria.objects.create(
                component=component,
                field=field,
                operator=operator,
                value=value,
                sequence=sequence,
            )
        return component

    def request(self):
        """A request of the admin, as the component views get it."""
        request = RequestFactory().get("/")
        request.user = self.admin
        request.session = {}
        return request

    def chart(self, conditions=(), **fields):
        """The data the chart of a component is drawn from."""
        view = DashboardComponentChartView()
        view.request = self.request()
        return view.get_chart_data(self.component(conditions, **fields))

    def listed(self, url):
        """The activities the list page shows for a component's link."""
        data = QueryDict(url.partition("?")[2])
        return ActivityFilter(
            data=data, queryset=Activity.objects.all(), request=self.request()
        ).qs


class ConditionTests(ActivityComponentTestCase):
    """Conditions with several values, and by calendar period."""

    def test_not_equals_with_several_values_leaves_each_of_them_out(self):
        """Neither of the two statuses is counted."""
        conditions = [("status", "ne", "completed,cancelled")]
        kpi = get_kpi_data(
            self.component(conditions, component_type="kpi", metric_type="count"),
            self.request(),
        )
        self.assertEqual(kpi["value"], 8)
        self.assertEqual(self.listed(kpi["url"]).count(), 8)
        chart = self.chart(conditions, grouping_field="status")
        self.assertEqual(sorted(chart["labels"]), ["In Progress", "Not Started"])

    def test_not_equals_with_several_owners(self):
        """The same for a relation field."""
        owners = f"{self.admin.pk}, {self.other.pk}"
        rows = [ComponentCriteria(field="owner", operator="ne", value=owners)]
        self.assertFalse(
            apply_component_conditions(Activity.objects.all(), rows).exists()
        )

    def test_not_equals_with_one_value_still_works(self):
        """A single value is excluded as before."""
        rows = [ComponentCriteria(field="status", operator="ne", value="completed")]
        self.assertEqual(
            apply_component_conditions(Activity.objects.all(), rows).count(), 12
        )

    def test_a_date_window_opens_the_records_it_counted(self):
        """The list page does not know the windows, so the link carries their dates."""
        with mock.patch("horilla.utils.timezone.localdate") as today:
            today.return_value = date(2026, 1, 8)
            for operator, expected in (
                ("next_7_days", 8),
                ("last_7_days", 8),
                ("last_6_months", 16),
                ("in_the_past", 7),
                ("until_next_7_days", 15),
            ):
                kpi = get_kpi_data(
                    self.component(
                        [("created_at", operator, "")],
                        component_type="kpi",
                        metric_type="count",
                    ),
                    self.request(),
                )
                self.assertEqual(kpi["value"], expected, operator)
                self.assertEqual(self.listed(kpi["url"]).count(), expected, operator)

    def test_this_week_and_this_month_follow_the_calendar_of_the_formatter(self):
        """An extension that changes the calendar changes the conditions with it."""

        def period_bounds(_self, period, day, *, user=None):
            """Periods of a made-up calendar."""
            if period not in ("week", "month"):
                return None, None
            days = {"week": 2, "month": 4}[period]
            return day, day + timedelta(days=days - 1)

        for operator, expected in (("this_week", 2), ("this_month", 4)):
            component = self.component(
                [("created_at", operator, "")],
                component_type="kpi",
                metric_type="count",
            )
            with (
                mock.patch.object(DateTimeFormatter, "period_bounds", period_bounds),
                mock.patch(
                    "horilla.contrib.core.services.relative_dates.timezone.localdate",
                    return_value=date(2026, 1, 3),
                ),
                override("en"),
            ):
                self.assertEqual(
                    get_kpi_data(component, self.request())["value"], expected
                )


class GroupingTests(ActivityComponentTestCase):
    """What the groups of a chart are, and what they are called."""

    def test_an_owner_as_the_first_grouping_shows_names(self):
        """A stacked chart names the users, not their ids."""
        for chart_type in ("stacked_vertical", "stacked_horizontal", "heatmap"):
            data = self.chart(
                chart_type=chart_type,
                grouping_field="owner",
                secondary_grouping="status",
            )
            self.assertEqual(
                data["stackedData"]["categories"], [str(self.admin), str(self.other)]
            )
            # each category still opens the records of its own owner
            for url, owner in zip(data["urls"], (self.admin, self.other)):
                self.assertEqual(
                    set(self.listed(url).values_list("owner", flat=True)), {owner.pk}
                )

    def test_each_second_group_is_one_series(self):
        """The model's own ordering must not repeat a value for every record."""
        self.assertTrue(Opportunity._meta.ordering)
        stage = OpportunityStage.objects.create(
            name="Open",
            order=1,
            probability=50,
            stage_type="open",
            company=self.company,
        )
        account = Account.objects.create(
            name="Acme", account_owner=self.admin, company=self.company
        )
        for index in range(8):
            Opportunity.objects.create(
                name=f"Deal {index}",
                owner=(self.admin, self.other)[index % 2],
                opportunity_type=("new_business", "existing_business")[index // 2 % 2],
                account=account,
                stage=stage,
                close_date=date(2026, 1, 1),
                company=self.company,
            )
        module = HorillaContentType.objects.get(
            app_label="opportunities", model="opportunity"
        )
        for second, names in (
            ("owner", [str(self.admin), str(self.other)]),
            ("stage", ["Open"]),
        ):
            data = self.chart(
                module=module,
                chart_type="stacked_vertical",
                grouping_field="opportunity_type",
                secondary_grouping=second,
            )
            series = data["stackedData"]["series"]
            self.assertEqual([item["name"] for item in series], names)
            each = 4.0 / len(names)
            self.assertTrue(all(item["data"] == [each, each] for item in series))

    def test_each_period_opens_exactly_the_records_it_counted(self):
        """A bar's link lists as many records as the bar shows."""
        for period in ("week", "month", "quarter", "year"):
            data = self.chart(grouping_field=f"created_at:{period}")
            self.assertEqual(sum(data["data"]), 16)
            self.assertEqual(
                [self.listed(url).count() for url in data["urls"]], data["data"]
            )

    def test_periods_come_from_the_calendar_of_the_formatter(self):
        """An extension's periods are what is counted, named and linked."""

        def period_bounds(_self, _period, day, *, user=None):
            """Periods of a made-up calendar."""
            start = day - timedelta(days=(day - date(2025, 12, 30)).days % 5)
            return start, start + timedelta(days=4)

        with (
            mock.patch.object(DateTimeFormatter, "period_bounds", period_bounds),
            mock.patch.object(
                DateTimeFormatter,
                "format_period",
                lambda _self, _period, day, *, user=None: f"from {day}",
            ),
            override("en"),
        ):
            data = self.chart(grouping_field="created_at:month")
            self.assertEqual(
                data["labels"],
                [
                    "from 2025-12-30",
                    "from 2026-01-04",
                    "from 2026-01-09",
                    "from 2026-01-14",
                ],
            )
            self.assertEqual(data["data"], [3.0, 5.0, 5.0, 3.0])
            self.assertEqual(
                [self.listed(url).count() for url in data["urls"]], data["data"]
            )

    def test_every_aggregate_and_a_long_series_work(self):
        """Counts and averages over many periods stay correct."""
        activity = Activity.objects.earliest("created_at")
        Activity.objects.filter(pk=activity.pk).update(
            created_at="1990-05-05 12:00:00+00:00"
        )
        series = date_bucket_series(
            Activity.objects.all(), "created_at", "week", Count("id")
        )
        self.assertGreater(len(series), 1800)
        self.assertEqual(sum(step["value"] for step in series), 16)
        average = date_bucket_series(
            Activity.objects.all(), "created_at", "year", Avg("owner_id")
        )
        self.assertEqual(average[0]["value"], self.admin.pk)

    def test_no_dates_give_no_periods(self):
        """Records without a date make no period."""
        nothing = Activity.objects.none()
        self.assertEqual(
            date_bucket_series(nothing, "created_at", "month", Count("id")), []
        )
        empty = date_bucket_series(
            nothing,
            "created_at",
            "month",
            Count("id"),
            since=date(2026, 1, 31),
            until=date(2026, 3, 1),
        )
        self.assertEqual(
            [(step["label"], step["value"]) for step in empty],
            [("Jan 2026", 0), ("Feb 2026", 0), ("Mar 2026", 0)],
        )


class LabelTests(ActivityComponentTestCase):
    """Labels in English, as they were, and in the user's language."""

    def test_english_labels(self):
        """An English user reads the English names."""
        for grouping, label in (
            ("activity_type", "Activity Type"),
            ("created_at:month", "Created At (Month)"),
            ("created_at", "Created At"),
        ):
            self.assertEqual(get_grouping_label(Activity, grouping), label)
        self.assertEqual(get_grouping_label(Activity, "gone_field"), "Gone Field")
        self.assertEqual(get_metric_choices(None), [("count", "Count of records")])

    def test_a_chart_is_labelled_in_the_language_of_the_user(self):
        """The axis and groups are in Persian for a Persian user."""
        with override("fa"):
            status = str(Activity._meta.get_field("status").verbose_name)
            self.assertNotEqual(status, "Status")
            single = self.chart(grouping_field="status")
            self.assertEqual(single["labelField"], status)
            self.assertEqual(single["x_axis_label"], status)
            stacked = self.chart(
                chart_type="radar",
                grouping_field="status",
                secondary_grouping="activity_type",
            )
            self.assertEqual(stacked["labelField"], status)
            by_month = self.chart(grouping_field="created_at:month")
            self.assertIn("ماه", by_month["labelField"])
            self.assertNotIn("Month", by_month["labelField"])

    def test_the_forms_metrics_and_groupings_are_translated(self):
        """The form offers its choices in Persian."""
        with override("fa"):
            metrics = dict(get_metric_choices(Opportunity))
            self.assertEqual(metrics["count"], "تعداد رکوردها")
            amount = str(Opportunity._meta.get_field("amount").verbose_name)
            self.assertEqual(metrics["sum__amount"], f"جمع {amount}")
            # a value beside its target is called by its field alone
            self.assertEqual(_metric_name(Opportunity, "sum__amount"), amount)
            groupings = dict(get_extra_grouping_choices(Opportunity))
            self.assertEqual(groupings["amount:range"], f"{amount} (بازه)")
            self.assertEqual(
                get_grouping_label(Opportunity, "stage__stage_type"),
                groupings["stage__stage_type"],
            )

    def test_a_range_from_zero_keeps_its_order_in_a_right_to_left_page(self):
        """Drawn right to left, "0 - 5" would otherwise read "5 - 0"."""
        for activity in Activity.objects.all():
            Activity.objects.filter(pk=activity.pk).update(
                call_duration_seconds=activity.pk
            )
        english = self.chart(grouping_field="call_duration_seconds:range")["labels"]
        with override("fa"):
            persian = self.chart(grouping_field="call_duration_seconds:range")["labels"]
        self.assertFalse(english[0].startswith("\u200e"))
        self.assertEqual(persian, [f"\u200e{label}" for label in english])

    def test_an_empty_group_is_named_in_the_language_of_the_user(self):
        """ "None" is translated."""
        Activity.objects.filter(owner=self.other).update(owner=None)
        with override("fa"):
            data = self.chart(grouping_field="owner")
        self.assertIn("هیچ‌کدام", data["labels"])
        self.assertNotIn("None", data["labels"])
