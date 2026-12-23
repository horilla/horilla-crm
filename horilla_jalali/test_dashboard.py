"""
Dashboards in the Shamsi calendar: conditions, charts by period and the home page's
charts, for a Persian user and for one who chose the Gregorian calendar.
"""

# Standard library imports
from datetime import date
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

# Third-party imports (Django)
from django.test import RequestFactory, SimpleTestCase, TestCase

# First party imports (Horilla)
from horilla.apps import apps
from horilla.auth.models import User
from horilla.contrib.core.models import (
    Company,
    FiscalYear,
    FiscalYearInstance,
    HorillaContentType,
    Period,
    Quarter,
)
from horilla.contrib.core.services.relative_dates import get_relative_date_bounds
from horilla.contrib.dashboard.models import (
    ComponentCriteria,
    Dashboard,
    DashboardComponent,
)
from horilla.contrib.dashboard.utils import DefaultDashboardGenerator, _window_bounds
from horilla.contrib.dashboard.views.chart import DashboardComponentChartView
from horilla.contrib.dashboard.views.dashboard_helper import get_kpi_data
from horilla.contrib.reports.utils import get_report_date_bounds
from horilla.contrib.utils.middlewares import _thread_local
from horilla.utils.date_ranges import get_calendar_period
from horilla.utils.translation import override
from horilla.web import QueryDict
from horilla_crm.accounts.models import Account
from horilla_crm.forecast.dashboard import (
    _buckets,
    _forecast_window,
    _window_label,
    create_target_progress_chart,
)
from horilla_crm.opportunities.dashboard import create_won_revenue_trend_chart
from horilla_crm.opportunities.filters import OpportunityFilter
from horilla_crm.opportunities.models import Opportunity, OpportunityStage
from horilla_jalali.calendar import format_shamsi_period, shamsi_period_bounds

# Wednesday 2 Dey 1405
TODAY = date(2026, 12, 23)


class ShamsiPeriodTests(SimpleTestCase):
    """The Shamsi quarters and years, and what the periods are called."""

    def test_bounds(self):
        """The season and the year that hold a day."""
        self.assertEqual(
            shamsi_period_bounds("quarter", TODAY),
            (date(2026, 12, 22), date(2027, 3, 20)),
        )
        self.assertEqual(
            shamsi_period_bounds("year", TODAY),
            (date(2026, 3, 21), date(2027, 3, 20)),
        )
        self.assertIsNone(shamsi_period_bounds("decade", TODAY))

    def test_a_leap_year_ends_on_30_esfand(self):
        """1403 has 366 days."""
        self.assertEqual(
            shamsi_period_bounds("year", date(2025, 3, 20)),
            (date(2024, 3, 20), date(2025, 3, 20)),
        )

    def test_names(self):
        """Each kind of period by its Shamsi name."""
        self.assertEqual(
            [
                format_shamsi_period(period, TODAY)
                for period in ("week", "month", "quarter", "year")
            ],
            ["28 آذر", "دی 1405", "زمستان 1405", "1405"],
        )
        self.assertEqual(format_shamsi_period("week", date(2026, 12, 26)), "05 دی")


