"""
Tests for the activity app
"""

# Standard library imports
from datetime import timedelta

# Third-party imports (Django)
from auditlog.models import LogEntry
from django.contrib.auth.signals import user_logged_in
from django.test import TestCase
from django.urls import reverse
from login_history.models import post_login

# First party imports (Horilla)
from horilla.contrib.activity.models import Activity
from horilla.contrib.core.models import Company
from horilla.contrib.generics.templatetags.horilla_tags.history_display import (
    create_status_display,
    create_type_display,
)
from horilla.utils import timezone
from horilla.utils.translation import override


class ActivityHistoryCreateRowTests(TestCase):
    """An activity's creation row on a related record's History tab shows the
    activity as it was created, not as it is now."""

    def test_creation_row_shows_status_and_type_at_creation(self):
        """A task created "In Progress" and completed since still reads
        "Status: In Progress" on its creation row."""
        company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        activity = Activity.objects.create(
            subject="Follow up",
            activity_type="task",
            status="in_progress",
            company=company,
        )
        activity.status = "completed"
        activity.activity_type = "meeting"
        activity.save()

        created = LogEntry.objects.get_for_object(activity).get(
            action=LogEntry.Action.CREATE
        )
        with override("en"):
            self.assertEqual(create_status_display(created, "company"), "In Progress")
            self.assertEqual(create_type_display(created), "New Task created")


class AllDayActivityDateTests(TestCase):
    """An all-day event keeps the day it was created for."""

    def test_all_day_shows_date_inputs_and_keeps_the_clicked_day(self):
        """Ticking All Day keeps the start/end fields, as dates without a time."""
        from horilla.contrib.activity.forms import EventForm

        form = EventForm(
            initial={
                "is_all_day": True,
                "start_datetime": "2099-11-11T09:00",
                "end_datetime": "2099-11-11T09:30",
            }
        )
        start, end = str(form["start_datetime"]), str(form["end_datetime"])
        self.assertIn('type="date"', start)
        self.assertIn('value="2099-11-11"', start)
        self.assertIn('type="date"', end)
        self.assertIn('value="2099-11-11"', end)

    def test_all_day_times_are_midnight_to_one_minute_before(self):
        """Saved all-day activities start at 00:00 and end at 23:59 of the end date."""
        from horilla.contrib.activity.forms import EventForm

        form = EventForm(
            data={
                "activity_type": "event",
                "subject": "Offsite",
                "status": "not_started",
                "is_all_day": "on",
                "start_datetime": "2099-11-19",
                "end_datetime": "2099-11-21",
            }
        )
        form.is_valid()
        start = form.cleaned_data["start_datetime"]
        end = form.cleaned_data["end_datetime"]
        self.assertEqual((start.day, start.hour, start.minute), (19, 0, 0))
        self.assertEqual((end.day, end.hour, end.minute), (21, 23, 59))

    def test_all_day_end_before_start_is_rejected(self):
        """The end date cannot come before the start date."""
        from horilla.contrib.activity.forms import EventForm

        form = EventForm(
            data={
                "activity_type": "event",
                "subject": "Offsite",
                "status": "not_started",
                "is_all_day": "on",
                "start_datetime": "2099-11-21",
                "end_datetime": "2099-11-19",
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("end_datetime", form.errors)

    def test_back_from_all_day_the_date_inputs_get_times(self):
        """Unticking All Day turns the dates back into date-times."""
        from horilla.contrib.activity.forms import EventForm

        form = EventForm(
            initial={"start_datetime": "2099-11-11", "end_datetime": "2099-11-12"}
        )
        self.assertIn('value="2099-11-11T09:00"', str(form["start_datetime"]))
        self.assertIn('value="2099-11-12T09:30"', str(form["end_datetime"]))

    def test_all_day_today_is_not_rejected_once_the_time_has_passed(self):
        """Only the day is checked for an all-day event, so today is allowed."""
        from datetime import timedelta

        from horilla.utils import timezone

        earlier_today = timezone.localtime().replace(hour=0, minute=1)
        today = Activity(
            activity_type="event", is_all_day=True, start_datetime=earlier_today
        )
        self.assertNotIn("start_datetime", today._date_errors())
        yesterday = Activity(
            activity_type="event",
            is_all_day=True,
            start_datetime=earlier_today - timedelta(days=1),
        )
        self.assertIn("start_datetime", yesterday._date_errors())

    def test_the_forms_report_a_date_error_once(self):
        """A past start and an end before the start each give one error on the field."""
        from datetime import timedelta

        from horilla.contrib.activity.forms import EventForm
        from horilla.utils import timezone

        now = timezone.localtime()
        form = EventForm(
            {
                "subject": "Demo",
                "start_datetime": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
                "end_datetime": (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"),
            }
        )
        form.is_valid()
        self.assertEqual(len(form.errors["start_datetime"]), 1)
        self.assertEqual(len(form.errors["end_datetime"]), 1)


class ActivityEditDetailsDateTests(TestCase):
    """Edit Details on an activity checks its dates like the activity forms do."""

    def setUp(self):
        from horilla.auth.models import User

        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        # django-login-history reads request.META['HTTP_USER_AGENT'] on login,
        # which the test client's bare request doesn't set.
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.client.force_login(self.user)
        self.start = timezone.now() + timedelta(days=3)
        self.activity = Activity.objects.create(
            subject="Demo",
            activity_type="meeting",
            status="scheduled",
            company=self.company,
            owner=self.user,
            start_datetime=self.start,
            end_datetime=self.start + timedelta(hours=1),
        )

    def _edit(self, **values):
        url = reverse(
            "generics:update_all_fields",
            kwargs={
                "pk": self.activity.pk,
                "app_label": "activity",
                "model_name": "Activity",
            },
        )
        return self.client.post(url, values, HTTP_HX_REQUEST="true")

    @staticmethod
    def _local(value):
        return timezone.localtime(value).strftime("%Y-%m-%dT%H:%M")

    def test_end_before_start_is_rejected(self):
        """An end earlier than the start shows an error and saves nothing."""
        response = self._edit(
            end_datetime=self._local(self.start - timedelta(hours=2)),
        )
        self.assertContains(response, "must be later than start")
        self.activity.refresh_from_db()
        self.assertEqual(self.activity.end_datetime, self.start + timedelta(hours=1))

    def test_a_past_date_is_rejected(self):
        """A start moved into the past shows an error and saves nothing."""
        response = self._edit(
            start_datetime=self._local(timezone.now() - timedelta(days=2)),
        )
        self.assertContains(response, "cannot be in the past")
        self.activity.refresh_from_db()
        self.assertEqual(self.activity.start_datetime, self.start)

    def test_a_valid_change_is_saved(self):
        """A later end on the same activity is still accepted."""
        new_end = self.start + timedelta(hours=3)
        self._edit(end_datetime=self._local(new_end))
        self.activity.refresh_from_db()
        self.assertEqual(self._local(self.activity.end_datetime), self._local(new_end))
