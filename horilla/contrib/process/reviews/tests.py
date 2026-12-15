"""
Tests for the reviews app
"""

# Third-party imports (Django)
from types import SimpleNamespace

from django.conf import settings
from django.db import connection
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

# First party imports (Horilla)
from horilla.apps import apps
from horilla.auth.models import User
from horilla.contrib.core.models import Company, HorillaContentType
from horilla.contrib.utils.middlewares import _thread_local
from horilla.core.exceptions import ValidationError

# Local imports
from . import ledger
from .models import (
    ReviewCondition,
    ReviewDecision,
    ReviewJob,
    ReviewProcess,
    ReviewRule,
)
from .utils import was_moved_to_pending_review


class ReviewTriggerTests(TestCase):
    """Review jobs follow the Create / Edit trigger settings."""

    def setUp(self):
        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.approver = User.objects.create_user(
            username="approver",
            email="approver@example.com",
            password="x",
            company=self.company,
        )
        self.lead_model = apps.get_model("leads", "Lead")
        self.status_model = apps.get_model("leads", "LeadStatus")
        self.status = self.status_model.objects.create(
            name="New", probability=10, company=self.company
        )
        self.content_type = HorillaContentType.objects.get_for_model(self.lead_model)

    def _process(self, **kwargs):
        defaults = {
            "title": "Lead review",
            "model": self.content_type,
            "review_fields": ["lead_company"],
            "company": self.company,
            "trigger_on_create": True,
            "trigger_on_edit": True,
            "created_by": self.approver,
            "updated_by": self.approver,
        }
        defaults.update(kwargs)
        process = ReviewProcess.objects.create(**defaults)
        rule = ReviewRule.objects.create(
            reviews=process,
            approver_type="user",
            company=self.company,
            created_by=self.approver,
            updated_by=self.approver,
        )
        rule.approver_users.add(self.approver)
        return process

    def _lead(self, **kwargs):
        defaults = {
            "first_name": "Ada",
            "last_name": "Lovelace",
            "email": "ada@example.com",
            "lead_company": "Prospect",
            "lead_source": "website",
            "industry": "technology",
            "lead_status": self.status,
            "lead_owner": self.approver,
            "company": self.company,
        }
        defaults.update(kwargs)
        return self.lead_model.objects.create(**defaults)

    def _jobs(self, lead):
        return ReviewJob.all_objects.filter(
            content_type=self.content_type, object_id=lead.pk
        )

    def _approve(self, lead):
        job = self._jobs(lead).get()
        job.status = ReviewJob.STATUS_APPROVED
        job.save()
        ledger.record_decision(
            job, "lead_company", ReviewDecision.KIND_APPROVED, "", self.approver
        )
        return job

    def _rows(self, job, **filters):
        return ReviewDecision.all_objects.filter(job=job, **filters).order_by("id")

    def test_new_process_defaults_to_create_only(self):
        process = self._process(trigger_on_edit=ReviewProcess().trigger_on_edit)
        self.assertTrue(process.trigger_on_create)
        self.assertFalse(process.trigger_on_edit)

    def test_create_starts_review(self):
        self._process()
        lead = self._lead()
        self.assertEqual(self._jobs(lead).count(), 1)

    def test_create_ignored_when_create_trigger_off(self):
        self._process(trigger_on_create=False)
        lead = self._lead()
        self.assertEqual(self._jobs(lead).count(), 0)

    def test_edit_of_other_field_does_not_touch_review(self):
        self._process()
        lead = self._lead()
        job = self._approve(lead)

        lead.email = "other@example.com"
        lead.save()

        job.refresh_from_db()
        self.assertEqual(job.status, ReviewJob.STATUS_APPROVED)
        self.assertEqual(self._jobs(lead).count(), 1)

    def test_edit_of_reviewed_field_reopens_review(self):
        self._process()
        lead = self._lead()
        job = self._approve(lead)

        lead.lead_company = "Changed Co"
        lead.save()

        job.refresh_from_db()
        self.assertEqual(job.status, ReviewJob.STATUS_PENDING)
        self.assertEqual(job.review_fields_snapshot["lead_company"], "Changed Co")
        # The approval no longer stands; it stays in the ledger as history.
        self.assertFalse(self._rows(job, is_current=True, kind="approved").exists())
        self.assertEqual(self._rows(job, is_current=False, kind="approved").count(), 1)
        edited = self._rows(job, is_current=True, kind="edited").get()
        self.assertEqual(edited.value, "Prospect")
        self.assertEqual(edited.field_name, "lead_company")

    def test_saving_without_changes_does_nothing(self):
        self._process()
        lead = self._lead()
        job = self._approve(lead)

        lead.save()

        job.refresh_from_db()
        self.assertEqual(job.status, ReviewJob.STATUS_APPROVED)

    def test_edit_ignored_when_edit_trigger_off(self):
        self._process(trigger_on_edit=False)
        lead = self._lead()
        job = self._approve(lead)

        lead.lead_company = "Changed Co"
        lead.save()

        job.refresh_from_db()
        self.assertEqual(job.status, ReviewJob.STATUS_APPROVED)

    def test_edit_only_process_skips_create_and_starts_on_edit(self):
        self._process(trigger_on_create=False)
        lead = self._lead()
        self.assertEqual(self._jobs(lead).count(), 0)

        lead.email = "other@example.com"
        lead.save()
        self.assertEqual(self._jobs(lead).count(), 0)

        lead.lead_company = "Changed Co"
        lead.save()
        self.assertEqual(self._jobs(lead).count(), 1)

    def test_update_fields_save_ignores_unsaved_reviewed_field(self):
        self._process()
        lead = self._lead()
        job = self._approve(lead)

        lead.lead_company = "Changed Co"
        lead.email = "other@example.com"
        lead.save(update_fields=["email"])

        job.refresh_from_db()
        self.assertEqual(job.status, ReviewJob.STATUS_APPROVED)

    def _criteria(self, process, status):
        return ReviewCondition.objects.create(
            reviews=process,
            field="lead_status",
            operator="exact",
            value=str(status.pk),
            company=self.company,
            created_by=self.approver,
            updated_by=self.approver,
        )

    def test_edit_of_criteria_field_starts_review(self):
        qualified = self.status_model.objects.create(
            name="Qualified", probability=50, company=self.company
        )
        self._criteria(self._process(), qualified)
        lead = self._lead()
        self.assertEqual(self._jobs(lead).count(), 0)

        lead.lead_status = qualified
        lead.save()

        self.assertEqual(self._jobs(lead).count(), 1)

    def test_edit_of_criteria_field_does_not_apply_when_edit_trigger_off(self):
        qualified = self.status_model.objects.create(
            name="Qualified", probability=50, company=self.company
        )
        self._criteria(self._process(trigger_on_edit=False), qualified)
        lead = self._lead()

        lead.lead_status = qualified
        lead.save()

        self.assertEqual(self._jobs(lead).count(), 0)

    def _moved(self, lead):
        return was_moved_to_pending_review(
            _thread_local.request, "leads", "lead", lead.pk
        )

    def test_edit_that_starts_review_is_flagged_for_the_detail_view(self):
        qualified = self.status_model.objects.create(
            name="Qualified", probability=50, company=self.company
        )
        self._criteria(self._process(), qualified)
        lead = self._lead()
        _thread_local.request = SimpleNamespace(session={})
        self.addCleanup(lambda: delattr(_thread_local, "request"))

        lead.email = "other@example.com"
        lead.save()
        self.assertFalse(self._moved(lead))

        lead.lead_status = qualified
        lead.save()
        self.assertTrue(self._moved(lead))

    def test_edit_that_reopens_approved_review_is_flagged(self):
        self._process()
        lead = self._lead()
        self._approve(lead)
        _thread_local.request = SimpleNamespace(session={})
        self.addCleanup(lambda: delattr(_thread_local, "request"))

        lead.email = "other@example.com"
        lead.save()
        self.assertFalse(self._moved(lead))

        lead.lead_company = "Changed Co"
        lead.save()
        self.assertTrue(self._moved(lead))

    def test_at_least_one_trigger_required(self):
        process = ReviewProcess(
            title="No trigger",
            model=self.content_type,
            review_fields=["lead_company"],
            company=self.company,
            trigger_on_create=False,
            trigger_on_edit=False,
        )
        with self.assertRaises(ValidationError):
            process.clean()

    def test_execute_display(self):
        process = ReviewProcess(trigger_on_create=True, trigger_on_edit=True)
        self.assertEqual(process.get_execute_display(), "Create and Edit")
        process.trigger_on_edit = False
        self.assertEqual(process.get_execute_display(), "Create only")
        process.trigger_on_create, process.trigger_on_edit = False, True
        self.assertEqual(process.get_execute_display(), "Edit only")