@skipUnless(apps.is_installed("horilla_jalali"), "the formatter extension is off")
class ShamsiDashboardTests(TestCase):
    """Won deals around the turn of Shamsi months, seen by both kinds of user."""

    # close date -> amount
    DEALS = {
        date(2026, 7, 22): 1,  # 31 Tir
        date(2026, 7, 23): 2,  # 1 Mordad
        date(2026, 9, 22): 4,  # 31 Shahrivar
        date(2026, 9, 23): 8,  # 1 Mehr
        date(2026, 11, 30): 16,  # 9 Azar
        date(2026, 12, 21): 32,  # 30 Azar
        date(2026, 12, 22): 64,  # 1 Dey
        date(2026, 12, 23): 128,  # 2 Dey
    }

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Test Co")
        create = User.objects.create_superuser
        cls.shamsi = create(
            username="shamsi", email="s@example.com", password="pw", company=cls.company
        )
        cls.gregorian = create(
            username="gregorian",
            email="g@example.com",
            password="pw",
            company=cls.company,
            calendar_system="gregorian",
        )
        stage = OpportunityStage.objects.create(
            name="Won", order=1, probability=100, stage_type="won", company=cls.company
        )
        account = Account.objects.create(
            name="Acme", account_owner=cls.shamsi, company=cls.company
        )
        for close_date, amount in cls.DEALS.items():
            deal = Opportunity.objects.create(
                name=f"Deal {amount}",
                owner=cls.shamsi,
                account=account,
                stage=stage,
                amount=amount,
                close_date=close_date,
                company=cls.company,
            )
            Opportunity.objects.filter(pk=deal.pk).update(close_date=close_date)
        cls.dashboard = Dashboard.objects.create(
            name="Test", dashboard_owner=cls.shamsi, company=cls.company
        )
        cls.module = HorillaContentType.objects.get(
            app_label="opportunities", model="opportunity"
        )

    def setUp(self):
        for target in (
            patch("django.utils.timezone.localdate", return_value=TODAY),
            patch("horilla.utils.timezone.localdate", return_value=TODAY),
            override("fa"),
        ):
            target.__enter__()
            self.addCleanup(target.__exit__, None, None, None)
        previous = getattr(_thread_local, "request", None)
        self.addCleanup(setattr, _thread_local, "request", previous)

    def as_user(self, user):
        """Make ``user`` the one the page is drawn for."""
        self.request = RequestFactory().get("/")
        self.request.user = user
        self.request.session = {}
        self.request.active_company = self.company
        _thread_local.request = self.request

    def component(self, conditions=(), **fields):
        """A saved component that adds up the amount of the deals."""
        component = DashboardComponent.objects.create(
            dashboard=self.dashboard,
            name="Deals",
            module=self.module,
            company=self.company,
            component_owner=self.shamsi,
            **{"component_type": "chart", "chart_type": "column", **fields},
        )
        for field, operator, value in conditions:
            ComponentCriteria.objects.create(
                component=component,
                field=field,
                operator=operator,
                value=value,
                company=self.company,
            )
        return component

    def chart(self, grouping_field, conditions=(), **fields):
        """The data of a chart of the amounts by ``grouping_field``."""
        view = DashboardComponentChartView()
        view.request = self.request
        return view.get_chart_data(
            self.component(
                conditions,
                grouping_field=grouping_field,
                y_axis_metric_type="sum__amount",
                **fields,
            )
        )

    def kpi(self, operator):
        """The amount of the deals whose close date matches ``operator``."""
        component = self.component(
            [("close_date", operator, "")],
            component_type="kpi",
            metric_type="sum__amount",
        )
        return get_kpi_data(component, self.request)

    def listed_amount(self, url):
        """The amount of the deals the list page shows for a link."""
        deals = OpportunityFilter(
            data=QueryDict(url.partition("?")[2]),
            queryset=Opportunity.objects.all(),
            request=self.request,
        ).qs
        return float(sum(deal.amount for deal in deals))

    def assert_links_open_what_was_counted(self, data):
        """Each point's link lists the deals the point adds up."""
        self.assertEqual(
            [self.listed_amount(url) for url in data["urls"]], data["data"]
        )

    def test_conditions(self):
        """Each relative condition counts the periods of the user's calendar."""
        expected = {
            # operator: (Shamsi, Gregorian)
            "this_week": (32 + 64 + 128, 32 + 64 + 128),
            "this_month": (64 + 128, 32 + 64 + 128),
            "this_year": (255, 255),
            "last_6_months": (254, 255),
        }
        for index, user in enumerate((self.shamsi, self.gregorian)):
            self.as_user(user)
            for operator, amounts in expected.items():
                with self.subTest(user=user.username, operator=operator):
                    kpi = self.kpi(operator)
                    self.assertEqual(kpi["value"], amounts[index])
                    self.assertEqual(self.listed_amount(kpi["url"]), amounts[index])

    def test_bounds_of_the_conditions(self):
        """The dates behind the conditions, for both calendars."""
        self.as_user(self.shamsi)
        self.assertEqual(
            [
                get_relative_date_bounds(operator)
                for operator in ("this_week", "this_month", "this_year")
            ],
            [
                (date(2026, 12, 19), date(2026, 12, 25)),
                (date(2026, 12, 22), date(2027, 1, 20)),
                (date(2026, 3, 21), date(2027, 3, 20)),
            ],
        )
        self.assertEqual(
            _window_bounds("last_6_months", TODAY),
            (date(2026, 7, 23), date(2027, 1, 20)),
        )
        self.assertEqual(
            get_report_date_bounds("last_month"),
            (date(2026, 11, 22), date(2026, 12, 21)),
        )
        self.as_user(self.gregorian)
        self.assertEqual(
            [
                get_relative_date_bounds(operator)
                for operator in ("this_week", "this_month", "this_year")
            ],
            [
                (date(2026, 12, 21), date(2026, 12, 27)),
                (date(2026, 12, 1), date(2026, 12, 31)),
                (date(2026, 1, 1), date(2026, 12, 31)),
            ],
        )
        self.assertEqual(
            _window_bounds("last_6_months", TODAY),
            (date(2026, 7, 1), date(2026, 12, 31)),
        )
        self.assertEqual(
            get_report_date_bounds("last_month"),
            (date(2026, 11, 1), date(2026, 11, 30)),
        )

    def test_charts_by_period_for_a_shamsi_user(self):
        """Shamsi months, seasons, years and weeks."""
        self.as_user(self.shamsi)
        month = self.chart("close_date:month")
        self.assertEqual(
            month["labels"],
            [
                "تیر 1405",
                "مرداد 1405",
                "شهریور 1405",
                "مهر 1405",
                "آبان 1405",
                "آذر 1405",
                "دی 1405",
            ],
        )
        self.assertEqual(month["data"], [1, 2, 4, 8, 0, 48, 192])
        quarter = self.chart("close_date:quarter")
        self.assertEqual(
            quarter["labels"], ["تابستان 1405", "پاییز 1405", "زمستان 1405"]
        )
        self.assertEqual(quarter["data"], [7, 56, 192])
        year = self.chart("close_date:year")
        self.assertEqual((year["labels"], year["data"]), (["1405"], [255]))
        week = self.chart("close_date:week")
        self.assertEqual((week["labels"][0], week["labels"][-1]), ("27 تیر", "28 آذر"))
        self.assertEqual((week["data"][0], week["data"][-1]), (3, 224))
        for data in (month, quarter, year, week):
            self.assert_links_open_what_was_counted(data)

    def test_charts_by_period_for_a_gregorian_user(self):
        """Gregorian periods and labels, as before."""
        self.as_user(self.gregorian)
        month = self.chart("close_date:month")
        self.assertEqual(
            month["labels"],
            ["Jul 2026", "Aug 2026", "Sep 2026", "Oct 2026", "Nov 2026", "Dec 2026"],
        )
        self.assertEqual(month["data"], [3, 0, 12, 0, 16, 224])
        quarter = self.chart("close_date:quarter")
        self.assertEqual(quarter["labels"], ["Q3 2026", "Q4 2026"])
        year = self.chart("close_date:year")
        self.assertEqual((year["labels"], year["data"]), (["2026"], [255]))
        week = self.chart("close_date:week")
        self.assertEqual((week["labels"][0], week["labels"][-1]), ("20 Jul", "21 Dec"))
        for data in (month, quarter, year, week):
            self.assert_links_open_what_was_counted(data)

    def test_a_window_shows_its_empty_shamsi_months(self):
        """A month without a deal is drawn as zero."""
        self.as_user(self.shamsi)
        data = self.chart("close_date:month", [("close_date", "last_6_months", "")])
        self.assertEqual(len(data["labels"]), 6)
        self.assertEqual(
            (data["labels"][0], data["labels"][-1]), ("مرداد 1405", "دی 1405")
        )
        self.assertEqual(data["data"], [2, 4, 8, 0, 48, 192])

    def test_a_chart_by_day_names_the_days_in_the_users_calendar(self):
        """Days read as Shamsi or Gregorian dates."""
        self.as_user(self.shamsi)
        self.assertIn("1405-10-02", self.chart("close_date")["labels"])
        self.as_user(self.gregorian)
        self.assertIn("2026-12-23", self.chart("close_date")["labels"])

    def test_won_revenue_by_month_on_the_home_page(self):
        """Six months of the user's calendar, each linking to its deals."""
        for user, first, last, amounts in (
            (self.shamsi, "مرداد 1405", "دی 1405", [2, 4, 8, 0, 48, 192]),
            (self.gregorian, "Jul 2026", "Dec 2026", [3, 0, 12, 0, 16, 224]),
        ):
            self.as_user(user)
            generator = DefaultDashboardGenerator(user, self.company)
            data = create_won_revenue_trend_chart(
                generator, Opportunity.objects.all(), {}
            )["data"]
            self.assertEqual((data["labels"][0], data["labels"][-1]), (first, last))
            self.assertEqual(data["data"], amounts)
            self.assert_links_open_what_was_counted(data)

    def test_steps_of_the_cumulative_forecast_chart(self):
        """A year splits into the months of the user's calendar."""
        year = (date(2026, 3, 21), date(2027, 3, 20))
        self.as_user(self.shamsi)
        steps = _buckets(*year)
        self.assertEqual(len(steps), 12)
        self.assertEqual(
            steps[0], (date(2026, 3, 21), date(2026, 4, 20), "فروردین 1405")
        )
        self.assertEqual(_window_label(*year), "01 فروردین 1405 – 29 اسفند 1405")
        self.as_user(self.gregorian)
        self.assertEqual(
            _buckets(date(2026, 1, 1), date(2026, 12, 31))[0],
            (date(2026, 1, 1), date(2026, 1, 31), "Jan 2026"),
        )
        self.assertEqual(_window_label(*year), "21 Mar 2026 – 20 Mar 2027")

    def forecast_period(self, name, start, end):
        """The current forecast period of the company, called ``name``."""
        fiscal_year, _created = FiscalYear.objects.get_or_create(company=self.company)
        instance = FiscalYearInstance.objects.create(
            fiscal_year_config=fiscal_year,
            start_date=start,
            end_date=end,
            name="FY",
            company=self.company,
        )
        quarter = Quarter.objects.create(
            fiscal_year=instance,
            quarter_number=1,
            name="Q1",
            start_date=start,
            end_date=end,
            company=self.company,
        )
        period = Period(
            quarter=quarter,
            name=name,
            period_number=1,
            start_date=start,
            end_date=end,
            company=self.company,
        )
        period.save(skip_auto_calculation=True)
        Period.objects.filter(pk=period.pk).update(name=name)

    def test_a_period_named_after_a_gregorian_month_reads_as_its_shamsi_dates(self):
        """December 2026 is 10 Azar to 10 Dey; a Gregorian user keeps the name."""
        self.forecast_period("December 2026", date(2026, 12, 1), date(2026, 12, 31))
        for user, label, description in (
            (self.shamsi, "10 آذر 1405 – 10 دی 1405", "10 آذر 1405 – 10 دی 1405"),
            (
                self.gregorian,
                "December 2026",
                "December 2026 · 01 Dec 2026 – 31 Dec 2026",
            ),
        ):
            self.as_user(user)
            self.assertEqual(_forecast_window()[2], label)
            card = create_target_progress_chart(
                DefaultDashboardGenerator(user, self.company),
                Opportunity.objects.all(),
                {},
            )
            self.assertEqual(card["description"], description)

    def test_a_period_that_is_a_shamsi_month_is_called_by_it(self):
        """A fiscal year that starts on a Shamsi month gives whole Shamsi months."""
        self.forecast_period("December 2026", date(2026, 12, 22), date(2027, 1, 20))
        self.as_user(self.shamsi)
        self.assertEqual(_forecast_window()[2], "دی 1405")

    def test_a_period_name_the_company_chose_stays(self):
        """Only a name made from the Gregorian month is replaced."""
        self.forecast_period("Winter push", date(2026, 12, 1), date(2026, 12, 31))
        self.as_user(self.shamsi)
        self.assertEqual(_forecast_window()[2], "Winter push")

    def test_moving_by_whole_periods(self):
        """The previous season and the next month."""
        user = SimpleNamespace(calendar_system="jalali", is_authenticated=True)
        self.assertEqual(
            get_calendar_period("quarter", TODAY, -1, user=user),
            (date(2026, 9, 23), date(2026, 12, 21)),
        )
        self.assertEqual(
            get_calendar_period("month", TODAY, 1, user=user),
            (date(2027, 1, 21), date(2027, 2, 19)),
        )
