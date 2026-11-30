"""
Tests for the dashboard app.

Contains unit and integration tests for dashboard behavior and permissions.
"""

# Standard library imports
from unittest import mock

from django import forms

# Third-party imports (Django)
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase
from login_history.models import post_login, post_logout

# First party imports (Horilla)
from horilla.apps import apps
from horilla.auth.models import User
from horilla.contrib.core.models import Company, HorillaContentType
from horilla.registry.onboarding import OnboardingSteps, build_onboarding
from horilla.urls import reverse

from .field_choice_helpers import filter_company_column

# Local imports
from .forms import DashboardCreateForm, DashboardForm
from .models import Dashboard, DashboardComponent, OnboardingState


class _LoginSignalsDisabled(TestCase):
    """Base for tests that log in with the test client."""

    @classmethod
    def setUpClass(cls):
        """Disconnect the login/logout signals so the test client can log in without a user agent."""
        super().setUpClass()
        # django-login-history reads request.META['HTTP_USER_AGENT'] on
        # login/logout, which the test client's bare request doesn't set.
        user_logged_in.disconnect(post_login)
        user_logged_out.disconnect(post_logout)

    @classmethod
    def tearDownClass(cls):
        """Reconnect the login/logout signals so other tests are not affected."""
        user_logged_in.connect(post_login)
        user_logged_out.connect(post_logout)
        super().tearDownClass()


class OnboardingPerCompanyTests(_LoginSignalsDisabled):
    """The home page onboarding guide is tracked separately for every company."""

    def setUp(self):
        """Two companies and a superuser who can work in both."""
        self.acme = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.beta = Company.objects.create(
            name="Beta", email="beta@example.com", country="US"
        )
        self.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.acme,
        )
        self.client.login(username="admin", password="pass")

    def _work_in(self, company):
        session = self.client.session
        session["active_company_id"] = company.id
        session.save()

    def _set_hidden(self, hidden):
        name = "onboarding_hide" if hidden else "onboarding_show"
        return self.client.post(reverse(f"dashboard:{name}"), HTTP_HX_REQUEST="true")

    def test_guide_is_shown_by_default_in_every_company(self):
        """Nobody has touched the guide, so both companies show it."""
        for company in (self.acme, self.beta):
            self.assertFalse(OnboardingState.is_hidden_for(company))

    def test_hiding_in_one_company_leaves_the_other_company_showing(self):
        """Hide in Acme: Acme is hidden, Beta is untouched."""
        self._work_in(self.acme)
        self.assertEqual(self._set_hidden(True).status_code, 200)

        self.assertTrue(OnboardingState.is_hidden_for(self.acme))
        self.assertFalse(OnboardingState.is_hidden_for(self.beta))

    def test_choice_is_saved_for_the_active_company_only(self):
        """Switching company changes which company a click applies to."""
        self._work_in(self.acme)
        self._set_hidden(True)
        self._work_in(self.beta)
        self._set_hidden(False)

        self.assertTrue(OnboardingState.is_hidden_for(self.acme))
        self.assertFalse(OnboardingState.is_hidden_for(self.beta))
        self.assertEqual(OnboardingState.objects.count(), 2)

    def test_show_again_restores_only_that_company(self):
        """Hide in both companies, show again in Acme: Beta stays hidden."""
        for company in (self.acme, self.beta):
            self._work_in(company)
            self._set_hidden(True)

        self._work_in(self.acme)
        self._set_hidden(False)

        self.assertFalse(OnboardingState.is_hidden_for(self.acme))
        self.assertTrue(OnboardingState.is_hidden_for(self.beta))

    def test_choice_is_shared_by_the_companys_superusers(self):
        """A second superuser in the same company sees what the first one saved."""
        second = User.objects.create_superuser(
            username="second",
            email="second@example.com",
            password="pass",
            company=self.acme,
        )
        self._work_in(self.acme)
        self._set_hidden(True)

        self.assertTrue(OnboardingState.is_hidden_for(self.acme))
        self.client.force_login(second)
        self._work_in(self.acme)
        self.assertEqual(self._set_hidden(True).status_code, 200)
        self.assertEqual(OnboardingState.objects.count(), 1)

    def test_dismiss_response_removes_the_guide(self):
        """Dismissing leaves only the "Show Setup Guide" link; showing brings the banner back."""
        self._work_in(self.acme)

        hidden = self._set_hidden(True)
        self.assertNotContains(hidden, "Set Up Now")
        self.assertNotContains(hidden, "Skip For Now")
        self.assertContains(hidden, "Show Setup Guide")

        shown = self._set_hidden(False)
        self.assertContains(shown, f"Get started with {self.acme.name}")
        self.assertContains(shown, "Skip For Now")
        self.assertContains(shown, "Set Up Now")

    def test_skip_is_remembered_for_the_active_company_only(self):
        """Skipping a step in Acme does not skip it in Beta; an unknown step is refused."""
        self._work_in(self.acme)
        url = reverse("dashboard:onboarding_skip", args=["roles"])
        self.assertEqual(self.client.post(url, HTTP_HX_REQUEST="true").status_code, 200)
        self.assertEqual(
            self.client.session["onboarding_skipped"], {str(self.acme.pk): ["roles"]}
        )

        unknown = reverse("dashboard:onboarding_skip", args=["nope"])
        self.assertEqual(
            self.client.post(unknown, HTTP_HX_REQUEST="true").status_code, 400
        )

    def test_toggle_is_for_superusers_only(self):
        """A regular user cannot hide or show the guide."""
        regular = User.objects.create_user(
            username="regular",
            email="regular@example.com",
            password="pass",
            company=self.acme,
        )
        self.client.force_login(regular)
        self._work_in(self.acme)
        self.assertEqual(self._set_hidden(True).status_code, 403)
        self.assertEqual(OnboardingState.objects.count(), 0)

    def test_toggle_requires_login(self):
        """Anonymous requests are sent to the login page and change nothing."""
        self.client.logout()
        response = self._set_hidden(True)
        self.assertNotEqual(response.status_code, 200)
        self.assertEqual(OnboardingState.objects.count(), 0)

    def test_toggle_requires_htmx(self):
        """A plain browser request gets the project's 405 page and changes nothing."""
        self._work_in(self.acme)
        response = self.client.post(reverse("dashboard:onboarding_hide"))
        self.assertTemplateUsed(response, "405.html")
        self.assertTemplateNotUsed(response, "home/onboarding.html")
        self.assertEqual(OnboardingState.objects.count(), 0)


