"""
Tests for choosing the mail server of a scheduled export: the server order, the
required-server validation, the data migration for existing schedules, the
schedule modal and create view, and the task that sends the email.
"""

# Standard library imports
from datetime import timedelta
from importlib import import_module
from unittest import mock

# Third-party imports (Django)
from django.apps import apps as django_apps
from django.contrib.auth.models import Permission
from django.contrib.auth.signals import user_logged_in
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

# First-party / Horilla imports
from login_history.models import post_login

from horilla.auth.models import User
from horilla.contrib.core.models import Company
from horilla.contrib.mail.export_schedule_tasks import (
    execute_scheduled_export,
    process_scheduled_exports,
    send_export_email,
)
from horilla.contrib.mail.export_schedule_utils import (
    ExportMailError,
    get_default_export_mail_server,
    resolve_export_mail_server,
)
from horilla.contrib.mail.models import ExportSchedule, HorillaMailConfiguration
from horilla.contrib.notifications.models import Notification
from horilla.contrib.utils.middlewares import _thread_local
from horilla.registry.feature import FEATURE_REGISTRY

HTMX = {"HTTP_HX_REQUEST": "true"}


class ExportMailTestCase(TestCase):
    """Two companies, a user and helpers to create mail servers and schedules."""

    def setUp(self):
        super().setUp()
        self.company = Company.objects.create(name="Acme")
        self.other = Company.objects.create(name="Globex")
        self.user = User.objects.create_user(
            username="exporter",
            email="exporter@example.com",
            password="x",
            company=self.company,
            contact_number="09123456789",
            is_superuser=True,
        )
        self._age = 0

    def server(self, company="acme", channel="outgoing", **fields):
        """
        Create a mail server. Each one is created a day after the previous, so
        "oldest" is unambiguous. ``company`` is "acme", "other" or None (global).
        """
        companies = {"acme": self.company, "other": self.other, None: None}
        self._age += 1
        values = {
            "type": "mail",
            "mail_channel": channel,
            "host": "localhost",
            "from_email": f"server{self._age}@example.com",
            "username": f"server{self._age}",
            "company": companies[company],
            "is_primary": False,
        }
        values.update(fields)
        created = HorillaMailConfiguration.all_objects.create(**values)
        # Saving the very first server (or any primary) flips is_primary, so
        # set the flag and the age directly.
        HorillaMailConfiguration.all_objects.filter(pk=created.pk).update(
            is_primary=values["is_primary"],
            created_at=timezone.now() - timedelta(days=100 - self._age),
        )
        created.refresh_from_db()
        return created

    def schedule(self, mail_server=None, company="acme", **fields):
        """Save an export schedule (``save()`` runs no validation)."""
        values = {
            "user": self.user,
            "company": self.company if company == "acme" else self.other,
            "modules": ["Company"],
            "export_format": "csv",
            "frequency": "daily",
            "start_date": timezone.now().date(),
            "mail_server": mail_server,
        }
        values.update(fields)
        return ExportSchedule.objects.create(**values)


class CleanValidationTests(ExportMailTestCase):
    """``ExportSchedule.clean()`` requires a mail server that can send."""

    def errors(self, server, company=None):
        """The mail_server errors of a schedule using ``server``."""
        schedule = ExportSchedule(company=company or self.company, mail_server=server)
        try:
            schedule.clean()
        except ValidationError as exc:
            return exc.message_dict["mail_server"]
        return []

    def test_a_server_is_required(self):
        """A schedule without a mail server is rejected."""
        self.assertEqual(self.errors(None), ["Select a mail server."])

    def test_company_and_global_outgoing_servers_pass(self):
        """The company's own server and a global server are both accepted."""
        self.assertEqual(self.errors(self.server("acme")), [])
        self.assertEqual(self.errors(self.server(None)), [])

    def test_other_company_incoming_and_inactive_servers_are_rejected(self):
        """Another company's, an incoming and an inactive server are invalid."""
        invalid = ["Invalid mail server selected."]
        self.assertEqual(self.errors(self.server("other")), invalid)
        self.assertEqual(self.errors(self.server("acme", channel="incoming")), invalid)
        self.assertEqual(self.errors(self.server("acme", is_active=False)), invalid)

    def test_partial_save_works_without_a_server(self):
        """The task's ``update_fields`` save still works on a legacy empty row."""
        schedule = self.schedule(mail_server=None)
        schedule.last_status = "failed"
        schedule.save(update_fields=["last_status"])
        schedule.refresh_from_db()
        self.assertEqual(schedule.last_status, "failed")


