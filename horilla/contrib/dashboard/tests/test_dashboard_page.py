"""
Tests for what a dashboard's own page works out, and what it leaves to the requests
its cards send.
"""

# Standard library imports
import json

# Third-party imports (Django)
from django.contrib.auth.signals import user_logged_in
from django.test.utils import CaptureQueriesContext

from horilla.contrib.dashboard.tests.test_chart_labels import ActivityComponentTestCase

# First party imports (Horilla)
from horilla.db import connection
from horilla.urls import reverse


class DashboardPageTests(ActivityComponentTestCase):
    """The page of a dashboard with a KPI and a chart, and the same as home page."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The login-history receiver reads a user agent the test login has none of
        from login_history.models import post_login

        user_logged_in.disconnect(post_login)
        cls.addClassCleanup(user_logged_in.connect, post_login)

    def setUp(self):
        self.kpi = self.component(
            component_type="kpi", chart_type="", metric_type="count"
        )
        self.column_chart = self.component(grouping_field="status")
        self.dashboard.is_default = True
        self.dashboard.save()
        self.client.force_login(self.admin)

    def card_url(self, component):
        """The address the card of a component asks for its content."""
        return reverse(
            "dashboard:component_chart", kwargs={"component_id": component.pk}
        )

    def test_the_page_does_not_work_out_its_cards(self):
        """It draws the frame at once; no record of the module is read for it."""
        for name, url in (
            ("dashboard", f"{self.dashboard.get_detail_view_url()}?section=analytics"),
            ("home", f"{reverse('dashboard:home_view')}?section=home"),
        ):
            with self.subTest(name), CaptureQueriesContext(connection) as queries:
                response = self.client.get(url)

                for component in (self.kpi, self.column_chart):
                    self.assertContains(response, f'hx-get="{self.card_url(component)}')
                records = 'FROM "activity_activity"'
                self.assertEqual([q["sql"] for q in queries if records in q["sql"]], [])

    def test_each_card_works_out_its_own(self):
        """The requests of the cards give the number and the chart."""
        kpi, chart = (
            self.client.get(self.card_url(component), HTTP_HX_REQUEST="true").context
            for component in (self.kpi, self.column_chart)
        )

        self.assertEqual(kpi["formatted_value"], "16")
        data = json.loads(str(chart["chart_config_json"]))
        self.assertEqual(sorted(data["data"]), [4, 4, 4, 4])
