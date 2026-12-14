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
from horilla.contrib.dashboard.field_choice_helpers import filter_company_column

# Local imports
from horilla.contrib.dashboard.forms import DashboardCreateForm, DashboardForm
from horilla.contrib.dashboard.models import (
    Dashboard,
    DashboardComponent,
    OnboardingState,
)
from horilla.registry.onboarding import OnboardingSteps, build_onboarding
from horilla.urls import reverse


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

    def test_a_condition_is_not_required(self):
        """With a module and no condition, the component saves and counts everything."""
        response = self._post()
        self.assertNotContains(response, "At least one condition is required.")
        self.assertEqual(self._count(), 1)
        self.assertEqual(DashboardComponent.objects.get().conditions.count(), 0)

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


class HomeDashboardScopeTests(_LoginSignalsDisabled):
    """The home page is three dashboards: Admin, Manager and My."""

    def setUp(self):
        """An admin, a manager with one report, that report, and a user with nobody below them."""
        from django.contrib.auth.models import Permission

        from horilla.contrib.core.models import Role
        from horilla.contrib.dashboard.utils import DefaultDashboardGenerator

        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        head_role = Role.objects.create(role_name="Head", company=self.company)
        rep_role = Role.objects.create(
            role_name="Rep", parent_role=head_role, company=self.company
        )
        loner_role = Role.objects.create(role_name="Loner", company=self.company)

        self.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        self.manager = self._user("manager", head_role)
        self.rep = self._user("rep", rep_role)
        self.loner = self._user("loner", loner_role)

        # Who is who, in the home page's own terms
        self.models = [info["model"] for info in DefaultDashboardGenerator.extra_models]
        self.Permission = Permission

    def _user(self, username, role):
        """A user who can view their own records of every home page model."""
        from django.contrib.auth.models import Permission

        from horilla.contrib.dashboard.utils import DefaultDashboardGenerator

        user = User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="pass",
            company=self.company,
            role=role,
        )
        codenames = {
            (m._meta.app_label, f"view_own_{m._meta.model_name}")
            for m in (i["model"] for i in DefaultDashboardGenerator.extra_models)
        } | {("dashboard", "view_own_dashboard")}
        for app_label, codename in codenames:
            perm = Permission.objects.filter(
                content_type__app_label=app_label, codename=codename
            ).first()
            if perm:
                user.user_permissions.add(perm)
        return user

    def _opportunity(self, name, owner):
        from horilla_crm.opportunities.models import Opportunity, OpportunityStage

        stage, _created = OpportunityStage.objects.get_or_create(
            name="Open",
            company=self.company,
            defaults={"order": 1, "probability": 50, "stage_type": "open"},
        )
        return Opportunity.objects.create(
            name=name,
            stage=stage,
            amount=100,
            close_date="2099-01-01",
            owner=owner,
            company=self.company,
        )

    def _generator(self, user, scope):
        from horilla.contrib.dashboard.utils import DefaultDashboardGenerator

        return DefaultDashboardGenerator(user, self.company, scope=scope)

    def _keys(self, user, scope):
        card_groups = self._generator(user, scope).build_home_card_groups()
        return {card["key"] for group in card_groups for card in group["cards"]}

    # ---- KPI links ----

    def _overdue_tasks_kpi(self, user, scope):
        kpis = self._generator(user, scope).generate_kpi_data()
        return next(kpi for kpi in kpis if kpi["key"] == "kpi.overdue_tasks")

    def _overdue_task(self, title, owner, assignees=()):
        from datetime import timedelta

        from django.utils import timezone

        from horilla.contrib.activity.models import Activity

        task = Activity.objects.create(
            title=title,
            activity_type="task",
            owner=owner,
            company=self.company,
            status="not_started",
            due_datetime=timezone.now() - timedelta(days=1),
        )
        task.assigned_to.add(*assignees)
        return task

    def test_a_my_dashboard_link_lists_the_records_the_tile_counted(self):
        """Overdue Tasks counts tasks the user owns or is assigned to, each once; the
        link opens the Activities list on those same tasks, not just the owned ones."""
        from horilla.contrib.activity.filters import ActivityFilter
        from horilla.contrib.activity.models import Activity

        self._overdue_task("owned", self.admin)
        self._overdue_task("assigned", self.manager, [self.admin])
        # Owned and assigned to two people: a plain join would list it twice
        self._overdue_task("shared", self.admin, [self.admin, self.manager])
        self._overdue_task("someone else's", self.manager, [self.manager])

        kpi = self._overdue_tasks_kpi(self.admin, "my")
        request = RequestFactory().get(kpi["url"])
        request.user = self.admin
        listed = ActivityFilter(
            request.GET, queryset=Activity.objects.all(), request=request
        )
        titles = sorted(
            row.title for row in listed.filter_queryset(Activity.objects.all())
        )

        self.assertEqual(kpi["value"], 3)
        self.assertEqual(titles, ["assigned", "owned", "shared"])

    def _titles_behind(self, url, filter_class, model, label=str):
        """Titles of the records the list opens for ``url`` (as the list filters them)."""
        request = RequestFactory().get(url)
        request.user = self.admin
        listed = filter_class(
            request.GET, queryset=model.objects.all(), request=request
        )
        return sorted(label(row) for row in listed.filter_queryset(model.objects.all()))

    def _my_chart(self, key):
        charts = self._generator(self.admin, "my").generate_chart_data()
        return next(chart for chart in charts if chart["key"] == key)

    def test_my_task_priority_bars_open_the_open_tasks_they_counted(self):
        from horilla.contrib.activity.filters import ActivityFilter
        from horilla.contrib.activity.models import Activity

        for title, owner, priority in (
            ("mine 1", self.admin, "high"),
            ("mine 2", self.admin, "high"),
            ("someone else's", self.manager, "high"),
        ):
            self._overdue_task(title, owner)
            Activity.objects.filter(title=title).update(task_priority=priority)
        # Done tasks are not counted, so the bar must not list them either
        self._overdue_task("mine done", self.admin)
        Activity.objects.filter(title="mine done").update(
            task_priority="high", status="completed"
        )

        chart = self._my_chart("chart.open_tasks_by_priority")
        self.assertEqual(chart["data"]["data"], [2])
        titles = self._titles_behind(chart["data"]["urls"][0], ActivityFilter, Activity)
        self.assertEqual(titles, ["mine 1", "mine 2"])

    def test_my_win_loss_counts_only_my_closed_deals_and_its_slices_open_them(self):
        from horilla_crm.opportunities.filters import OpportunityFilter
        from horilla_crm.opportunities.models import Opportunity, OpportunityStage

        won = OpportunityStage.objects.create(
            name="Closed Won",
            order=9,
            probability=100,
            stage_type="won",
            company=self.company,
        )
        lost = OpportunityStage.objects.create(
            name="Closed Lost",
            order=10,
            probability=0,
            stage_type="lost",
            company=self.company,
        )
        for name, owner, stage in (
            ("won 1", self.admin, won),
            ("won 2", self.admin, won),
            ("lost 1", self.admin, lost),
            ("their won", self.manager, won),
        ):
            Opportunity.objects.create(
                name=name,
                stage=stage,
                amount=100,
                close_date="2099-01-01",
                owner=owner,
                company=self.company,
            )

        chart = self._my_chart("chart.my_win_loss")
        self.assertEqual(chart["data"]["data"], [2, 1])
        self.assertIn("67%", str(chart["description"]))
        won_urls, lost_urls = chart["data"]["urls"]
        self.assertEqual(
            self._titles_behind(won_urls, OpportunityFilter, Opportunity),
            ["won 1", "won 2"],
        )
        self.assertEqual(
            self._titles_behind(lost_urls, OpportunityFilter, Opportunity), ["lost 1"]
        )

    def test_an_admin_dashboard_link_has_no_owner_filter(self):
        url = self._overdue_tasks_kpi(self.admin, "admin")["url"]
        self.assertNotIn("logic=", url)
        self.assertNotIn("field=owner", url)

    # ---- who gets which dashboard ----

    def test_admin_gets_admin_and_my(self):
        from horilla.contrib.dashboard.scopes import get_dashboard_scopes

        self.assertEqual(get_dashboard_scopes(self.admin), ["admin", "my"])

    def test_a_user_who_can_view_all_records_is_an_admin_without_being_superuser(self):
        from horilla.contrib.dashboard.scopes import get_dashboard_scopes

        perm = self.Permission.objects.get(
            content_type__app_label="opportunities", codename="view_opportunity"
        )
        self.loner.user_permissions.add(perm)
        self.assertEqual(
            get_dashboard_scopes(User.objects.get(pk=self.loner.pk)), ["admin", "my"]
        )

    def test_user_with_subordinates_gets_manager_and_my(self):
        from horilla.contrib.dashboard.scopes import get_dashboard_scopes

        self.assertEqual(get_dashboard_scopes(self.manager), ["manager", "my"])

    def test_user_without_subordinates_only_gets_my(self):
        from horilla.contrib.dashboard.scopes import get_dashboard_scopes

        self.assertEqual(get_dashboard_scopes(self.rep), ["my"])
        self.assertEqual(get_dashboard_scopes(self.loner), ["my"])

    def test_labels_follow_the_horilla_hr_style(self):
        from horilla.contrib.dashboard.scopes import SCOPE_LABELS

        self.assertEqual(
            [str(SCOPE_LABELS[s]) for s in ("admin", "manager", "my")],
            ["Admin Dashboard", "Manager Dashboard", "My Dashboard"],
        )

    # ---- picking the dashboard ----

    def _request(self, user, **params):
        request = RequestFactory().get("/", params)
        request.user = user
        return request

    def test_first_visit_lands_on_the_users_main_dashboard(self):
        from horilla.contrib.dashboard.scopes import resolve_dashboard_scope

        self.assertEqual(
            resolve_dashboard_scope(self._request(self.admin)), ("admin", False)
        )
        self.assertEqual(
            resolve_dashboard_scope(self._request(self.manager)), ("manager", False)
        )
        self.assertEqual(
            resolve_dashboard_scope(self._request(self.rep)), ("my", False)
        )

    def test_the_chosen_dashboard_is_remembered(self):
        from horilla.contrib.dashboard.scopes import resolve_dashboard_scope

        self.assertEqual(
            resolve_dashboard_scope(self._request(self.admin, dashboard="my")),
            ("my", False),
        )
        self.assertEqual(
            resolve_dashboard_scope(self._request(self.admin)), ("my", False)
        )
        resolve_dashboard_scope(self._request(self.admin, dashboard="admin"))
        self.assertEqual(
            resolve_dashboard_scope(self._request(self.admin)), ("admin", False)
        )

    def test_a_manager_cannot_open_the_admin_dashboard(self):
        from horilla.contrib.dashboard.scopes import resolve_dashboard_scope

        scope, denied = resolve_dashboard_scope(
            self._request(self.manager, dashboard="admin")
        )
        self.assertEqual((scope, denied), ("manager", True))

    def test_an_unknown_dashboard_is_ignored_quietly(self):
        from horilla.contrib.dashboard.scopes import resolve_dashboard_scope

        self.assertEqual(
            resolve_dashboard_scope(self._request(self.rep, dashboard="nonsense")),
            ("my", False),
        )

    def test_a_remembered_dashboard_the_user_lost_access_to_is_dropped(self):
        from horilla.contrib.dashboard.models import DefaultHomeScopePreference
        from horilla.contrib.dashboard.scopes import resolve_dashboard_scope

        DefaultHomeScopePreference.objects.create(user=self.rep, scope="admin")
        self.assertEqual(
            resolve_dashboard_scope(self._request(self.rep)), ("my", False)
        )

    # ---- whose records ----

    def test_my_dashboard_is_only_the_users_own_records(self):
        from horilla_crm.opportunities.models import Opportunity

        mine = self._opportunity("Mine", self.manager)
        theirs = self._opportunity("Reports", self.rep)
        generator = self._generator(self.manager, "my")
        self.assertEqual(
            set(generator.get_queryset(Opportunity)),
            {mine},
            "My must not include the team",
        )
        self.assertNotIn(theirs, generator.get_queryset(Opportunity))

    def test_manager_dashboard_is_the_user_and_their_team(self):
        from horilla_crm.opportunities.models import Opportunity

        mine = self._opportunity("Mine", self.manager)
        theirs = self._opportunity("Reports", self.rep)
        other = self._opportunity("Other", self.loner)
        got = set(self._generator(self.manager, "manager").get_queryset(Opportunity))
        self.assertEqual(got, {mine, theirs})
        self.assertNotIn(other, got)

    def test_admin_dashboard_is_everything(self):
        from horilla_crm.opportunities.models import Opportunity

        records = {
            self._opportunity("A", self.manager),
            self._opportunity("B", self.rep),
            self._opportunity("C", self.loner),
        }
        self.assertEqual(
            set(self._generator(self.admin, "admin").get_queryset(Opportunity)), records
        )

    def test_my_dashboard_of_an_admin_is_still_only_their_records(self):
        from horilla_crm.opportunities.models import Opportunity

        mine = self._opportunity("Admin's", self.admin)
        self._opportunity("Rep's", self.rep)
        self.assertEqual(
            set(self._generator(self.admin, "my").get_queryset(Opportunity)), {mine}
        )

    def test_a_user_sees_nothing_of_a_model_they_have_no_permission_for(self):
        from horilla_crm.opportunities.models import Opportunity

        self._opportunity("Mine", self.rep)
        self.rep.user_permissions.clear()
        rep = User.objects.get(pk=self.rep.pk)
        self.assertEqual(
            self._generator(rep, "my").get_queryset(Opportunity).count(), 0
        )

    def test_records_waiting_for_approval_or_review_are_not_counted(self):
        """Dashboard counts match the lists, which hide those records (all scopes)."""
        from horilla_crm.opportunities.models import Opportunity

        self._opportunity("Shown", self.admin)
        self._opportunity("Hidden", self.admin)
        hide = mock.patch(
            "horilla.contrib.dashboard.utils.exclude_pending_approval_records",
            side_effect=lambda queryset: queryset.exclude(name="Hidden"),
        )
        with hide:
            for scope in ("admin", "manager", "my"):
                names = set(
                    self._generator(self.admin, scope)
                    .get_queryset(Opportunity)
                    .values_list("name", flat=True)
                )
                self.assertEqual(names, {"Shown"}, scope)

    # ---- what each dashboard contains ----

    def test_my_dashboard_leaves_out_what_compares_people_or_the_company(self):
        keys = self._keys(self.admin, "my")
        for key in (
            "chart.target_attainment_by_owner",
            "chart.open_tasks_by_owner",
            "chart.top_accounts",
            "chart.campaign_return",
        ):
            self.assertNotIn(key, keys)
        self.assertIn("chart.target_progress", keys)

    def test_my_dashboard_is_short_and_personal(self):
        """5 KPI cards and the personal cards, no forecast jargon or analysis charts."""
        bands = {
            b["id"]: b
            for b in self._generator(self.admin, "my").build_home_card_groups()
        }
        self.assertEqual(
            [c["key"] for c in bands["kpis"]["cards"]],
            [
                "kpi.open_deals",
                "kpi.won_deals",
                "kpi.overdue_tasks",
                "kpi.tasks_today",
                "kpi.new_leads",
            ],
        )
        # The approval, review and booking cards, and the priority chart, are only
        # there with something in them
        self.assertEqual(
            [c["key"] for c in bands["cards"]["cards"]],
            [
                "chart.target_progress",
                "chart.my_win_loss",
                "table.deals_closing",
                "table.tasks_due",
                "table.todays_meetings",
            ],
        )

    def _with_registrations(self, registrations, user_scopes):
        """The component keys of each ``(user, scope)`` with extra registrations added."""
        from horilla.contrib.dashboard.utils import DefaultDashboardGenerator

        DefaultDashboardGenerator.extra_models.extend(registrations)
        try:
            return [self._order(user, scope) for user, scope in user_scopes]
        finally:
            for registration in registrations:
                DefaultDashboardGenerator.extra_models.remove(registration)

    def test_a_component_is_shown_where_its_scopes_say(self):
        """Without scopes a component is for Admin and Manager; ``SHARED_SCOPES`` adds
        My; a registration scoped to ``["my"]`` is My only."""
        from horilla.contrib.dashboard.utils import SHARED_SCOPES
        from horilla_crm.opportunities.models import Opportunity

        def kpi(key, **extra):
            return lambda generator, model_info: {
                "key": key,
                "title": key,
                "value": 1,
                **extra,
            }

        admin, manager, my = self._with_registrations(
            [
                {
                    "model": Opportunity,
                    "name": "A",
                    "kpi_func": kpi("kpi.test_shared", scopes=SHARED_SCOPES),
                },
                {"model": Opportunity, "name": "B", "kpi_func": kpi("kpi.test_team")},
                {
                    "model": Opportunity,
                    "name": "C",
                    "scopes": ["my"],
                    "kpi_func": kpi("kpi.test_mine"),
                },
            ],
            [(self.admin, "admin"), (self.manager, "manager"), (self.admin, "my")],
        )

        self.assertTrue({"kpi.test_shared", "kpi.test_team"} <= set(admin))
        self.assertNotIn("kpi.test_mine", admin)
        self.assertTrue({"kpi.test_shared", "kpi.test_team"} <= set(manager))
        self.assertNotIn("kpi.test_mine", manager)
        self.assertIn("kpi.test_shared", my)
        self.assertIn("kpi.test_mine", my)
        self.assertNotIn("kpi.test_team", my)

    def test_my_dashboard_has_no_stage_charts(self):
        keys = self._keys(self.admin, "my")
        self.assertNotIn("chart.deals_by_stage", keys)
        self.assertNotIn("chart.leads_by_stage", keys)

    def test_my_dashboard_is_smaller_than_the_others(self):
        sizes = {
            scope: sum(
                len(b["cards"])
                for b in self._generator(self.admin, scope).build_home_card_groups()
            )
            for scope in ("admin", "manager", "my")
        }
        self.assertLess(sizes["my"], sizes["manager"])
        self.assertLess(sizes["my"], sizes["admin"])

    def test_admin_dashboard_has_the_company_wide_components(self):
        keys = self._keys(self.admin, "admin")
        self.assertIn("chart.top_accounts", keys)
        self.assertIn("chart.campaign_return", keys)
        self.assertIn("chart.target_progress", keys)

    def test_manager_dashboard_has_the_same_components_as_admin(self):
        """Manager is Admin's design on the team's records: nothing is left out."""
        self.assertEqual(
            self._keys(self.manager, "manager"), self._keys(self.admin, "admin")
        )

    def _order(self, user, scope):
        return [
            c["key"]
            for b in self._generator(user, scope).build_home_card_groups()
            for c in b["cards"]
        ]

    def test_admin_and_manager_show_everything_in_the_same_order(self):
        """Manager is Admin's design on the team's records."""
        self.assertEqual(
            self._order(self.admin, "admin"), self._order(self.manager, "manager")
        )

    def test_my_dashboard_has_its_own_short_list(self):
        mine = self._order(self.admin, "my")
        self.assertNotEqual(mine, self._order(self.admin, "admin"))
        # Today's schedule comes first among the charts and tables
        cards = [k for k in mine if not k.startswith("kpi.")]
        self.assertEqual(cards[0], "chart.target_progress")

    def test_charts_and_tables_flow_in_one_grid_so_nothing_leaves_a_gap(self):
        for scope in ("admin", "manager", "my"):
            ids = [
                b["id"]
                for b in self._generator(self.admin, scope).build_home_card_groups()
            ]
            self.assertEqual(ids, ["kpis", "cards"], scope)

    def test_every_dashboard_starts_with_the_kpi_cards_like_the_old_home_page(self):
        for scope in ("admin", "manager", "my"):
            card_groups = self._generator(self.admin, scope).build_home_card_groups()
            self.assertEqual(card_groups[0]["id"], "kpis", scope)
            self.assertTrue(
                all(c["type"] == "kpi" for c in card_groups[0]["cards"]), scope
            )

    def test_a_component_is_on_a_dashboard_once(self):
        for scope in ("admin", "manager", "my"):
            card_groups = self._generator(self.admin, scope).build_home_card_groups()
            keys = [c["key"] for b in card_groups for c in b["cards"]]
            self.assertEqual(len(keys), len(set(keys)), scope)

    def test_saved_order_moves_cards_inside_their_card_group_only(self):
        from horilla.contrib.dashboard.views.home import (
            _apply_saved_order,
            _card_groups_layout,
        )

        card_groups = self._generator(self.admin, "admin").build_home_card_groups()
        default = _card_groups_layout(card_groups)
        reordered = {**default, "cards": list(reversed(default["cards"]))}
        got = _card_groups_layout(_apply_saved_order(card_groups, reordered))
        self.assertEqual(got, reordered)
        self.assertEqual(got["kpis"], default["kpis"])

    def test_a_saved_order_with_unknown_keys_does_not_break_the_page(self):
        from horilla.contrib.dashboard.views.home import _apply_saved_order

        card_groups = self._generator(self.admin, "admin").build_home_card_groups()
        card_groups = _apply_saved_order(
            card_groups, {"kpis": ["kpi.gone", "kpi.won_deals"]}
        )
        self.assertEqual(card_groups[0]["cards"][0]["key"], "kpi.won_deals")

    # ---- approvals, reviews and bookings on My Dashboard ----

    def _my_keys(self, user):
        return self._keys(user, "my")

    def test_the_three_job_cards_are_hidden_while_there_is_nothing(self):
        keys = self._my_keys(self.rep)
        for key in (
            "table.pending_approvals",
            "table.pending_reviews",
            "table.upcoming_bookings",
        ):
            self.assertNotIn(key, keys)

    def test_pending_review_jobs_show_only_for_the_assigned_user(self):
        from horilla.contrib.core.models import HorillaContentType
        from horilla.contrib.process.reviews.models import ReviewJob, ReviewProcess
        from horilla_crm.opportunities.models import Opportunity

        opportunity = self._opportunity("Needs review", self.rep)
        process = ReviewProcess.objects.create(
            title="Deal review",
            model=HorillaContentType.objects.get_for_model(Opportunity),
            review_fields=["name"],
            company=self.company,
        )
        ReviewJob.objects.create(
            reviews=process,
            content_type=HorillaContentType.objects.get_for_model(Opportunity),
            object_id=opportunity.pk,
            assigned_to=self.rep,
            company=self.company,
        )
        self.assertIn("table.pending_reviews", self._my_keys(self.rep))
        self.assertNotIn("table.pending_reviews", self._my_keys(self.manager))
        bands = self._generator(self.rep, "my").build_home_card_groups()
        card = next(
            c for b in bands for c in b["cards"] if c["key"] == "table.pending_reviews"
        )
        self.assertEqual(card["data"]["total_records_count"], 1)
        self.assertEqual(card["data"]["title"], "Pending Reviews")

    def test_a_finished_review_job_is_not_shown(self):
        from horilla.contrib.core.models import HorillaContentType
        from horilla.contrib.process.reviews.models import ReviewJob, ReviewProcess
        from horilla_crm.opportunities.models import Opportunity

        opportunity = self._opportunity("Done", self.rep)
        content_type = HorillaContentType.objects.get_for_model(Opportunity)
        process = ReviewProcess.objects.create(
            title="Deal review",
            model=content_type,
            review_fields=["name"],
            company=self.company,
        )
        ReviewJob.objects.create(
            reviews=process,
            content_type=content_type,
            object_id=opportunity.pk,
            assigned_to=self.rep,
            status=ReviewJob.STATUS_APPROVED,
            company=self.company,
        )
        self.assertNotIn("table.pending_reviews", self._my_keys(self.rep))

    def test_pending_approvals_show_only_for_their_approver(self):
        from horilla.contrib.core.models import HorillaContentType
        from horilla.contrib.process.approvals.models import (
            ApprovalInstance,
            ApprovalRule,
        )
        from horilla_crm.opportunities.models import Opportunity

        opportunity = self._opportunity("Needs approval", self.manager)
        content_type = HorillaContentType.objects.get_for_model(Opportunity)
        rule = ApprovalRule.objects.create(
            name="Big deals", model=content_type, company=self.company
        )
        ApprovalInstance.objects.create(
            rule=rule,
            content_type=content_type,
            object_id=str(opportunity.pk),
            requested_by=self.manager,
            company=self.company,
        )
        base = "horilla.contrib.process.approvals.dashboard"
        with mock.patch(
            f"{base}.get_pending_user_steps", return_value=[object()]
        ), mock.patch(
            f"{base}.user_matches_approver_step",
            side_effect=lambda user, step, instance=None: user.pk == self.rep.pk,
        ):
            self.assertIn("table.pending_approvals", self._my_keys(self.rep))
            self.assertNotIn("table.pending_approvals", self._my_keys(self.manager))
            self.assertNotIn("table.pending_approvals", self._my_keys(self.admin))

    def _booking(self, host, start, status="confirmed"):
        from datetime import timedelta

        from booking.models import Booking, BookingPage

        page, _created = BookingPage.objects.get_or_create(
            slug=f"page-{host.pk}",
            defaults={"title": "Intro call", "host": host, "company": self.company},
        )
        return Booking.objects.create(
            booking_page=page,
            booker_name="Visitor",
            booker_email="visitor@example.com",
            start_datetime=start,
            end_datetime=start + timedelta(minutes=30),
            status=status,
            company=self.company,
        )

    def test_upcoming_bookings_show_for_the_host_only(self):
        from datetime import timedelta

        from django.utils import timezone

        self._booking(self.rep, timezone.now() + timedelta(days=1))
        self.assertIn("table.upcoming_bookings", self._my_keys(self.rep))
        self.assertNotIn("table.upcoming_bookings", self._my_keys(self.loner))

    def test_past_and_cancelled_bookings_are_not_shown(self):
        from datetime import timedelta

        from django.utils import timezone

        self._booking(self.rep, timezone.now() - timedelta(days=1))
        self._booking(self.rep, timezone.now() + timedelta(days=1), status="cancelled")
        self.assertNotIn("table.upcoming_bookings", self._my_keys(self.rep))

    def test_the_job_cards_are_only_on_my_dashboard(self):
        from datetime import timedelta

        from django.utils import timezone

        self._booking(self.admin, timezone.now() + timedelta(days=1))
        self.assertIn("table.upcoming_bookings", self._my_keys(self.admin))
        self.assertNotIn("table.upcoming_bookings", self._keys(self.admin, "admin"))

    def _stage_lookup(self, user, **params):
        """Ask the Stage value picker of the Opportunity filter panel for options."""
        self.client.login(username=user.username, password="pass")
        return self.client.get(
            reverse(
                "generics:model_select2",
                kwargs={"app_label": "opportunities", "model_name": "OpportunityStage"},
            ),
            {
                "field_name": "stage",
                "filter_class": "horilla_crm.opportunities.filters.OpportunityFilter",
                **params,
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

    def test_a_user_without_stage_permission_still_sees_the_stage_in_the_filter_panel(
        self,
    ):
        """A Won Deals link opens the list filtered by stage, and the panel names the stage."""
        from horilla_crm.opportunities.models import OpportunityStage

        won = OpportunityStage.objects.create(
            name="Closed Won",
            order=9,
            probability=100,
            stage_type="won",
            company=self.company,
        )
        self.assertFalse(self.rep.has_perm("opportunities.view_opportunitystage"))
        response = self._stage_lookup(self.rep, ids=str(won.pk))
        self.assertEqual(
            [row["text"] for row in response.json()["results"]], ["Closed Won"]
        )

    def test_the_stage_lookup_stays_closed_for_a_user_who_cannot_see_deals(self):
        """No view access to deals: the lookup answers nothing."""
        from horilla_crm.opportunities.models import OpportunityStage

        won = OpportunityStage.objects.create(
            name="Closed Won",
            order=9,
            probability=100,
            stage_type="won",
            company=self.company,
        )
        outsider = User.objects.create_user(
            username="outsider",
            email="outsider@example.com",
            password="pass",
            company=self.company,
        )
        response = self._stage_lookup(outsider, ids=str(won.pk))
        self.assertEqual(response.json()["results"], [])

    def test_the_job_cards_render_on_my_page(self):
        from datetime import timedelta

        from django.utils import timezone

        self._booking(self.rep, timezone.now() + timedelta(days=1))
        response = self._home(self.rep)
        self.assertContains(response, "Upcoming Bookings")
        self.assertContains(response, "Visitor")

    # ---- the page ----

    def _home(self, user, **params):
        self.client.login(username=user.username, password="pass")
        # The app's middleware adds ?section=home to the bare URL
        return self.client.get(
            reverse("dashboard:home_view"), {"section": "home", **params}
        )

    def test_admin_page_shows_the_switch_to_my_dashboard(self):
        response = self._home(self.admin)
        self.assertContains(response, "Admin Dashboard")
        self.assertContains(response, "My Dashboard")
        self.assertContains(response, "dashboard=my")
        self.assertEqual(response.context["dashboard_scope"], "admin")

    def test_manager_page_has_no_admin_entry(self):
        response = self._home(self.manager)
        self.assertEqual(response.context["dashboard_scope"], "manager")
        self.assertContains(response, "Manager Dashboard")
        self.assertNotContains(response, "dashboard=admin")
        self.assertNotContains(response, "Admin Dashboard")

    def test_user_without_subordinates_sees_no_dropdown(self):
        response = self._home(self.loner)
        self.assertEqual(response.context["dashboard_scope"], "my")
        self.assertContains(response, "My Dashboard")
        self.assertNotContains(response, "scopeSwitchLabel")
        self.assertNotContains(response, "dashboard=")

    def test_my_page_renders_the_target_progress_card(self):
        response = self._home(self.rep)
        self.assertContains(response, "Target Progress")

    def test_switching_to_my_dashboard_changes_the_page(self):
        response = self._home(self.admin, dashboard="my")
        self.assertEqual(response.context["dashboard_scope"], "my")
        self.assertContains(response, "My Dashboard")

    def test_asking_for_a_dashboard_without_access_shows_a_message(self):
        response = self._home(
            self.manager,
            dashboard="admin",
        )
        self.assertEqual(response.context["dashboard_scope"], "manager")
        messages_list = [str(m) for m in response.context["messages"]]
        self.assertIn("You don't have access to that dashboard.", messages_list)

    def test_the_setup_guide_is_only_on_the_admin_dashboard(self):
        self.assertIsNone(
            self._home(self.admin, dashboard="my").context.get("onboarding")
        )
        self.assertIsNone(self._home(self.manager).context.get("onboarding"))

    # ---- saving a layout ----

    def _defaults(self, user, scope):
        generator = self._generator(user, scope)
        return {
            b["id"]: [c["key"] for c in b["cards"]]
            for b in generator.build_home_card_groups()
        }

    def _save(self, user, scope, card_groups):
        import json

        self.client.login(username=user.username, password="pass")
        response = self.client.post(
            reverse("dashboard:save_default_home_layout_order"),
            data=json.dumps({"scope": scope, "order": card_groups}),
            content_type="application/json",
        )
        return response.json()

    def _swap(self, user, scope):
        default = self._defaults(user, scope)
        group_id = next(i for i, keys in default.items() if len(keys) > 1)
        return {**default, group_id: list(reversed(default[group_id]))}, default

    def test_saving_a_layout_is_remembered_for_that_dashboard_only(self):
        from horilla.contrib.dashboard.models import DefaultHomeLayoutOrder

        swapped, _default = self._swap(self.admin, "my")
        result = self._save(self.admin, "my", swapped)
        self.assertTrue(result["success"], result)
        self.assertTrue(result["is_custom"])
        saved = DefaultHomeLayoutOrder.objects.get(
            user=self.admin, dashboard=None, scope="my"
        )
        self.assertEqual(saved.order, swapped)
        self.assertFalse(
            DefaultHomeLayoutOrder.objects.filter(
                user=self.admin, scope="admin"
            ).exists()
        )

    def test_a_saved_layout_is_applied_on_the_page(self):
        swapped, default = self._swap(self.admin, "my")
        self._save(self.admin, "my", swapped)
        response = self._home(self.admin, dashboard="my")
        shown = {
            b["id"]: [c["key"] for c in b["cards"]]
            for b in response.context["home_card_groups"]
        }
        self.assertEqual(shown, swapped)
        self.assertTrue(response.context["user_has_custom_default_home_layout"])

    def test_each_dashboard_keeps_its_own_layout(self):
        swapped, _default = self._swap(self.admin, "my")
        self._save(self.admin, "my", swapped)
        response = self._home(self.admin, dashboard="admin")
        self.assertFalse(response.context["user_has_custom_default_home_layout"])

    def test_saving_the_default_order_removes_the_custom_layout(self):
        from horilla.contrib.dashboard.models import DefaultHomeLayoutOrder

        swapped, default = self._swap(self.admin, "my")
        self._save(self.admin, "my", swapped)
        result = self._save(self.admin, "my", default)
        self.assertTrue(result["success"])
        self.assertFalse(result["is_custom"])
        self.assertFalse(
            DefaultHomeLayoutOrder.objects.filter(user=self.admin).exists()
        )

    def test_a_card_cannot_be_moved_to_another_card_group(self):
        default = self._defaults(self.admin, "my")
        first, second = list(default)[:2]
        moved = {
            **default,
            first: default[first][1:],
            second: default[second] + [default[first][0]],
        }
        self.assertFalse(self._save(self.admin, "my", moved)["success"])

    def test_a_card_cannot_be_removed(self):
        default = self._defaults(self.admin, "my")
        first = next(iter(default))
        self.assertFalse(
            self._save(self.admin, "my", {**default, first: default[first][:-1]})[
                "success"
            ]
        )

    def test_a_card_group_cannot_be_dropped(self):
        default = self._defaults(self.admin, "my")
        default.pop(next(iter(default)))
        self.assertFalse(self._save(self.admin, "my", default)["success"])

    def test_the_old_position_based_format_is_refused(self):
        self.client.login(username="admin", password="pass")
        import json

        response = self.client.post(
            reverse("dashboard:save_default_home_layout_order"),
            data=json.dumps(
                {
                    "scope": "my",
                    "order": {"kpi": ["default-kpi-0"], "chartsAndTables": []},
                }
            ),
            content_type="application/json",
        )
        self.assertFalse(response.json()["success"])

    def test_nobody_can_save_a_layout_for_a_dashboard_they_cannot_open(self):
        from horilla.contrib.dashboard.models import DefaultHomeLayoutOrder

        swapped, _default = self._swap(self.admin, "admin")
        result = self._save(self.rep, "admin", swapped)
        self.assertFalse(result["success"])
        self.assertFalse(DefaultHomeLayoutOrder.objects.filter(user=self.rep).exists())

    def test_reset_removes_only_that_dashboards_layout(self):
        from horilla.contrib.dashboard.models import DefaultHomeLayoutOrder

        for scope in ("admin", "my"):
            swapped, _default = self._swap(self.admin, scope)
            self._save(self.admin, scope, swapped)
        self.client.post(
            reverse("dashboard:reset_default_home_layout_order"), {"scope": "my"}
        )
        self.assertEqual(
            set(
                DefaultHomeLayoutOrder.objects.filter(user=self.admin).values_list(
                    "scope", flat=True
                )
            ),
            {"admin"},
        )

    def test_reset_for_a_dashboard_the_user_cannot_open_is_refused(self):
        self.client.login(username="rep", password="pass")
        response = self.client.post(
            reverse("dashboard:reset_default_home_layout_order"), {"scope": "admin"}
        )
        self.assertFalse(response.json()["success"])

    # ---- the migration ----

    def test_the_migration_clears_position_based_layouts_only(self):
        import importlib

        from django.apps import apps as django_apps

        from horilla.contrib.dashboard.models import DefaultHomeLayoutOrder

        migration = importlib.import_module(
            "horilla.contrib.dashboard.migrations.0006_defaulthomescopepreference_and_more"
        )
        dashboard = Dashboard.objects.create(
            name="Sales", dashboard_owner=self.admin, company=self.company
        )
        old = DefaultHomeLayoutOrder.objects.create(
            user=self.admin, dashboard=None, order={"kpi": ["default-kpi-0"]}
        )
        custom = DefaultHomeLayoutOrder.objects.create(
            user=self.admin, dashboard=dashboard, order={"kpi": [1]}
        )
        migration.clear_position_based_home_layouts(django_apps, None)
        self.assertFalse(DefaultHomeLayoutOrder.objects.filter(pk=old.pk).exists())
        self.assertTrue(DefaultHomeLayoutOrder.objects.filter(pk=custom.pk).exists())