class ServerOrderTests(ExportMailTestCase):
    """Saved server, then primary, then the oldest; global servers last."""

    def test_company_primary_wins_over_older_servers(self):
        """The company primary beats an older non-primary server."""
        self.server("acme")
        primary = self.server("acme", is_primary=True)
        self.assertEqual(get_default_export_mail_server(self.company), primary)

    def test_without_a_primary_the_oldest_server_is_used(self):
        """No primary: the oldest created outgoing server."""
        oldest = self.server("acme")
        self.server("acme")
        self.server("acme")
        self.assertEqual(get_default_export_mail_server(self.company), oldest)

    def test_company_servers_come_before_global_ones(self):
        """A company server wins over a global primary."""
        self.server(None, is_primary=True)
        own = self.server("acme")
        self.assertEqual(get_default_export_mail_server(self.company), own)

    def test_global_primary_is_the_fallback(self):
        """A company with no server uses the global primary, then the oldest."""
        self.server(None)
        global_primary = self.server(None, is_primary=True)
        self.assertEqual(get_default_export_mail_server(self.company), global_primary)

    def test_incoming_inactive_and_other_company_servers_are_ignored(self):
        """Only active outgoing servers of the company, or global ones, count."""
        self.server("acme", channel="incoming")
        self.server("acme", is_active=False)
        self.server("other")
        self.assertIsNone(get_default_export_mail_server(self.company))

    def test_a_usable_saved_server_wins(self):
        """The server saved on the schedule beats the primary."""
        saved = self.server("acme")
        self.server("acme", is_primary=True)
        self.assertEqual(resolve_export_mail_server(self.company, saved), saved)

    def test_an_unusable_saved_server_falls_back_to_the_default(self):
        """A deactivated saved server is replaced by the default."""
        saved = self.server("acme", is_active=False)
        primary = self.server("acme", is_primary=True)
        self.assertEqual(resolve_export_mail_server(self.company, saved), primary)


class DataMigrationTests(ExportMailTestCase):
    """The data migration that gives existing schedules a mail server."""

    @staticmethod
    def migrate():
        """Run the data migration against the test database."""
        module = import_module(
            "horilla.contrib.mail.migrations.0014_populate_exportschedule_mail_server"
        )
        module.assign_mail_servers(django_apps, None)

    def refreshed(self, schedule):
        """The schedule's mail server after the migration."""
        schedule.refresh_from_db()
        return schedule.mail_server

    def test_company_primary_is_assigned(self):
        """A company with a primary server gets it."""
        self.server("acme")
        primary = self.server("acme", is_primary=True)
        schedule = self.schedule()
        self.migrate()
        self.assertEqual(self.refreshed(schedule), primary)

    def test_company_without_primary_gets_its_oldest_server(self):
        """No primary: the company's oldest server."""
        oldest = self.server("acme")
        self.server("acme")
        schedule = self.schedule()
        self.migrate()
        self.assertEqual(self.refreshed(schedule), oldest)

    def test_each_company_is_handled_on_its_own(self):
        """Two companies with different servers each get their own."""
        acme = self.server("acme", is_primary=True)
        globex = self.server("other", is_primary=True)
        first = self.schedule(company="acme")
        second = self.schedule(company="other")
        self.migrate()
        self.assertEqual(self.refreshed(first), acme)
        self.assertEqual(self.refreshed(second), globex)

    def test_global_server_is_used_when_the_company_has_none(self):
        """A company with no server of its own falls back to the global one."""
        global_primary = self.server(None, is_primary=True)
        schedule = self.schedule()
        self.migrate()
        self.assertEqual(self.refreshed(schedule), global_primary)

    def test_schedule_stays_empty_without_any_server(self):
        """No usable server at all: the field is left empty."""
        self.server("acme", channel="incoming")
        self.server("acme", is_active=False)
        schedule = self.schedule()
        self.migrate()
        self.assertIsNone(self.refreshed(schedule))

    def test_existing_choice_is_kept_and_rerunning_changes_nothing(self):
        """A schedule that already has a server is untouched, even on a re-run."""
        chosen = self.server("acme")
        self.server("acme", is_primary=True)
        kept = self.schedule(mail_server=chosen)
        filled = self.schedule()
        self.migrate()
        first_pass = self.refreshed(filled)
        self.migrate()
        self.assertEqual(self.refreshed(kept), chosen)
        self.assertEqual(self.refreshed(filled), first_pass)