class OnboardingBuilderTests(TestCase):
    """What ``build_onboarding`` shows for a user in a company."""

    def setUp(self):
        """A company, a superuser and a user with no permissions."""
        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        self.plain = User.objects.create_user(
            username="plain",
            email="plain@example.com",
            password="pass",
            company=self.company,
        )

    @staticmethod
    def _patched_steps(steps):
        return mock.patch(
            "horilla.registry.onboarding.get_onboarding_steps",
            return_value=[step() for step in steps],
        )

    @staticmethod
    def _step(key, done=False, **attrs):
        attrs.setdefault("url_name", "dashboard:home_view")
        attrs.update(
            key=key,
            title=key.title(),
            abstract=True,
            is_done=lambda self, company, user: done,
        )
        return type(f"Step{key}", (OnboardingSteps,), attrs)

    def test_only_superusers_get_a_guide(self):
        """A regular user gets no guide, whatever permissions they hold."""
        with self._patched_steps([self._step("open", permission=None)]):
            self.assertIsNone(build_onboarding(self.plain, self.company))
            self.assertIsNotNone(build_onboarding(self.admin, self.company))

    def test_step_without_permission_is_dropped_and_not_counted(self):
        """Steps the user cannot open are dropped from the list and the progress."""
        steps = [
            self._step("open", permission=None),
            self._step("locked", permission="core.view_company"),
        ]
        non_super = mock.Mock(is_superuser=True)
        non_super.has_perm.side_effect = lambda perm: False
        with self._patched_steps(steps):
            guide = build_onboarding(non_super, self.company)
            admin_guide = build_onboarding(self.admin, self.company)

        self.assertEqual([s["key"] for s in guide["steps"]], ["open"])
        self.assertEqual(guide["total"], 1)
        self.assertEqual([s["key"] for s in admin_guide["steps"]], ["open", "locked"])

    def test_all_done_means_no_guide(self):
        """Once everything visible is done the guide disappears."""
        done = [self._step("a", done=True), self._step("b", done=True)]
        with self._patched_steps(done):
            self.assertIsNone(build_onboarding(self.admin, self.company))

    def test_progress_and_next_step(self):
        """The next step is the first one that is not done."""
        steps = [
            self._step("a", done=True),
            self._step("b", done=False),
            self._step("c", done=False),
        ]
        with self._patched_steps(steps):
            guide = build_onboarding(self.admin, self.company)

        self.assertEqual(
            (guide["done_count"], guide["total"], guide["percent"]), (1, 3, 33)
        )
        self.assertEqual(guide["next_step"]["key"], "b")
        self.assertEqual([s["is_next"] for s in guide["steps"]], [False, True, False])

    def test_skipped_step_moves_the_guide_to_the_next_unfinished_step(self):
        """A skipped step leaves the next-step card but stays in the stepper."""
        steps = [
            self._step("a", done=True),
            self._step("b", done=False),
            self._step("c", done=False),
        ]
        with self._patched_steps(steps):
            guide = build_onboarding(self.admin, self.company, skipped=["b"])

        self.assertEqual(guide["next_step"]["key"], "c")
        self.assertEqual([s["key"] for s in guide["steps"]], ["a", "b", "c"])
        self.assertEqual([s["is_next"] for s in guide["steps"]], [False, False, True])
        self.assertEqual(guide["done_count"], 1)

    def test_skipping_every_unfinished_step_leaves_no_next_step(self):
        """With nothing left to offer the guide stays, without a next-step card."""
        steps = [self._step("a", done=True), self._step("b", done=False)]
        with self._patched_steps(steps):
            guide = build_onboarding(self.admin, self.company, skipped=["b"])

        self.assertIsNone(guide["next_step"])
        self.assertEqual(len(guide["steps"]), 2)

    def test_a_step_with_an_unresolvable_url_is_skipped(self):
        """A bad ``url_name`` is skipped instead of failing."""
        bad = self._step("bad", url_name="nope:missing")
        with self._patched_steps([bad, self._step("good")]):
            guide = build_onboarding(self.admin, self.company)

        self.assertEqual([s["key"] for s in guide["steps"]], ["good"])

    def test_no_company_means_no_guide(self):
        """A user without a company gets no guide."""
        self.assertIsNone(build_onboarding(self.admin, None))

    def test_basic_steps_show_when_horilla_crm_is_not_installed(self):
        """Without horilla_crm: no import errors, only the basic steps."""
        real = apps.get_containing_app_config

        def without_crm(module):
            return None if module.startswith("horilla_crm") else real(module)

        with mock.patch.object(
            apps, "get_containing_app_config", side_effect=without_crm
        ):
            guide = build_onboarding(self.admin, self.company)

        self.assertEqual(
            [s["key"] for s in guide["steps"]],
            ["company", "roles", "users", "mail_server"],
        )

    def test_installed_apps_contribute_their_steps_in_order(self):
        """Basic steps always show; CRM steps join them when horilla_crm is installed."""
        guide = build_onboarding(self.admin, self.company)
        crm_installed = any(
            config.name.startswith("horilla_crm") for config in apps.get_app_configs()
        )

        expected = ["company", "roles", "users", "mail_server"]
        if crm_installed:
            expected += ["lead_stages", "opportunity_stages", "leads"]
        self.assertEqual([s["key"] for s in guide["steps"]], expected)


