"""Tests for which models the Export Data and Import Data pages offer."""

# Third-party imports (Django)
from django.contrib.auth.signals import user_logged_in
from django.test import TestCase
from django.urls import reverse

# First-party / Horilla imports
from login_history.models import post_login

from horilla.auth.models import User
from horilla.contrib.core.models import Company
from horilla.registry.feature import FEATURE_REGISTRY

# Models that were taken off the Export page, and models that were added to it.
REMOVED = {"ReportFolder", "ApprovalInstance", "AgentMapping", "CallProvider"}
ADDED = {"Holiday", "TeamRole", "CustomerRole", "PartnerRole"}


class ExportModelListTests(TestCase):
    """The Select Module list on /export-view/."""

    def setUp(self):
        # django-login-history reads request.META["HTTP_USER_AGENT"] on login,
        # which the test client's force_login does not send
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        company = Company.objects.create(name="Acme")
        admin = User.objects.create_user(
            username="exporter",
            email="exporter@example.com",
            password="x",
            company=company,
            contact_number="09123456789",
            is_superuser=True,
        )
        self.client.force_login(admin)

    def offered(self):
        """Names of the models offered in the Select Module list."""
        response = self.client.get(reverse("core:export_view"))
        return {module["name"] for module in response.context["modules"]}

    def test_removed_models_are_not_offered(self):
        """Report Folder, Approval Instance, Agent Mapping and Call Provider are gone."""
        self.assertFalse(REMOVED & self.offered())

    def test_added_models_are_offered(self):
        """Holiday and the team, customer and partner roles can be exported."""
        self.assertTrue(ADDED <= self.offered())

    def test_schedule_button_posts_the_selection(self):
        """The Schedule button posts the selection: the column list is too long for a URL."""
        html = self.client.get(reverse("core:export_view")).content.decode()
        button = html[html.index('id="scheduleBtn"') :].split(">", 1)[0]
        self.assertIn(f'hx-post="{reverse("mail:schedule_modal")}"', button)
        self.assertNotIn("hx-get", button)

    def test_report_is_still_offered(self):
        """Only the report folder was removed, not the reports themselves."""
        self.assertIn("Report", self.offered())


class ImportModelListTests(TestCase):
    """The models registered for import."""

    @staticmethod
    def importable():
        """Names of the models registered for import."""
        return {model.__name__ for model in FEATURE_REGISTRY["import_models"]}

    def test_roles_can_be_imported(self):
        """Team, customer and partner roles support import."""
        self.assertTrue(
            {"TeamRole", "CustomerRole", "PartnerRole"} <= self.importable()
        )

    def test_report_folder_cannot_be_imported(self):
        """Report Folder is off the import list, while Report stays on it."""
        self.assertNotIn("ReportFolder", self.importable())
        self.assertIn("Report", self.importable())