class ScheduleViewTests(ExportMailTestCase):
    """The schedule modal and the create view."""

    def setUp(self):
        super().setUp()
        # django-login-history reads request.META["HTTP_USER_AGENT"] on login,
        # which the test client's force_login does not send
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.client.force_login(self.user)

    def post_data(self, **extra):
        """A valid schedule form, with ``extra`` fields overriding it."""
        data = {
            "module": ["Company"],
            "export_format": "csv",
            "frequency": "daily",
            "start_date": timezone.now().date().isoformat(),
        }
        data.update(extra)
        return data

    def open_modal(self, **params):
        """
        Open the schedule modal the way the pages do: a saved schedule is opened
        by id with GET, a new one posts the Export page's selection in the body.
        """
        url = reverse("mail:schedule_modal")
        if "id" in params:
            return self.client.get(url, params, **HTMX)
        return self.client.post(url, {"module": "Company", **params}, **HTMX)

    def test_new_schedule_keeps_the_selected_columns(self):
        """The columns picked on the Export page arrive in the POST body and are preselected."""
        self.server("acme")
        response = self.open_modal(expo_Company_field=["name", "email"])
        fields = response.context["schedule_modules"][0]["fields"]
        checked = {field["name"] for field in fields if field["checked"]}
        self.assertEqual(checked, {"name", "email"})

    def test_the_whole_export_page_selection_fits_in_the_body(self):
        """Every module's every column (what the page sends) opens the modal fine."""
        self.server("acme")
        selection = {"module": "Company", "export_format": "xlsx"}
        for model in FEATURE_REGISTRY["export_models"]:
            selection[f"expo_{model.__name__}_field"] = [
                field.name for field in model._meta.fields
            ]
        response = self.client.post(reverse("mail:schedule_modal"), selection, **HTMX)
        self.assertTemplateUsed(response, "export_schedule/schedule_modal.html")
        self.assertEqual(response.context["selected_modules"], ["Company"])

    def test_a_new_schedule_can_still_be_opened_with_get(self):
        """GET parameters keep working for a new schedule."""
        self.server("acme")
        response = self.client.get(
            reverse("mail:schedule_modal"), {"module": "Company"}, **HTMX
        )
        self.assertTemplateUsed(response, "export_schedule/schedule_modal.html")

    def test_no_module_selected_closes_the_modal(self):
        """Posting without a module closes the modal instead of opening it."""
        self.server("acme")
        response = self.client.post(reverse("mail:schedule_modal"), {}, **HTMX)
        self.assertTemplateNotUsed(response, "export_schedule/schedule_modal.html")

    def test_modal_shows_the_popup_when_no_server_exists(self):
        """No outgoing server: the Mail Configuration Required popup replaces the modal."""
        response = self.open_modal()
        self.assertTemplateUsed(
            response, "export_schedule/schedule_mail_config_popup.html"
        )
        self.assertContains(response, "Mail Configuration Required")
        self.assertNotContains(response, 'name="mail_server"')

    def test_modal_preselects_the_primary_server(self):
        """The select lists the servers and preselects the primary."""
        self.server("acme")
        primary = self.server("acme", is_primary=True)
        response = self.open_modal()
        self.assertTemplateUsed(response, "export_schedule/schedule_modal.html")
        self.assertEqual(response.context["selected_mail_server_id"], primary.pk)
        self.assertEqual(len(response.context["mail_servers"]), 2)

    def test_modal_preselects_the_oldest_server_without_a_primary(self):
        """No primary: the oldest server is preselected."""
        oldest = self.server("acme")
        self.server("acme")
        response = self.open_modal()
        self.assertEqual(response.context["selected_mail_server_id"], oldest.pk)

    def test_editing_preselects_the_saved_server(self):
        """Editing a schedule shows the server saved on it, not the primary."""
        saved = self.server("acme")
        self.server("acme", is_primary=True)
        schedule = self.schedule(mail_server=saved)
        response = self.open_modal(id=schedule.pk)
        self.assertEqual(response.context["selected_mail_server_id"], saved.pk)

    def test_create_saves_the_chosen_server(self):
        """A valid server is stored on the new schedule."""
        server = self.server("acme")
        self.server("acme", is_primary=True)
        self.client.post(
            reverse("mail:schedule_create"),
            self.post_data(mail_server=server.pk),
            **HTMX,
        )
        self.assertEqual(ExportSchedule.objects.get().mail_server, server)

    def test_create_requires_a_server(self):
        """Posting without a mail server shows an error and saves nothing."""
        self.server("acme")
        response = self.client.post(
            reverse("mail:schedule_create"), self.post_data(), **HTMX
        )
        self.assertContains(response, "Select a mail server.")
        self.assertFalse(ExportSchedule.objects.exists())

    def test_create_rejects_another_companys_server(self):
        """A server of another company cannot be used."""
        self.server("acme")
        foreign = self.server("other")
        response = self.client.post(
            reverse("mail:schedule_create"),
            self.post_data(mail_server=foreign.pk),
            **HTMX,
        )
        self.assertContains(response, "Invalid mail server selected.")
        self.assertFalse(ExportSchedule.objects.exists())

    def test_failed_edit_keeps_editing_the_same_schedule(self):
        """A validation error on edit keeps the schedule id, so Save does not create a copy."""
        saved = self.server("acme")
        schedule = self.schedule(mail_server=saved)
        response = self.client.post(
            reverse("mail:schedule_create"),
            self.post_data(schedule_id=schedule.pk, mail_server="", start_date=""),
            **HTMX,
        )
        self.assertEqual(response.context["schedule_id"], schedule.pk)

    def test_edit_updates_the_server_and_allows_a_retry(self):
        """Saving an edit stores the new server and clears today's failed attempt."""
        old = self.server("acme")
        new = self.server("acme")
        schedule = self.schedule(
            mail_server=old,
            last_status="failed",
            last_attempt=timezone.now().date(),
        )
        self.client.post(
            reverse("mail:schedule_create"),
            self.post_data(schedule_id=schedule.pk, mail_server=new.pk),
            **HTMX,
        )
        schedule.refresh_from_db()
        self.assertEqual(schedule.mail_server, new)
        self.assertIsNone(schedule.last_attempt)