class DashboardComponentDescriptionTests(_LoginSignalsDisabled):
    """A component's optional description shows under its title."""

    def setUp(self):
        """A superuser and a dashboard with one chart component."""
        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        self.client.login(username="admin", password="pass")
        self.dashboard = Dashboard.objects.create(
            name="Sales", dashboard_owner=self.admin, company=self.company
        )

    def _component(self, **extra):
        return DashboardComponent.objects.create(
            dashboard=self.dashboard,
            name="Deals by Stage",
            component_type="chart",
            chart_type="funnel",
            company=self.company,
            component_owner=self.admin,
            **extra,
        )

    def _detail(self, **params):
        return self.client.get(
            reverse(
                "dashboard:dashboard_detail_view", kwargs={"pk": self.dashboard.pk}
            ),
            params,
            HTTP_HX_REQUEST="true",
        )

    def test_description_is_optional(self):
        """A component without a description is still valid (existing rows have none)."""
        component = self._component()
        self.assertIsNone(component.description)
        response = self._detail()
        self.assertContains(response, "Deals by Stage")
        self.assertNotContains(response, "None</p>")

    def test_description_shows_under_the_title(self):
        """The description is rendered on the dashboard page."""
        self._component(description="Number of deals that reached each stage")
        response = self._detail()
        self.assertContains(response, "Deals by Stage")
        self.assertContains(response, "Number of deals that reached each stage")

    def test_description_shows_when_the_dashboard_is_the_home_page(self):
        """The home page renders a default dashboard's components with their description."""
        Dashboard.objects.filter(pk=self.dashboard.pk).update(is_default=True)
        self._component(description="Number of deals that reached each stage")
        response = self._detail(section="home", is_home="true")
        self.assertContains(response, "Number of deals that reached each stage")

    def test_component_form_has_a_description_field(self):
        """The create form offers the field for charts but not for KPIs."""
        form = DashboardCreateForm(request=self._request("chart"))
        self.assertFalse(form.fields["description"].required)
        self.assertNotIsInstance(form.fields["description"].widget, forms.HiddenInput)
        kpi_form = DashboardCreateForm(request=self._request("kpi"))
        self.assertIsInstance(kpi_form.fields["description"].widget, forms.HiddenInput)

    def _request(self, component_type):
        request = RequestFactory().get("/", {"component_type": component_type})
        request.user = self.admin
        return request