class ReviewJobPageTests(TestCase):
    """Full-page review job detail view, history list and field decisions."""

    def setUp(self):
        ReviewTriggerTests.setUp(self)

    def _login(self, user):
        """Log in through the session (the login-history receiver needs a user agent)."""
        session = self.client.session
        session["_auth_user_id"] = str(user.pk)
        session["_auth_user_backend"] = settings.AUTHENTICATION_BACKENDS[0]
        session["_auth_user_hash"] = user.get_session_auth_hash()
        session.save()

    _process = ReviewTriggerTests._process
    _lead = ReviewTriggerTests._lead
    _jobs = ReviewTriggerTests._jobs

    HX = {"HTTP_HX_REQUEST": "true"}

    _rows = ReviewTriggerTests._rows

    def _job(self):
        self._process()
        lead = self._lead()
        self._login(self.approver)
        return lead, self._jobs(lead).get()

    def _decide(self, job, decision, comment="", source="page"):
        return self.client.post(
            reverse("reviews:review_job_field_review_view", args=[job.pk]),
            {
                "field_key": "lead_company",
                "field_decision": decision,
                "field_comment": comment,
                "source": source,
            },
            **self.HX,
        )

    def test_job_page_shell_and_fragment(self):
        _, job = self._job()
        url = reverse("reviews:review_job_page_view", args=[job.pk])
        # Direct load returns the shell that fetches the fragment.
        self.assertContains(
            self.client.get(url, {"section": "my_jobs"}), "review-detail-loader"
        )
        response = self.client.get(url, **self.HX)
        self.assertContains(response, "review-job-tab-host")
        self.assertContains(response, "Lead review")

    def test_partial_approval_is_visible_in_details_and_summary(self):
        """With two approvers, one approval shows for that approver right away."""
        second = User.objects.create_user(
            username="second",
            email="second@example.com",
            password="x",
            company=self.company,
        )
        process = self._process()
        process.rules.first().approver_users.add(second)
        lead = self._lead()
        self._login(self.approver)
        job = self._jobs(lead).get(assigned_to=self.approver)
        self._decide(job, "approved", "ok")

        job.refresh_from_db()
        self.assertEqual(job.status, ReviewJob.STATUS_PENDING)
        tab = reverse("reviews:review_job_detail_details_tab_view")
        response = self.client.get(tab, {"pk": job.pk}, **self.HX)
        self.assertContains(response, "Approved")
        # The "n / m approved" count lives in the page header, not under each field.
        self.assertNotContains(response, "1 of 2 approved")
        page = reverse("reviews:review_job_detail_view", args=[job.pk])
        body = self.client.get(
            reverse("reviews:review_job_page_view", args=[job.pk]), **self.HX
        )
        self.assertContains(body, "1 / 2 approved")
        self.assertContains(body, "50%")

    def test_stored_ids_and_choice_keys_show_as_names(self):
        from .views.helper import display_snapshot_value

        lead = self._lead()
        self.assertEqual(
            display_snapshot_value(lead, "lead_status", str(self.status.pk)), "New"
        )
        self.assertEqual(
            display_snapshot_value(lead, "lead_source", "website"), "Website"
        )
        # Plain values, unknown ids and empty values stay as they are.
        self.assertEqual(display_snapshot_value(lead, "city", "Pune"), "Pune")
        self.assertEqual(display_snapshot_value(lead, "lead_status", "9999"), "9999")
        self.assertIsNone(display_snapshot_value(lead, "lead_status", None))

    def test_details_tab_shows_review_icon_only_while_pending(self):
        _, job = self._job()
        tab = reverse("reviews:review_job_detail_details_tab_view")
        field_url = reverse("reviews:review_job_field_review_view", args=[job.pk])
        response = self.client.get(tab, {"pk": job.pk}, **self.HX)
        self.assertContains(response, field_url)
        self.assertContains(response, "source=page")

        self._decide(job, "approved")
        job.refresh_from_db()
        self.assertEqual(job.status, ReviewJob.STATUS_APPROVED)
        response = self.client.get(tab, {"pk": job.pk}, **self.HX)
        self.assertNotContains(response, field_url)

    def test_field_decision_from_page_reloads_the_page(self):
        _, job = self._job()
        response = self._decide(job, "rejected", "Not ok")
        self.assertContains(
            response, reverse("reviews:review_job_page_view", args=[job.pk])
        )
        decision = self._rows(job, is_current=True).get()
        self.assertEqual(decision.kind, ReviewDecision.KIND_REJECTED)
        self.assertEqual(decision.comment, "Not ok")
        self.assertEqual(decision.decided_by, self.approver)
        self.assertEqual(decision.value, "Prospect")

    def test_field_decision_from_modal_still_reopens_the_modal(self):
        _, job = self._job()
        response = self._decide(job, "rejected", "Not ok", source="")
        self.assertContains(
            response, reverse("reviews:review_job_detail_view", args=[job.pk])
        )

    def test_history_lists_only_approved_jobs(self):
        lead, job = self._job()
        url = reverse("reviews:review_history_list_view")
        self.assertNotContains(self.client.get(url, **self.HX), "Lead review")
        self._decide(job, "approved")
        response = self.client.get(url, **self.HX)
        self.assertContains(response, "Lead review")
        self.assertContains(response, job.get_page_url())
        pending = reverse("reviews:review_job_list_view")
        self.assertNotContains(self.client.get(pending, **self.HX), "Lead review")

    def test_history_rows_can_be_deleted_for_every_approver(self):
        second = User.objects.create_user(
            username="second",
            email="second@example.com",
            password="x",
            company=self.company,
        )
        process = self._process()
        process.rules.first().approver_users.add(second)
        lead = self._lead()
        jobs = self._jobs(lead)
        self.assertEqual(jobs.count(), 2)
        jobs.update(status=ReviewJob.STATUS_APPROVED)

        # An administrator sees the Delete action and the bulk select boxes.
        self.approver.is_superuser = True
        self.approver.save()
        self._login(self.approver)
        first = jobs.order_by("pk").first()
        response = self.client.get(
            reverse("reviews:review_history_list_view"), **self.HX
        )
        self.assertContains(response, first.get_delete_url())

        # Deleting the one history row removes it for both approvers.
        first.delete()
        self.assertFalse(ReviewJob.all_objects.filter(object_id=lead.pk).exists())

    def test_deleting_a_pending_job_leaves_the_others(self):
        second = User.objects.create_user(
            username="second",
            email="second@example.com",
            password="x",
            company=self.company,
        )
        process = self._process()
        process.rules.first().approver_users.add(second)
        lead = self._lead()
        jobs = self._jobs(lead)
        jobs.order_by("pk").first().delete()
        self.assertEqual(ReviewJob.all_objects.filter(object_id=lead.pk).count(), 1)

    def test_pending_list_rows_open_the_page(self):
        _, job = self._job()
        response = self.client.get(reverse("reviews:review_job_list_view"), **self.HX)
        self.assertContains(response, job.get_page_url())
        # The existing Review action (modal) is unchanged.
        self.assertContains(response, job.get_review_url())

    def test_rejected_field_is_resubmitted_and_previous_value_is_kept(self):
        lead, job = self._job()
        self._decide(job, "rejected", "Wrong name")
        edit = reverse("reviews:review_job_edit_field_view", args=[job.pk])
        self.assertContains(
            self.client.get(edit, {"field": "lead_company"}, **self.HX), "Wrong name"
        )
        response = self.client.post(
            edit,
            {"field_key": "lead_company", "field_value": "Fixed Co"},
            **self.HX,
        )
        self.assertContains(
            response, reverse("reviews:review_job_page_view", args=[job.pk])
        )
        lead.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(lead.lead_company, "Fixed Co")
        self.assertEqual(job.review_fields_snapshot["lead_company"], "Fixed Co")
        self.assertEqual(self._rows(job, is_current=False).get().kind, "rejected")
        marker = self._rows(job, is_current=True).get()
        self.assertEqual(marker.kind, ReviewDecision.KIND_RESUBMITTED)
        self.assertEqual(marker.value, "Prospect")

        tab = reverse("reviews:review_job_detail_details_tab_view")
        response = self.client.get(tab, {"pk": job.pk}, **self.HX)
        self.assertContains(response, "Previous value")
        timeline = reverse("reviews:review_job_detail_timeline_tab_view")
        response = self.client.get(timeline, {"pk": job.pk}, **self.HX)
        # The rejection stays visible (as a decision on the old value).
        self.assertContains(response, "Wrong name")
        self.assertContains(response, "Rejected")
        self.assertContains(response, "Resubmitted")

    def test_edit_of_reviewed_field_remembers_the_previous_value(self):
        lead, job = self._job()
        ledger.record_decision(job, "lead_company", "approved", "", self.approver)

        lead.lead_company = "Changed Co"
        lead.save()

        job.refresh_from_db()
        self.assertEqual(
            self._rows(job, is_current=True, kind="edited").get().value, "Prospect"
        )
        self.assertEqual(
            self._rows(job, is_current=False, kind="approved").get().value, "Prospect"
        )
        timeline = reverse("reviews:review_job_detail_timeline_tab_view")
        response = self.client.get(timeline, {"pk": job.pk}, **self.HX)
        self.assertContains(response, "Value Edited")
        self.assertContains(response, "Approved")

    def test_user_without_access_cannot_open_the_page(self):
        _, job = self._job()
        stranger = User.objects.create_user(
            username="stranger",
            email="stranger@example.com",
            password="x",
            company=self.company,
        )
        self._login(stranger)
        response = self.client.get(
            reverse("reviews:review_job_page_view", args=[job.pk]), **self.HX
        )
        self.assertEqual(response.status_code, 404)