class ScheduleListAndDetailTests(ExportMailTestCase):
    """The schedule list and detail show the server and the last status."""

    def setUp(self):
        super().setUp()
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.client.force_login(self.user)

    def test_list_shows_server_and_failed_status(self):
        """A failed schedule shows its mail server's address and a Failed marker."""
        server = self.server("acme", display_name="Sales", from_email="s@example.com")
        self.schedule(
            mail_server=server, last_status="failed", last_error="Connection refused"
        )
        response = self.client.get(reverse("mail:schedule_export_list"), **HTMX)
        self.assertContains(response, "s@example.com")
        self.assertContains(response, "Failed")
        self.assertContains(response, "Connection refused")

    def test_list_marks_a_schedule_without_a_server(self):
        """A legacy schedule with no server says so."""
        self.schedule(mail_server=None)
        response = self.client.get(reverse("mail:schedule_export_list"), **HTMX)
        self.assertContains(response, "Not set")

    def test_detail_shows_server_and_error(self):
        """The detail popup shows the mail server and the last error."""
        server = self.server("acme", display_name="Sales", from_email="s@example.com")
        schedule = self.schedule(
            mail_server=server, last_status="failed", last_error="Connection refused"
        )
        response = self.client.get(schedule.get_detail_url(), **HTMX)
        self.assertContains(response, "s@example.com")
        self.assertContains(response, "Connection refused")