class DashboardIsDefaultHintTests(_LoginSignalsDisabled):
    """The Is Default toggle and form field explain what they do."""

    def setUp(self):
        """A superuser with two dashboards."""
        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        self.dashboard = Dashboard.objects.create(
            name="Sales", dashboard_owner=self.admin, company=self.company
        )

    def _toggle(self):
        request = RequestFactory().get("/")
        request.user = self.admin
        return render_to_string(
            "is_default_dashboard.html", {"instance": self.dashboard}, request=request
        )

    def test_toggle_tooltip_says_how_to_make_it_the_home_page(self):
        """An off toggle offers to show the dashboard on the Home page."""
        html = self._toggle()
        self.assertIn("Turn on to show this dashboard on your Home page", html)

    def test_toggle_tooltip_says_it_is_the_home_page(self):
        """An on toggle says the dashboard is the Home page and how to undo it."""
        self.dashboard.is_default = True
        self.dashboard.save()
        html = self._toggle()
        self.assertIn("This dashboard is your Home page", html)

    def test_form_field_has_a_hint(self):
        """The dashboard form shows hint text on the Is Default field."""
        request = RequestFactory().get("/")
        request.user = self.admin
        form = DashboardForm(request=request)
        self.assertIn("Home page", form["is_default"].field.widget.attrs["data_help"])
        html = render_to_string(
            "partials/boolean_segmented.html", {"field": form["is_default"]}
        )
        self.assertIn(
            'title="Turn this on to show the dashboard on your Home page.', html
        )