class ReviewJobOwnerScopeTests(TestCase):
    """ "View own" lets a record owner list the review jobs of their records."""

    _process = ReviewTriggerTests._process
    _lead = ReviewTriggerTests._lead
    _jobs = ReviewTriggerTests._jobs

    def setUp(self):
        ReviewTriggerTests.setUp(self)
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            password="x",
            company=self.company,
        )
        self.second_approver = User.objects.create_user(
            username="approver2",
            email="approver2@example.com",
            password="x",
            company=self.company,
        )
        process = self._process()
        process.rules.first().approver_users.add(self.second_approver)
        self.lead = self._lead(lead_owner=self.owner)
        self.jobs = ReviewJob.all_objects.filter(
            content_type=self.content_type, object_id=self.lead.pk
        )

    def _scoped(self, user):
        from .views.review_job import scope_to_assigned_or_owned

        return list(
            scope_to_assigned_or_owned(
                ReviewJob.all_objects.filter(status=ReviewJob.STATUS_PENDING), user
            )
        )

    def _grant_view_own(self, user):
        from django.contrib.auth.models import Permission

        user.user_permissions.add(Permission.objects.get(codename="view_own_reviewjob"))
        return User.objects.get(pk=user.pk)

    def test_two_approvers_each_have_a_job(self):
        self.assertEqual(self.jobs.count(), 2)

    def test_owner_without_view_own_sees_nothing(self):
        self.assertEqual(self._scoped(self.owner), [])

    def test_owner_with_view_own_sees_each_review_once(self):
        owner = self._grant_view_own(self.owner)
        self.assertEqual(len(self._scoped(owner)), 1)

    def test_view_own_does_not_show_other_peoples_records(self):
        other = self._grant_view_own(
            self.second_approver.__class__.objects.create_user(
                username="other",
                email="other@example.com",
                password="x",
                company=self.company,
            )
        )
        self.assertEqual(self._scoped(other), [])

    def test_approver_keeps_only_their_own_row(self):
        approver = self._grant_view_own(self.approver)
        scoped = self._scoped(approver)
        self.assertEqual([job.assigned_to_id for job in scoped], [approver.pk])

    def test_is_owned_by_follows_the_record_owner(self):
        job = self.jobs.first()
        self.assertTrue(job.is_owned_by(self.owner))
        self.assertFalse(job.is_owned_by(self.second_approver))