class SendExportEmailTests(ExportMailTestCase):
    """The email goes through the right server, and failures are not silent."""

    def send(self, mail_server=None, sent=1):
        """
        Call ``send_export_email`` with a mocked send; return the server id the
        backend would have seen.
        """
        seen = {}

        def fake_send(message, fail_silently=False):
            seen["from_mail_id"] = getattr(_thread_local, "from_mail_id", None)
            return sent

        with mock.patch("django.core.mail.EmailMultiAlternatives.send", fake_send):
            send_export_email(
                self.user,
                "csv",
                [],
                ["Company"],
                company=self.company,
                mail_server=mail_server,
            )
        return seen.get("from_mail_id")

    def test_no_server_raises_instead_of_failing_silently(self):
        """With no outgoing server nothing is sent and the export fails."""
        with self.assertRaises(ExportMailError):
            self.send()

    def test_saved_server_is_used(self):
        """The server saved on the schedule is the one handed to the backend."""
        self.server("acme", is_primary=True)
        chosen = self.server("acme")
        self.assertEqual(self.send(mail_server=chosen), chosen.pk)

    def test_default_server_is_used_without_a_saved_one(self):
        """A legacy schedule without a server uses the company primary."""
        primary = self.server("acme", is_primary=True)
        self.server("acme")
        self.assertEqual(self.send(), primary.pk)

    def test_a_send_that_returns_zero_is_a_failure(self):
        """A server that swallows the error (send() == 0) still fails the export."""
        server = self.server("acme")
        with self.assertRaises(ExportMailError):
            self.send(mail_server=server, sent=0)

    def test_thread_local_is_cleaned_up(self):
        """The server id does not leak into the next send in the same worker."""
        server = self.server("acme")
        self.send(mail_server=server)
        self.assertFalse(hasattr(_thread_local, "from_mail_id"))


class ExecuteScheduledExportTests(ExportMailTestCase):
    """What a run records on the schedule."""

    def run_schedule(self, schedule, **patches):
        """Run the schedule with the export files and the email mocked."""
        send = patches.get("send", mock.Mock())
        with mock.patch(
            "horilla.contrib.mail.export_schedule_tasks.generate_export_files",
            return_value=[("a.csv", mock.Mock())],
        ), mock.patch(
            "horilla.contrib.mail.export_schedule_tasks.send_export_email", send
        ):
            execute_scheduled_export(schedule.pk)
        schedule.refresh_from_db()
        return send

    def test_success_is_recorded(self):
        """A sent export sets last_run, status and clears any old error."""
        schedule = self.schedule(
            mail_server=self.server("acme"), last_status="failed", last_error="old"
        )
        with mock.patch.object(User, "has_perm", return_value=True):
            send = self.run_schedule(schedule)
        self.assertEqual(schedule.last_status, "success")
        self.assertEqual(schedule.last_error, "")
        self.assertEqual(schedule.last_run, timezone.now().date())
        self.assertEqual(send.call_args.kwargs["mail_server"], schedule.mail_server)

    def test_failure_is_recorded_and_the_owner_is_told(self):
        """A failed send keeps last_run unset, stores the error and notifies the owner."""
        schedule = self.schedule(mail_server=self.server("acme"))
        failing = mock.Mock(side_effect=ExportMailError("boom"))
        with mock.patch.object(User, "has_perm", return_value=True):
            self.run_schedule(schedule, send=failing)
        self.assertEqual(schedule.last_status, "failed")
        self.assertEqual(schedule.last_error, "boom")
        self.assertEqual(schedule.last_attempt, timezone.now().date())
        self.assertIsNone(schedule.last_run)
        self.assertTrue(
            Notification.objects.filter(
                user=self.user, message__contains="boom"
            ).exists()
        )


class BackoffTests(ExportMailTestCase):
    """A schedule that failed today is not retried every ten seconds."""

    def queued(self, schedule):
        """Run the beat task and return the ids it queued."""
        with mock.patch(
            "horilla.contrib.mail.export_schedule_tasks.execute_scheduled_export.delay"
        ) as delay:
            process_scheduled_exports()
        return [call.args[0] for call in delay.call_args_list]

    def test_due_schedule_is_queued(self):
        """A due schedule that has not failed is queued."""
        schedule = self.schedule(mail_server=self.server("acme"))
        self.assertEqual(self.queued(schedule), [schedule.pk])

    def test_schedule_that_failed_today_is_not_queued(self):
        """Failed today: not queued again."""
        schedule = self.schedule(
            mail_server=self.server("acme"),
            last_status="failed",
            last_attempt=timezone.now().date(),
        )
        self.assertEqual(self.queued(schedule), [])

    def test_schedule_that_failed_yesterday_is_queued(self):
        """Failed yesterday: it is tried again."""
        schedule = self.schedule(
            mail_server=self.server("acme"),
            last_status="failed",
            last_attempt=timezone.now().date() - timedelta(days=1),
        )
        self.assertEqual(self.queued(schedule), [schedule.pk])