class DashboardComponentRequiredFieldsTests(_LoginSignalsDisabled):
    """A component needs a type, a module and at least one condition."""

    def setUp(self):
        """A superuser and a dashboard to add components to."""
        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        self.client.login(username="admin", password="pass")
        self.dashboard = Dashboard.objects.create(
            name="Sales", dashboard_owner=self.admin, company=self.company
        )
        self.url = reverse("dashboard:component_create")

    def _post(self, **data):
        payload = {
            "dashboard": self.dashboard.pk,
            "name": "Open contacts",
            "component_type": "kpi",
            "module": HorillaContentType.objects.get(
                app_label="contacts", model="contact"
            ).pk,
            "metric_type": "count",
            "sequence": 1,
            "component_owner": self.admin.pk,
        }
        payload.update(data)
        payload = {key: value for key, value in payload.items() if value is not None}
        return self.client.post(
            f"{self.url}?dashboard={self.dashboard.pk}",
            payload,
            HTTP_HX_REQUEST="true",
        )

    def _count(self):
        return DashboardComponent.objects.filter(dashboard=self.dashboard).count()

    def test_module_is_required(self):
        """Leaving the module empty keeps the component from being saved."""
        response = self._post(
            module=None, field_0="first_name", operator_0="is_not_null"
        )
        self.assertContains(response, "This field is required")
        self.assertEqual(self._count(), 0)

    def test_a_condition_is_required(self):
        """With a module but no condition, the form asks for one."""
        response = self._post()
        self.assertContains(response, "At least one condition is required.")
        self.assertEqual(self._count(), 0)

    def test_a_condition_with_a_field_and_operator_is_enough(self):
        """A filled condition row lets the component save."""
        self._post(field_0="first_name", operator_0="isnotnull")
        self.assertEqual(self._count(), 1)

    def test_a_chart_needs_a_grouping_field(self):
        """A chart with no grouping field would only ever say "No data available"."""
        response = self._post(
            component_type="chart",
            chart_type="column",
            field_0="first_name",
            operator_0="isnotnull",
        )
        self.assertContains(response, "This field is required")
        self.assertEqual(self._count(), 0)

    def test_a_chart_with_a_grouping_field_saves(self):
        """The same chart saves once a grouping field is chosen."""
        self._post(
            component_type="chart",
            chart_type="column",
            grouping_field="title",
            field_0="first_name",
            operator_0="isnotnull",
        )
        self.assertEqual(self._count(), 1)

    def test_a_stacked_chart_needs_a_secondary_grouping(self):
        """Chart types drawn from two groupings also need the second one."""
        response = self._post(
            component_type="chart",
            chart_type="stacked_vertical",
            grouping_field="title",
            field_0="first_name",
            operator_0="isnotnull",
        )
        self.assertContains(response, "This field is required")
        self.assertEqual(self._count(), 0)

    def test_a_table_needs_columns(self):
        """A table with no columns has nothing to show."""
        response = self._post(
            component_type="table_data",
            field_0="first_name",
            operator_0="isnotnull",
        )
        self.assertContains(response, "This field is required")
        self.assertEqual(self._count(), 0)

    def test_a_kpi_needs_neither_grouping_nor_columns(self):
        """KPIs keep working without them."""
        self._post(field_0="first_name", operator_0="isnotnull")
        self.assertEqual(self._count(), 1)

    def test_editing_a_table_keeps_its_columns(self):
        """Saving an existing table with its columns selected is not rejected."""
        module = HorillaContentType.objects.get(app_label="accounts", model="account")
        component = DashboardComponent.objects.create(
            dashboard=self.dashboard,
            name="Top accounts",
            component_type="table_data",
            module=module,
            columns='["name", "industry"]',
            company=self.company,
            component_owner=self.admin,
        )
        response = self.client.post(
            reverse("dashboard:component_update", kwargs={"pk": component.pk}),
            {
                "dashboard": self.dashboard.pk,
                "name": "Top accounts v2",
                "component_type": "table_data",
                "module": module.pk,
                "columns": ["name", "industry"],
                "sequence": 1,
                "component_owner": self.admin.pk,
                "field_0": "name",
                "operator_0": "isnotnull",
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertNotContains(response, "Invalid choice")
        component.refresh_from_db()
        self.assertEqual(component.name, "Top accounts v2")

    def _column_choices_response(self, show_all_companies):
        session = self.client.session
        session["show_all_companies"] = show_all_companies
        session.save()
        module = HorillaContentType.objects.get(app_label="activity", model="activity")
        return self.client.get(
            reverse("dashboard:get_columns_field_choices"),
            {"module": module.pk},
            HTTP_HX_REQUEST="true",
        )

    def test_table_columns_hide_company_like_the_list_views(self):
        """Company is not offered as a table column unless all companies is on."""
        response = self._column_choices_response(False)
        self.assertNotContains(response, 'value="company"')
        self.assertContains(response, 'value="subject"')

    def test_table_columns_offer_company_when_all_companies_is_on(self):
        """With all companies on, the list views show Company, so it is offered."""
        response = self._column_choices_response(True)
        self.assertContains(response, 'value="company"')

    def test_a_saved_company_column_stays_selectable(self):
        """A component that already has Company keeps it, so it can still be saved."""
        choices = [("id", "ID"), ("company", "Company")]
        request = RequestFactory().get("/")
        request.session = {}
        self.assertEqual(filter_company_column(choices, request), [("id", "ID")])
        self.assertEqual(filter_company_column(choices, request, ["company"]), choices)