class ReviewLedgerTests(TestCase):
    """The ReviewDecision ledger is the single source of truth."""

    def setUp(self):
        ReviewJobPageTests.setUp(self)

    _login = ReviewJobPageTests._login
    _process = ReviewTriggerTests._process
    _lead = ReviewTriggerTests._lead
    _jobs = ReviewTriggerTests._jobs
    _job = ReviewJobPageTests._job
    _decide = ReviewJobPageTests._decide
    HX = ReviewJobPageTests.HX

    def _rows(self, job, **filters):
        return ReviewDecision.all_objects.filter(job=job, **filters).order_by("id")

    def test_new_decision_supersedes_the_previous_one(self):
        _, job = self._job()
        self._decide(job, "rejected", "No")
        self._decide(job, "approved", "Fine now")
        current = self._rows(job, is_current=True).get()
        self.assertEqual(current.kind, "approved")
        self.assertEqual(current.comment, "Fine now")
        old = self._rows(job, is_current=False).get()
        self.assertEqual((old.kind, old.comment), ("rejected", "No"))

    def test_two_approvers_keep_their_own_decisions(self):
        second = User.objects.create_user(
            username="second",
            email="second@example.com",
            password="x",
            company=self.company,
        )
        process = self._process()
        process.rules.first().approver_users.add(second)
        lead = self._lead()
        first_job = self._jobs(lead).get(assigned_to=self.approver)
        second_job = self._jobs(lead).get(assigned_to=second)
        ledger.record_decision(
            first_job, "lead_company", "approved", "a", self.approver
        )
        ledger.record_decision(second_job, "lead_company", "rejected", "b", second)
        self.assertEqual(self._rows(first_job, is_current=True).get().kind, "approved")
        self.assertEqual(self._rows(second_job, is_current=True).get().kind, "rejected")

    def test_edit_resets_the_decision_and_clears_the_current_state(self):
        self._process()
        lead = self._lead()
        job = self._jobs(lead).get()
        ledger.record_decision(job, "lead_company", "rejected", "No", self.approver)
        lead.lead_company = "Changed Co"
        lead.save()
        job = ReviewJob.all_objects.get(pk=job.pk)
        self.assertIsNone(ledger.current_decision(job, "lead_company"))
        has_previous, previous = __import__(
            "horilla.contrib.process.reviews.views.helper", fromlist=["x"]
        ).get_field_previous_value("lead_company", [job])
        self.assertEqual((has_previous, previous), (True, "Prospect"))

    def test_timeline_tab_does_not_write(self):
        lead, job = self._job()
        self._decide(job, "rejected", "Nope")
        lead.lead_company = "Changed Co"
        lead.save()
        before = list(ReviewDecision.all_objects.values_list("pk", "is_current"))
        url = reverse("reviews:review_job_detail_timeline_tab_view")
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(url, {"pk": job.pk}, **self.HX)
        self.assertContains(response, "Nope")
        self.assertContains(response, "Value Edited")
        writes = [
            q["sql"]
            for q in ctx.captured_queries
            if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        ]
        # Only the visit bookkeeping of the list view may write, never the ledger.
        self.assertFalse([w for w in writes if "reviewdecision" in w.lower()])
        self.assertEqual(
            before, list(ReviewDecision.all_objects.values_list("pk", "is_current"))
        )

    def test_one_edit_is_one_timeline_event_for_every_approver(self):
        second = User.objects.create_user(
            username="second",
            email="second@example.com",
            password="x",
            company=self.company,
        )
        process = self._process()
        process.rules.first().approver_users.add(second)
        lead = self._lead()
        self._login(self.approver)
        for job in self._jobs(lead):
            ledger.record_decision(job, "lead_company", "approved", "", self.approver)
        lead.lead_company = "Changed Co"
        lead.save()
        self.assertEqual(ReviewDecision.all_objects.filter(kind="edited").count(), 2)
        job = self._jobs(lead).first()
        kinds = [
            e["kind"]
            for e in __import__(
                "horilla.contrib.process.reviews.views.helper", fromlist=["x"]
            ).build_review_timeline(job, lead)
        ]
        self.assertEqual(sorted(kinds), ["approved", "approved", "edited"])