class ExportPageIntegrationTests(ExportMailTestCase):
    """Mail adds scheduling to Core's Export page through slots and an extension."""

    def setUp(self):
        super().setUp()
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.client.force_login(self.user)

    def page(self):
        """The rendered Export page."""
        return self.client.get(reverse("core:export_view"))

    def test_extension_adds_scheduled_exports_to_the_context(self):
        """The ExportView extension loads and exposes the user's schedules."""
        schedule = self.schedule(self.server("acme"))
        self.assertEqual(list(self.page().context["scheduled_exports"]), [schedule])

    def test_no_schedules_shows_all_four_tips_inside_the_wrapper(self):
        """With no schedules the wrapper, reload button and every tip render."""
        html = self.page().content.decode()
        self.assertEqual(html.count('id="schedule-export-wrapper"'), 1)
        self.assertEqual(html.count('id="reloadScheduleListButton"'), 1)
        self.assertIn('id="scheduleBtn"', html)
        self.assertIn("Quick Tips", html)
        self.assertIn("end date for scheduled exports", html)
        self.assertNotIn('id="mainSession"', html)

    def test_schedules_show_the_list_instead_of_the_tips(self):
        """With a schedule the list loads from Mail's URL and the tips go away."""
        self.schedule(self.server("acme"))
        html = self.page().content.decode()
        self.assertIn('id="mainSession"', html)
        self.assertIn(reverse("mail:schedule_export_list"), html)
        self.assertEqual(html.count('id="reloadScheduleListButton"'), 1)
        self.assertNotIn("Quick Tips", html)

    def test_page_renders_neutral_tips_when_nothing_is_registered(self):
        """Without Mail's slot fragments Core shows only its own tips."""
        with mock.patch(
            "horilla.contrib.generics.templatetags.horilla_tags.asset_tags."
            "get_registered_html",
            return_value=[],
        ):
            html = self.page().content.decode()
        self.assertNotIn('id="schedule-export-wrapper"', html)
        self.assertNotIn('id="reloadScheduleListButton"', html)
        self.assertNotIn('id="scheduleBtn"', html)
        self.assertIn("Quick Tips", html)
        self.assertNotIn("end date for scheduled exports", html)


class ModelMoveTests(ExportMailTestCase):
    """ExportSchedule lives in Mail now, with its table, permissions and task names."""

    def test_table_and_content_type_belong_to_mail(self):
        """The model uses mail_exportschedule and the mail content type."""
        self.assertEqual(ExportSchedule._meta.db_table, "mail_exportschedule")
        content_type = ContentType.objects.get_for_model(ExportSchedule)
        self.assertEqual(content_type.app_label, "mail")

    def test_permissions_are_under_mail(self):
        """The model permissions are mail.* and the core ones are gone."""
        codenames = set(
            Permission.objects.filter(
                content_type__app_label="mail", content_type__model="exportschedule"
            ).values_list("codename", flat=True)
        )
        self.assertTrue(
            {"add_exportschedule", "view_exportschedule"} <= codenames, codenames
        )
        self.assertFalse(
            Permission.objects.filter(
                content_type__app_label="core", codename__endswith="_exportschedule"
            ).exists()
        )
        self.assertTrue(self.user.has_perm("mail.view_exportschedule"))

    def test_celery_task_names_use_the_mail_prefix(self):
        """The tasks are registered under Mail and the beat entry matches."""
        for task in (process_scheduled_exports, execute_scheduled_export):
            self.assertTrue(task.name.startswith("horilla.contrib.mail.tasks."))
        schedules = import_module("horilla.contrib.mail.celery_schedules")
        self.assertEqual(
            schedules.HORILLA_BEAT_SCHEDULE["process-scheduled-exports"]["task"],
            process_scheduled_exports.name,
        )