@skipUnlessDBFeature("has_select_for_update")
class ReviewLedgerConcurrencyTests(TransactionTestCase):
    """Two approvers saving at the same moment lose nothing."""

    def test_parallel_decisions_are_all_kept(self):
        import threading

        ReviewTriggerTests.setUp(self)
        second = User.objects.create_user(
            username="second",
            email="second@example.com",
            password="x",
            company=self.company,
        )
        process = ReviewTriggerTests._process(self)
        process.rules.first().approver_users.add(second)
        lead = ReviewTriggerTests._lead(self)
        jobs = list(ReviewJob.all_objects.filter(object_id=lead.pk))
        errors = []

        def decide(job):
            try:
                ledger.record_decision(
                    job, "lead_company", "approved", "", self.approver
                )
            except Exception as exc:  # pragma: no cover
                errors.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=decide, args=(j,)) for j in jobs]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        for job in jobs:
            self.assertEqual(
                ReviewDecision.all_objects.filter(job=job, is_current=True).count(), 1
            )


class ReviewLedgerMigrationTests(TestCase):
    """Backfill, verify and cleanup (migration 0007) of the old JSON decisions."""

    JSON = {
        "unrelated": {"keep": True},
        "field_reviews": {
            "lead_company": {
                "status": "approved",
                "comment": "ok",
                "reviewed_by_id": None,
                "reviewed_at": "2026-01-03T10:00:00+00:00",
            }
        },
        "review_history": [
            {
                "field": "lead_company",
                "status": "rejected",
                "comment": "bad",
                "reviewed_at": "2026-01-01T10:00:00+00:00",
                "reset_at": "2026-01-02T10:00:00+00:00",
                "value": "Old Co",
            }
        ],
    }

    @staticmethod
    def _migration(name):
        import importlib

        return importlib.import_module(
            f"horilla.contrib.process.reviews.migrations.{name}"
        )

    def setUp(self):
        ReviewJobPageTests.setUp(self)
        self.migration = self._migration("0007_review_decisions_ledger")
        ReviewTriggerTests._process(self)
        self.lead = ReviewTriggerTests._lead(self)
        self.job = ReviewJob.all_objects.get(object_id=self.lead.pk)
        ReviewJob.all_objects.filter(pk=self.job.pk).update(additional_info=self.JSON)

    def _rows(self):
        return ReviewDecision.all_objects.filter(job=self.job).order_by("decided_at")

    def test_backfill_builds_the_ledger_from_the_json(self):
        self.migration.backfill(apps)
        rows = list(self._rows())
        self.assertEqual([r.kind for r in rows], ["rejected", "edited", "approved"])
        self.assertEqual([r.is_current for r in rows], [False, False, True])
        self.assertEqual(rows[0].value, "Old Co")
        self.assertEqual(rows[2].comment, "ok")
        self.assertEqual(rows[2].decided_by, self.approver)

    def test_backfill_is_idempotent(self):
        self.migration.backfill(apps)
        first = list(self._rows().values_list("pk", flat=True))
        self.migration.backfill(apps)
        self.assertEqual(first, list(self._rows().values_list("pk", flat=True)))
        self.assertEqual(len(first), 3)

    def test_migration_moves_decisions_and_keeps_the_other_keys(self):
        self.migration.move_decisions_to_ledger(apps, None)
        self.job.refresh_from_db()
        self.assertEqual(self.job.additional_info, {"unrelated": {"keep": True}})
        self.assertEqual(self._rows().count(), 3)

    def test_guard_fails_on_mismatch_and_keeps_the_json(self):
        self.migration.backfill(apps)
        self._rows().first().delete()
        with self.assertRaises(RuntimeError) as ctx:
            self.migration.verify(apps)
        self.assertIn(str(self.job.pk), str(ctx.exception))
        self.job.refresh_from_db()
        self.assertIn("field_reviews", self.job.additional_info)
        self.assertIn("review_history", self.job.additional_info)
