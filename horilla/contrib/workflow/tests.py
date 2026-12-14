"""
Tests for the workflow app: actions sent through delivery channels.

``action_type`` is one key: a built-in (update_field, assign_task, email,
notification) or the key of a channel registered in
``horilla.registry.delivery``. A fake phone channel stands in for one another
app would add (an SMS gateway). Channels other apps register are hidden, so
the tests see mail, notification and their own fakes only.
"""

import re
from datetime import timedelta
from unittest import mock

from django.contrib.auth.signals import user_logged_in
from django.test import SimpleTestCase, TestCase, override_settings
from login_history.models import post_login

import horilla.registry.delivery as delivery_registry
from horilla.auth.models import User
from horilla.contrib.activity.models import Activity
from horilla.contrib.core.models import Company, Department, HorillaContentType
from horilla.contrib.mail.delivery import MailChannel
from horilla.contrib.mail.models import (
    HorillaMail,
    HorillaMailConfiguration,
    HorillaMailTemplate,
)
from horilla.contrib.notifications.delivery import NotificationChannel
from horilla.contrib.notifications.models import Notification, NotificationTemplate
from horilla.contrib.utils.middlewares import _thread_local
from horilla.registry.delivery import (
    ADDRESS_PHONE,
    DeliveryChannel,
    register_delivery_channel,
    unregister_delivery_channel,
)
from horilla.registry.feature import FEATURE_REGISTRY
from horilla.urls import reverse
from horilla.utils import timezone

from . import methods, signals
from .action_types import (
    BUILTIN_ACTION_TYPES,
    get_action_channel,
    get_action_type_choices,
    get_action_type_label,
    get_channel_template_kind,
)
from .forms import WorkflowActionForm, WorkflowTimeTriggerActionForm
from .methods import (
    ChannelActionMessage,
    _schedule_time_triggers,
    criteria_met_before_save,
    execute_action,
    execute_workflow_rule,
    schedule_next_repeat,
)
from .models import (
    ScheduledWorkflowExecution,
    WorkflowAction,
    WorkflowCondition,
    WorkflowRule,
    WorkflowTimeTriggerAction,
)
from .tasks import execute_workflow_time_trigger, process_scheduled_workflow_executions

BUILTIN_KEYS = ["update_field", "assign_task", "email", "notification"]


def only_builtin_channels(test):
    """
    Hide the channels other installed apps register, for one test: only
    mail and notification stay, as on a Horilla without them.
    """
    builtin = {
        key: channel
        for key, channel in delivery_registry._channels.items()
        if key in ("mail", "notification")
    }
    patcher = mock.patch.dict(delivery_registry._channels, builtin, clear=True)
    patcher.start()
    test.addCleanup(patcher.stop)


class FakeSmsChannel(DeliveryChannel):
    """A phone channel, like an SMS app would register; records what it sends."""

    key = "fake_sms"
    label = "Send as Fake SMS"
    address_kind = ADDRESS_PHONE

    def __init__(self, available=True):
        self.available = available
        self.sent = []

    def is_available(self, company=None):
        return self.available

    def shows_notification_fields(self):
        return True

    def send(self, automation, instance, recipients, context, user):
        self.sent.append((automation, instance, list(recipients), context, user))


class FakeMailerChannel(FakeSmsChannel):
    """An email channel that sends the mail template (a second mail provider)."""

    key = "fake_mailer"
    label = "Send as Fake Mailer"
    address_kind = "email"
    order = 110

    def shows_notification_fields(self):
        return False

    def shows_mail_fields(self):
        return True


class NotificationAgainChannel(NotificationChannel):
    """The real notification send() under another key."""

    key = "notification_again"
    label = "Send as Notification Again"


class MailAgainChannel(MailChannel):
    """The real mail send() under another key."""

    key = "mail_again"
    label = "Send as Mail Again"


def register(test, channel):
    """Register ``channel`` for one test."""
    register_delivery_channel(channel)
    test.addCleanup(unregister_delivery_channel, channel.key)
    return channel


class ActionTypeTests(SimpleTestCase):
    """action_types.py: the built-ins plus the registered channels."""

    def setUp(self):
        super().setUp()
        only_builtin_channels(self)

    def keys(self, company=None):
        """The action type keys offered for ``company``."""
        return [key for key, _label in get_action_type_choices(company)]

    def test_without_other_channels_the_list_is_the_builtins(self):
        """mail and notification are the email and notification built-ins."""
        self.assertEqual(self.keys(), BUILTIN_KEYS)

    def test_registered_channels_follow_the_builtins_in_registry_order(self):
        """One entry per channel key, after the built-ins, by channel order."""
        register(self, FakeMailerChannel())
        register(self, FakeSmsChannel())
        self.assertEqual(self.keys(), BUILTIN_KEYS + ["fake_sms", "fake_mailer"])
        labels = dict(get_action_type_choices())
        self.assertEqual(labels["fake_sms"], "Send as Fake SMS")

    def test_unavailable_channel_is_not_offered(self):
        """A channel whose is_available() is false is left out."""
        register(self, FakeSmsChannel(available=False))
        self.assertEqual(self.keys(), BUILTIN_KEYS)

    def test_action_channel(self):
        """Built-ins and their channel keys are not channels; others are."""
        fake = register(self, FakeSmsChannel())
        self.assertIs(get_action_channel("fake_sms"), fake)
        for key in BUILTIN_KEYS + ["mail", "", None, "gone"]:
            self.assertIsNone(get_action_channel(key), key)

    def test_labels(self):
        """The built-in's label, the channel's, or the key when its app is gone."""
        register(self, FakeSmsChannel())
        self.assertEqual(str(get_action_type_label("email")), "Mail")
        self.assertEqual(get_action_type_label("fake_sms"), "Send as Fake SMS")
        self.assertEqual(get_action_type_label("gone"), "gone")
        self.assertEqual(
            str(WorkflowAction(action_type="assign_task").get_action_type_display()),
            "Assign Task",
        )
        self.assertEqual(
            WorkflowTimeTriggerAction(action_type="fake_sms").get_action_type_display(),
            "Send as Fake SMS",
        )

    def test_template_kind(self):
        """notification template for text channels, mail template for mail ones."""
        self.assertEqual(get_channel_template_kind(FakeSmsChannel()), "notification")
        self.assertEqual(get_channel_template_kind(FakeMailerChannel()), "mail")
        self.assertIsNone(get_channel_template_kind(None))

    def test_action_type_has_no_fixed_choices(self):
        """Both action models store any key up to a channel key's length."""
        for model in (WorkflowAction, WorkflowTimeTriggerAction):
            field = model._meta.get_field("action_type")
            self.assertFalse(field.choices, model.__name__)
            self.assertEqual(field.max_length, delivery_registry.KEY_MAX_LENGTH)
        self.assertEqual([key for key, _l in BUILTIN_ACTION_TYPES], BUILTIN_KEYS)


class WorkflowTestCase(TestCase):
    """A company, two users, templates, a mail server, a rule and the fake channel."""

    def setUp(self):
        super().setUp()
        only_builtin_channels(self)
        self.fake = register(self, FakeSmsChannel())
        self.company = Company.objects.create(name="Workflow Co")
        self.user = User.objects.create_user(
            username="workflow-user",
            email="user@example.com",
            password="x",
            company=self.company,
            contact_number="09121111111",
        )
        self.colleague = User.objects.create_user(
            username="workflow-colleague",
            email="colleague@example.com",
            password="x",
            company=self.company,
            contact_number="09122222222",
        )
        self.common = {
            "company": self.company,
            "created_by": self.user,
            "updated_by": self.user,
        }
        self.mail_template = HorillaMailTemplate.objects.create(
            title="Mail", subject="Subject", body="<p>Body</p>", **self.common
        )
        self.notification_template = NotificationTemplate.objects.create(
            title="Notice", message="<p>Notice for {{ instance.pk }}</p>", **self.common
        )
        self.mail_server = HorillaMailConfiguration.objects.create(
            type="mail", mail_channel="outgoing", host="localhost", **self.common
        )
        self.rule = WorkflowRule.objects.create(
            name="Welcome",
            model=HorillaContentType.objects.get_for_model(Activity),
            trigger_on_create=True,
            **self.common,
        )
        self.instance = Activity(pk=1)

    def action(self, action_type, config=None, model=WorkflowAction, **fields):
        """A saved action of ``action_type`` on the rule."""
        values = {
            "rule": self.rule,
            "action_type": action_type,
            "action_config": config or {},
            "order": model.all_objects.count() + 1,
            **self.common,
        }
        values.update(fields)
        return model.objects.create(**values)

    def sms_action(self, **config):
        """A fake_sms action to the triggering user, with the notification template."""
        values = {
            "template_id": str(self.notification_template.pk),
            "to": "self",
            "also_send_to": "",
        }
        values.update(config)
        return self.action("fake_sms", values)


class ExecuteActionTests(WorkflowTestCase):
    """execute_action() runs a built-in or calls the registered channel."""

    def test_builtins_run_their_executors(self):
        """Existing values keep their executors; no channel is called."""
        for key in BUILTIN_KEYS:
            action = self.action(key)
            executor = mock.Mock()
            with mock.patch.dict(methods.BUILTIN_EXECUTORS, {key: executor}):
                self.assertTrue(execute_action(action, self.instance, self.user))
            executor.assert_called_once_with(action, self.instance, self.user)
        self.assertEqual(self.fake.sent, [])

    def test_channel_action_sends_through_the_channel(self):
        """The channel resolves "to" for its address kind and adds also_send_to."""
        action = self.sms_action(also_send_to=f"{self.colleague.pk},{self.user.pk}")
        self.assertTrue(execute_action(action, self.instance, self.user))
        self.assertEqual(len(self.fake.sent), 1)
        message, instance, recipients, context, user = self.fake.sent[0]
        self.assertEqual(recipients, ["09121111111", "09122222222"])
        self.assertIs(instance, self.instance)
        self.assertEqual(user, self.user)
        self.assertEqual(context["instance"], self.instance)
        self.assertEqual(context["user"], self.user)
        self.assertEqual(context["active_company"], self.company)
        # What channels read from an automation.
        self.assertIsInstance(message, ChannelActionMessage)
        self.assertEqual(message.notification_template, self.notification_template)
        self.assertIsNone(message.mail_template)
        self.assertIsNone(message.mail_server)
        self.assertEqual(message.title, "Welcome")
        self.assertEqual(message.pk, action.pk)
        self.assertEqual(message.company, self.company)
        self.assertEqual(message.mail_to, "self")
        self.assertEqual(message.action, action)
        self.assertEqual(message.rule, self.rule)

    def test_mail_kind_channel_gets_the_mail_template(self):
        """template_id is a mail template for a channel that shows the mail fields."""
        mailer = register(self, FakeMailerChannel())
        action = self.action(
            "fake_mailer",
            {"template_id": str(self.mail_template.pk), "to": "self"},
        )
        execute_action(action, self.instance, self.user)
        message, _i, recipients, _c, _u = mailer.sent[0]
        self.assertEqual(recipients, ["user@example.com"])
        self.assertEqual(message.mail_template, self.mail_template)
        self.assertIsNone(message.notification_template)

    def test_missing_template_or_recipients_sends_nothing(self):
        """
        A channel that needs a template does not send without one (or with
        another company's), or to no one.
        """
        with self.assertLogs("horilla.contrib.workflow.methods", "WARNING") as logs:
            execute_action(self.sms_action(template_id=""), self.instance, self.user)
            execute_action(self.sms_action(template_id="999999"), self.instance, None)
            self.colleague.contact_number = ""
            self.colleague.save()
            execute_action(
                self.sms_action(to="instance.pk", also_send_to=str(self.colleague.pk)),
                self.instance,
                self.user,
            )
            other = Company.objects.create(name="Other Co")
            foreign = NotificationTemplate.objects.create(
                title="Other",
                message="x",
                company=other,
                created_by=self.user,
                updated_by=self.user,
            )
            execute_action(
                self.sms_action(template_id=str(foreign.pk)), self.instance, self.user
            )
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(len(logs.output), 4)
        self.assertIn("no recipients", logs.output[2])
        self.assertIn("not found", logs.output[3])

    def test_unknown_action_type_is_logged_and_skipped(self):
        """A key whose app is gone returns False instead of raising."""
        action = self.sms_action()
        unregister_delivery_channel("fake_sms")
        with self.assertLogs("horilla.contrib.workflow.methods", "ERROR") as logs:
            self.assertFalse(execute_action(action, self.instance, self.user))
        self.assertIn("not a built-in or a registered delivery channel", logs.output[0])

    def test_rule_runs_one_action_per_channel_in_order(self):
        """Mail then SMS is two actions; they run in order, an error does not stop the next."""
        mailer = register(self, FakeMailerChannel())
        calls = []
        mailer.send = lambda *args: calls.append("fake_mailer")
        self.fake.send = lambda *args: calls.append("fake_sms")
        self.action(
            "fake_mailer",
            {"template_id": str(self.mail_template.pk), "to": "self"},
            order=1,
        )
        self.action("gone", order=2)
        self.sms_action(order=3)
        with mock.patch.object(methods, "_schedule_time_triggers"):
            with self.assertLogs("horilla.contrib.workflow.methods", "ERROR"):
                execute_workflow_rule(self.rule, self.instance, self.user, "on_create")
        self.assertEqual(calls, ["fake_mailer", "fake_sms"])

    def test_failing_channel_does_not_stop_the_next_action(self):
        """execute_workflow_rule() logs a channel error and runs the next action."""
        self.fake.send = mock.Mock(side_effect=RuntimeError("gateway down"))
        self.sms_action(order=1)
        update = mock.Mock()
        self.action("update_field", {"field": "subject", "value": "x"}, order=2)
        with mock.patch.dict(methods.BUILTIN_EXECUTORS, {"update_field": update}):
            with mock.patch.object(methods, "_schedule_time_triggers"):
                with self.assertLogs("horilla.contrib.workflow.methods", "ERROR"):
                    execute_workflow_rule(
                        self.rule, self.instance, self.user, "on_create"
                    )
        self.fake.send.assert_called_once()
        update.assert_called_once()


# Saving a notification pushes it over channels; keep that in memory here.
@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
class RealChannelTests(WorkflowTestCase):
    """The mail and notification channels' own send() work with a workflow action."""

    def test_notification_channel_send(self):
        """NotificationChannel.send renders the template for each user."""
        register(self, NotificationAgainChannel())
        action = self.action(
            "notification_again",
            {
                "template_id": str(self.notification_template.pk),
                "to": "self",
                "also_send_to": str(self.colleague.pk),
            },
        )
        execute_action(action, Activity(pk=42), self.user)
        notices = Notification.objects.filter(message__contains="Notice for 42")
        self.assertEqual(
            sorted(notices.values_list("user__username", flat=True)),
            ["workflow-colleague", "workflow-user"],
        )

    def test_mail_channel_send(self):
        """MailChannel.send creates the mail with the company's outgoing server."""
        register(self, MailAgainChannel())
        action = self.action(
            "mail_again",
            {"template_id": str(self.mail_template.pk), "to": "self"},
        )
        with mock.patch("horilla.contrib.mail.delivery.threading.Thread") as thread:
            execute_action(action, Activity(pk=7), self.user)
        mail = HorillaMail.objects.get(object_id=7)
        self.assertEqual(mail.to, "user@example.com")
        self.assertEqual(mail.subject, "Subject")
        self.assertEqual(mail.sender, self.mail_server)
        thread.return_value.start.assert_called_once_with()


class TimeTriggerTests(WorkflowTestCase):
    """execute_workflow_time_trigger() calls the same dispatcher."""

    def execution(self, action_type, config):
        """A pending time-trigger execution of ``action_type`` with ``config``."""
        trigger = self.action(
            action_type,
            config,
            model=WorkflowTimeTriggerAction,
            delay_value=1,
            delay_unit="days",
            trigger_date_field="rule_trigger_date",
        )
        activity = Activity.objects.create(
            subject="Call", activity_type="task", **self.common
        )
        return ScheduledWorkflowExecution.objects.create(
            time_trigger=trigger,
            object_id=activity.pk,
            scheduled_at=activity.created_at,
            **self.common,
        )

    def test_channel_time_trigger_sends_and_completes(self):
        """Channel time trigger sends and completes."""
        execution = self.execution(
            "fake_sms",
            {"template_id": str(self.notification_template.pk), "to": "self"},
        )
        execute_workflow_time_trigger(execution.pk)
        execution.refresh_from_db()
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_COMPLETED)
        self.assertEqual(len(self.fake.sent), 1)
        # The rule's user stands in for the one who triggered it.
        self.assertEqual(self.fake.sent[0][2], ["09121111111"])

    def test_unregistered_channel_fails_without_retry(self):
        """An unregistered channel fails without a retry."""
        execution = self.execution("gone", {})
        with self.assertLogs("horilla.contrib.workflow.methods", "ERROR"):
            execute_workflow_time_trigger(execution.pk)
        execution.refresh_from_db()
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_FAILED)
        self.assertIn("'gone'", execution.error_message)


class TimeTriggerRecheckTests(WorkflowTestCase):
    """A due time trigger runs only while its rule still applies to the record."""

    def setUp(self):
        super().setUp()
        WorkflowCondition.objects.create(
            rule=self.rule,
            field="status",
            operator="exact",
            value="scheduled",
            **self.common,
        )
        self.trigger = self.action(
            "fake_sms",
            {"template_id": str(self.notification_template.pk), "to": "self"},
            model=WorkflowTimeTriggerAction,
            delay_value=1,
            delay_unit="days",
            trigger_date_field="rule_trigger_date",
        )
        self.activity = Activity.objects.create(
            subject="Call", activity_type="task", status="scheduled", **self.common
        )
        self.execution = ScheduledWorkflowExecution.objects.create(
            time_trigger=self.trigger,
            object_id=self.activity.pk,
            scheduled_at=self.activity.created_at,
            **self.common,
        )

    def run_execution(self):
        """Run the execution through the scheduler task and return it."""
        execute_workflow_time_trigger(self.execution.pk)
        self.execution.refresh_from_db()
        return self.execution

    def assert_skipped(self, reason):
        """The run is skipped for ``reason`` and sends nothing."""
        execution = self.run_execution()
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_SKIPPED)
        self.assertEqual(execution.error_message, reason)
        self.assertIsNotNone(execution.executed_at)

    def test_runs_while_the_record_meets_the_criteria(self):
        """A time trigger runs while the record meets the criteria."""
        execution = self.run_execution()
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_COMPLETED)
        self.assertEqual(len(self.fake.sent), 1)

    def test_skipped_when_the_record_no_longer_meets_the_criteria(self):
        """It is skipped when the record no longer meets the criteria."""
        Activity.objects.filter(pk=self.activity.pk).update(status="completed")
        self.assert_skipped("The record no longer meets the workflow rule's criteria.")

    def test_skipped_when_the_rule_is_inactive(self):
        """It is skipped when the rule is inactive."""
        WorkflowRule.objects.filter(pk=self.rule.pk).update(is_active=False)
        self.assert_skipped("The workflow rule is inactive.")

    def test_skipped_when_the_time_trigger_is_inactive(self):
        """It is skipped when the time trigger is inactive."""
        WorkflowTimeTriggerAction.objects.filter(pk=self.trigger.pk).update(
            is_active=False
        )
        self.assert_skipped("The time trigger is inactive.")

    def test_a_skipped_execution_is_not_run_again(self):
        """A skipped execution is not run again."""
        Activity.objects.filter(pk=self.activity.pk).update(status="completed")
        self.run_execution()
        Activity.objects.filter(pk=self.activity.pk).update(status="scheduled")
        execution = self.run_execution()
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_SKIPPED)

    def test_deleted_record_still_fails(self):
        """A deleted record still fails."""
        Activity.all_objects.filter(pk=self.activity.pk).delete()
        execution = self.run_execution()
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_FAILED)
        self.assertEqual(self.fake.sent, [])

    def test_skip_check_reads_only_the_conditions(self):
        """The skip check reads only the conditions."""
        rule_activity = Activity.objects.get(pk=self.activity.pk)
        trigger = WorkflowTimeTriggerAction.objects.select_related("rule").get(
            pk=self.trigger.pk
        )
        # Only the rule's conditions are read.
        with self.assertNumQueries(2):
            self.assertEqual(
                methods.time_trigger_skip_reason(trigger, rule_activity), ""
            )

    def test_runs_when_the_record_is_back_in_the_criteria_when_due(self):
        """It runs when the record is back in the criteria when due."""
        Activity.objects.filter(pk=self.activity.pk).update(status="completed")
        Activity.objects.filter(pk=self.activity.pk).update(status="scheduled")
        execution = self.run_execution()
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_COMPLETED)
        self.assertEqual(len(self.fake.sent), 1)

    def test_a_rule_without_criteria_still_runs(self):
        """A rule without criteria still runs."""
        self.rule.conditions.all().delete()
        Activity.objects.filter(pk=self.activity.pk).update(status="completed")
        execution = self.run_execution()
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_COMPLETED)
        self.assertEqual(len(self.fake.sent), 1)

    def test_the_criteria_are_read_as_they_are_when_due(self):
        """The criteria are read as they are when due."""
        self.rule.conditions.update(value="completed")
        self.assert_skipped("The record no longer meets the workflow rule's criteria.")

    def test_the_scheduler_queues_only_pending_executions(self):
        """The scheduler queues only pending executions."""
        Activity.objects.filter(pk=self.activity.pk).update(status="completed")
        self.run_execution()
        pending = ScheduledWorkflowExecution.objects.create(
            time_trigger=self.trigger,
            object_id=self.activity.pk,
            scheduled_at=self.activity.created_at,
            **self.common,
        )
        with mock.patch.object(execute_workflow_time_trigger, "delay") as delay:
            process_scheduled_workflow_executions()
        delay.assert_called_once_with(pending.pk)


class AssignTaskDueBasisTests(WorkflowTestCase):
    """assign_task counts the due date from the basis the action form saved."""

    def setUp(self):
        super().setUp()
        self.record = Activity.objects.create(
            subject="Call", activity_type="task", **self.common
        )
        now = timezone.now()
        self.created_at = now - timedelta(days=30)
        self.updated_at = now - timedelta(days=10)
        # update() writes the values as given; save() would apply auto_now.
        Activity.objects.filter(pk=self.record.pk).update(
            created_at=self.created_at, updated_at=self.updated_at
        )
        self.record.refresh_from_db()

    def task_config(self, **config):
        """An ``assign_task`` config, with ``config`` overriding the defaults."""
        return {"title": "Follow up", "due_in_days": "3", **config}

    def run_task(self, instance, **config):
        """Run an assign_task action on ``instance`` and return the task it made."""
        action = self.action("assign_task", self.task_config(**config))
        self.assertTrue(execute_action(action, instance, self.user))
        return Activity.objects.get(subject="Follow up")

    def test_record_submission_date_counts_from_created_at(self):
        """The record submission date counts from ``created_at``."""
        task = self.run_task(self.record, due_basis="record_submission_date")
        self.assertEqual(task.due_datetime, self.created_at + timedelta(days=3))

    def test_record_update_date_counts_from_updated_at(self):
        """The record update date counts from ``updated_at``."""
        task = self.run_task(self.record, due_basis="record_update_date")
        self.assertEqual(task.due_datetime, self.updated_at + timedelta(days=3))

    def test_rule_trigger_date_or_no_basis_counts_from_now(self):
        """Configs saved before the form offered the record dates keep working."""
        for config in ({"due_basis": "rule_trigger_date"}, {}):
            with self.subTest(config=config):
                Activity.objects.filter(subject="Follow up").delete()
                before = timezone.now()
                task = self.run_task(self.record, **config)
                after = timezone.now()
                self.assertGreaterEqual(task.due_datetime, before + timedelta(days=3))
                self.assertLessEqual(task.due_datetime, after + timedelta(days=3))

    def test_record_without_the_date_counts_from_now(self):
        """An unsaved record has no created_at / updated_at yet."""
        for basis in ("record_submission_date", "record_update_date"):
            with self.subTest(basis=basis):
                Activity.objects.filter(subject="Follow up").delete()
                before = timezone.now()
                task = self.run_task(self.instance, due_basis=basis)
                after = timezone.now()
                self.assertGreaterEqual(task.due_datetime, before + timedelta(days=3))
                self.assertLessEqual(task.due_datetime, after + timedelta(days=3))

    def test_time_trigger_counts_from_the_record_date(self):
        """A time trigger runs the same executor on the record it reloads."""
        trigger = self.action(
            "assign_task",
            self.task_config(due_basis="record_update_date"),
            model=WorkflowTimeTriggerAction,
            delay_value=1,
            delay_unit="days",
            trigger_date_field="rule_trigger_date",
        )
        execution = ScheduledWorkflowExecution.objects.create(
            time_trigger=trigger,
            object_id=self.record.pk,
            scheduled_at=timezone.now(),
            **self.common,
        )
        execute_workflow_time_trigger(execution.pk)
        execution.refresh_from_db()
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_COMPLETED)
        task = Activity.objects.get(subject="Follow up")
        self.assertEqual(task.due_datetime, self.updated_at + timedelta(days=3))


class FormTests(WorkflowTestCase):
    """The action forms check action_type against the registry."""

    def form(self, action_type, form_class=WorkflowActionForm, **data):
        """Validate ``form_class`` for ``action_type`` and return the form."""
        values = {"rule": self.rule.pk, "action_type": action_type, "order": 1}
        if form_class is WorkflowTimeTriggerActionForm:
            values.update(
                {
                    "delay_value": 1,
                    "delay_unit": "days",
                    "delay_direction": "after",
                    "trigger_date_field": "rule_trigger_date",
                }
            )
        values.update(data)
        return form_class(data=values)

    def test_channel_action_stores_template_to_and_also_send_to(self):
        """Channel action stores template to and also send to."""
        for form_class in (WorkflowActionForm, WorkflowTimeTriggerActionForm):
            form = self.form(
                "fake_sms",
                form_class,
                channel_template_id=str(self.notification_template.pk),
                channel_to="self,instance.contact_number",
                channel_also_send_to=str(self.colleague.pk),
                # Another action type's leftover fields are not stored.
                email_to="self",
            )
            self.assertTrue(form.is_valid(), form.errors)
            action = form.save()
            self.assertEqual(action.action_type, "fake_sms")
            self.assertEqual(
                action.action_config,
                {
                    "template_id": str(self.notification_template.pk),
                    "to": "self,instance.contact_number",
                    "also_send_to": str(self.colleague.pk),
                },
            )

    def test_channel_action_needs_its_template(self):
        """Channel action needs its template."""
        form = self.form("fake_sms", channel_to="self")
        self.assertFalse(form.is_valid())
        self.assertIn("Select a template.", form.non_field_errors())

    def test_unknown_or_unavailable_action_type_is_refused(self):
        """Unknown or unavailable action type is refused."""
        for key in ("gone", "mail"):
            form = self.form(key, channel_template_id="1")
            self.assertFalse(form.is_valid(), key)
            self.assertIn("is not an available action", str(form.non_field_errors()))
        self.fake.available = False
        form = self.form("fake_sms", channel_template_id="1")
        self.assertFalse(form.is_valid())

    def test_builtins_keep_their_config(self):
        """Built-in actions keep their config."""
        form = self.form(
            "notification",
            notification_template_id=str(self.notification_template.pk),
            notification_to="self",
            notification_custom_message="Hi",
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(
            form.save().action_config,
            {
                "template_id": str(self.notification_template.pk),
                "to": "self",
                "also_notify_to": "",
                "custom_message": "Hi",
            },
        )

    def test_edit_form_seeds_the_channel_fields(self):
        """Edit form seeds the channel fields."""
        action = self.sms_action(also_send_to=str(self.colleague.pk))
        form = WorkflowActionForm(instance=action)
        self.assertEqual(
            form.fields["channel_template_id"].initial,
            str(self.notification_template.pk),
        )
        self.assertEqual(form.fields["channel_to"].initial, "self")
        self.assertEqual(
            form.fields["channel_also_send_to"].initial, str(self.colleague.pk)
        )


class ViewTests(WorkflowTestCase):
    """The action modals list the registered channels and their fields."""

    def setUp(self):
        super().setUp()
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.admin = User.objects.create_superuser(
            username="workflow-admin",
            email="admin@example.com",
            password="x",
            company=self.company,
        )
        self.client.force_login(self.admin)

    def get(self, url, **params):
        """GET ``url`` as an HTMX request with ``params``."""
        return self.client.get(url, params, HTTP_HX_REQUEST="true")

    def type_options(self, response, select_id):
        """The option values of the select with ``select_id``."""
        select = re.search(
            rf'<select[^>]*id="{select_id}".*?</select>',
            response.content.decode(),
            re.S,
        ).group(0)
        return re.findall(r'<option value="([^"]*)"', select)

    def test_add_modals_list_the_builtins_and_the_channels(self):
        """Add modals list the builtins and the channels."""
        for url, select_id in (
            (
                reverse("workflow:workflow_action_add_view", args=[self.rule.pk]),
                "wf-action-type-select",
            ),
            (
                reverse("workflow:workflow_time_trigger_add_view", args=[self.rule.pk]),
                "wf-tt-action-type-select",
            ),
        ):
            response = self.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                self.type_options(response, select_id),
                [""] + BUILTIN_KEYS + ["fake_sms"],
            )
            self.assertContains(response, "Send as Fake SMS")

    def test_fields_fragment_for_a_channel(self):
        """The fields fragment renders a channel's fields."""
        response = self.get(
            reverse("workflow:workflow_action_fields_view"),
            action_type="fake_sms",
            rule_pk=self.rule.pk,
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('name="channel_template_id"', content)
        self.assertIn(f'value="{self.notification_template.pk}"', content)
        self.assertIn('name="channel_to"', content)
        self.assertIn('name="channel_also_send_to"', content)
        # The fake channel's own recipient choices (phone address kind).
        self.assertIn('value="self"', content)
        self.assertIn('value="instance.owner"', content)

    def test_fields_fragment_refuses_what_is_not_offered(self):
        """Fields fragment refuses what is not offered."""
        for key in ("gone", "mail"):
            response = self.get(
                reverse("workflow:workflow_action_fields_view"),
                action_type=key,
                rule_pk=self.rule.pk,
            )
            self.assertEqual(response.content, b"", key)

    def test_edit_modal_selects_the_channel_and_fills_its_fields(self):
        """Edit modal selects the channel and fills its fields."""
        action = self.sms_action(to="self")
        response = self.get(
            reverse("workflow:workflow_action_edit_view", args=[action.pk])
        )
        self.assertRegex(response.content.decode(), r'value="fake_sms"\s+selected')
        self.assertRegex(
            response.content.decode(), r'id="wf-channel-to-val"\s+value="self"'
        )

    def test_edit_modal_keeps_a_type_that_is_no_longer_offered(self):
        """Edit modal keeps a type that is no longer offered."""
        action = self.sms_action()
        self.fake.available = False
        response = self.get(
            reverse("workflow:workflow_action_edit_view", args=[action.pk])
        )
        self.assertIn("fake_sms", self.type_options(response, "wf-action-type-select"))

    def test_saving_a_channel_action(self):
        """Saving a channel action stores it."""
        response = self.client.post(
            reverse("workflow:workflow_action_add_view", args=[self.rule.pk]),
            {
                "rule": self.rule.pk,
                "order": 1,
                "action_type": "fake_sms",
                "channel_template_id": self.notification_template.pk,
                "channel_to": "self",
                "channel_also_send_to": "",
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        action = WorkflowAction.all_objects.get(rule=self.rule)
        self.assertEqual(action.action_type, "fake_sms")
        self.assertEqual(action.action_config["to"], "self")

    def test_invalid_post_shows_the_error_and_keeps_the_fields(self):
        """An invalid post shows the error and keeps the fields."""
        response = self.client.post(
            reverse("workflow:workflow_action_add_view", args=[self.rule.pk]),
            {
                "rule": self.rule.pk,
                "order": 1,
                "action_type": "fake_sms",
                "channel_to": "self",
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertContains(response, "Select a template.")
        self.assertRegex(
            response.content.decode(), r'id="wf-channel-to-val"\s+value="self"'
        )
        self.assertFalse(WorkflowAction.all_objects.filter(rule=self.rule).exists())

    def test_time_trigger_history_shows_a_skipped_execution_and_why(self):
        """The time trigger history shows a skipped execution and why."""
        trigger = self.action(
            "fake_sms",
            model=WorkflowTimeTriggerAction,
            delay_value=1,
            delay_unit="days",
            trigger_date_field="rule_trigger_date",
        )
        ScheduledWorkflowExecution.objects.create(
            time_trigger=trigger,
            object_id=1,
            scheduled_at=trigger.created_at,
            status=ScheduledWorkflowExecution.STATUS_SKIPPED,
            error_message="The time trigger is inactive.",
            **self.common,
        )
        response = self.get(
            reverse(
                "workflow:workflow_time_trigger_history_view",
                kwargs={"rule_pk": self.rule.pk},
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Skipped")
        self.assertContains(response, "The time trigger is inactive.")


class EditEntersCriteriaTests(WorkflowTestCase):
    """
    A rule on departments with the criteria "description is Open", run on
    create and edit, saved through the real pre_save / post_save signals: an
    edit runs it only when the record enters the criteria.
    """

    def setUp(self):
        super().setUp()
        # Workflow models opt in, and Department is not one of them.
        workflow_models = FEATURE_REGISTRY["workflow_models"]
        if Department not in workflow_models:
            workflow_models.append(Department)
            self.addCleanup(workflow_models.remove, Department)
        self.rule = self.department_rule("Department opened", description="Open")
        patcher = mock.patch.object(methods, "execute_action")
        self.execute = patcher.start()
        self.addCleanup(patcher.stop)

    def department_rule(self, name, logical_operator="and", **criteria):
        """An edit and create rule with ``criteria``, an action and a time trigger."""
        rule = WorkflowRule.objects.create(
            name=name,
            model=HorillaContentType.objects.get_for_model(Department),
            trigger_on_create=True,
            trigger_on_edit=True,
            **self.common,
        )
        for order, (field, value) in enumerate(criteria.items(), start=1):
            WorkflowCondition.objects.create(
                rule=rule,
                field=field,
                operator="exact",
                value=value,
                logical_operator=logical_operator,
                order=order,
                **self.common,
            )
        self.action("notification", {"to": "self"}, rule=rule)
        self.action(
            "notification",
            {"to": "self"},
            model=WorkflowTimeTriggerAction,
            rule=rule,
            delay_value=1,
            delay_unit="days",
            delay_direction="after",
            trigger_date_field="rule_trigger_date",
        )
        return rule

    def department(self, description, name="Support"):
        """A department saved (created) with ``description``."""
        return Department.objects.create(
            department_name=name, description=description, **self.common
        )

    def save(self, department, **values):
        """
        Edit ``department`` with ``values`` and save it (a save with no
        change writes nothing and sends no signal).
        """
        for name, value in values.items():
            setattr(department, name, value)
        department.save()

    def executions(self, rule=None, **filters):
        """The time-trigger executions of ``rule``, narrowed by ``filters``."""
        return ScheduledWorkflowExecution.objects.filter(
            time_trigger__rule=rule or self.rule, **filters
        )

    def pending(self, rule=None):
        """The rule's executions still waiting to fire."""
        return self.executions(rule, status=ScheduledWorkflowExecution.STATUS_PENDING)

    def assert_runs(self, count, rule=None):
        """The rule ran ``count`` times: its action and its time trigger."""
        self.assertEqual(self.executions(rule).count(), count)

    def test_create_runs_and_later_matching_edits_do_not(self):
        """Create runs, and later matching edits do not."""
        department = self.department("Open")
        self.assert_runs(1)
        self.save(department, department_name="Help desk")
        self.save(department, department_name="Service desk")
        self.assert_runs(1)
        self.assertEqual(self.execute.call_count, 1)

    def test_edit_into_the_criteria_runs_once(self):
        """Editing into the criteria runs once."""
        department = self.department("Closed")
        self.assert_runs(0)
        self.save(department, description="Open")
        self.assert_runs(1)
        self.save(department, department_name="Help desk")
        self.save(department, department_name="Service desk")
        self.assert_runs(1)
        self.assertEqual(self.execute.call_count, 1)

    def test_runs_again_after_leaving_and_reentering(self):
        """It runs again after leaving and re-entering."""
        department = self.department("Closed")
        self.save(department, description="Open")
        self.save(department, description="Closed")
        self.assert_runs(1)
        self.save(department, description="Open")
        self.assert_runs(2)

    def test_leaving_the_criteria_skips_pending_time_triggers(self):
        """Leaving the criteria skips pending time triggers."""
        department = self.department("Closed")
        self.save(department, description="Open")
        self.assertEqual(self.pending().count(), 1)
        self.save(department, description="Closed")
        self.assertFalse(self.pending().exists())
        skipped = self.executions().get()
        self.assertEqual(skipped.status, ScheduledWorkflowExecution.STATUS_SKIPPED)
        self.assertEqual(
            skipped.error_message,
            "The record stopped meeting the workflow rule's criteria.",
        )
        self.assertIsNotNone(skipped.executed_at)
        # Back in before the delay was due: one new execution, from the new entry.
        self.save(department, description="Open")
        self.assertEqual(self.pending().count(), 1)
        self.assertEqual(self.execute.call_count, 2)

    def test_leaving_skips_only_that_record_and_rule(self):
        """Leaving skips only that record and rule."""
        other_rule = WorkflowRule.objects.create(
            name="Any department",
            model=HorillaContentType.objects.get_for_model(Department),
            trigger_on_create=True,
            **self.common,
        )
        self.action(
            "notification",
            {"to": "self"},
            model=WorkflowTimeTriggerAction,
            rule=other_rule,
            delay_value=1,
            delay_unit="days",
            delay_direction="after",
            trigger_date_field="rule_trigger_date",
        )
        leaving = self.department("Closed")
        staying = self.department("Closed", name="Sales")
        self.save(leaving, description="Open")
        self.save(staying, description="Open")
        self.save(leaving, description="Closed")
        self.assertEqual(
            list(self.pending().values_list("object_id", flat=True)), [staying.pk]
        )
        self.assertEqual(self.pending(other_rule).count(), 2)

    def test_each_rule_is_decided_on_its_own_criteria(self):
        """Each rule is decided on its own criteria."""
        sales = self.department_rule("Sales department", department_name="Sales")
        department = self.department("Closed")
        self.save(department, description="Open")
        self.assert_runs(1)
        self.assert_runs(0, sales)
        self.save(department, department_name="Sales")
        self.assert_runs(1)
        self.assert_runs(1, sales)

    def test_or_criteria_still_met_through_another_condition(self):
        """OR criteria are still met through another condition."""
        rule = self.department_rule(
            "Open or sales",
            logical_operator="or",
            description="Open",
            department_name="Sales",
        )
        department = self.department("Closed")
        self.save(department, description="Open")
        self.assert_runs(1, rule)
        # Now met through both conditions, then through the name alone.
        self.save(department, department_name="Sales")
        self.save(department, description="Closed")
        self.assert_runs(1, rule)
        self.assertEqual(self.pending(rule).count(), 1)

    def test_create_only_rule_keeps_the_execution_until_it_is_due(self):
        """A create-only rule keeps the execution until it is due."""
        WorkflowRule.objects.filter(pk=self.rule.pk).update(trigger_on_edit=False)
        department = self.department("Open")
        self.save(department, description="Closed")
        execution = self.pending().get()
        execute_workflow_time_trigger(execution.pk)
        execution.refresh_from_db()
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_SKIPPED)
        self.assertEqual(
            execution.error_message,
            "The record no longer meets the workflow rule's criteria.",
        )

    def test_create_only_rule_reads_nothing_on_edit(self):
        """A create-only rule reads nothing on edit."""
        WorkflowRule.objects.filter(pk=self.rule.pk).update(trigger_on_edit=False)
        department = self.department("Closed")
        with self.assertNumQueries(1):
            self.assertEqual(criteria_met_before_save(department), {})
        self.save(department, description="Open")
        self.assert_runs(0)

    def test_edit_rule_without_criteria_runs_on_every_edit(self):
        """A record cannot enter criteria that do not exist."""
        self.rule.conditions.all().delete()
        department = self.department("Closed")
        self.assert_runs(1)
        with self.assertNumQueries(1):
            self.assertEqual(criteria_met_before_save(department), {})
        self.save(department, description="Open")
        self.save(department, department_name="Help desk")
        self.assert_runs(3)

    def test_stored_record_is_read_for_an_edit_rule_with_criteria(self):
        """The stored record is read for an edit rule with criteria."""
        department = self.department("Open")
        self.assertEqual(criteria_met_before_save(department), {self.rule.pk: True})
        Department.objects.filter(pk=department.pk).update(description="Closed")
        self.assertEqual(criteria_met_before_save(department), {self.rule.pk: False})

    def test_inactive_rules_and_rules_of_another_company_are_not_read(self):
        """Inactive rules and rules of another company are not read."""
        department = self.department("Open")
        WorkflowRule.objects.filter(pk=self.rule.pk).update(is_active=False)
        with self.assertNumQueries(1):
            self.assertEqual(criteria_met_before_save(department), {})
        other = Company.objects.create(name="Other Co")
        WorkflowRule.all_objects.filter(pk=self.rule.pk).update(
            is_active=True, company=other
        )
        self.assertEqual(criteria_met_before_save(department), {})

    def test_record_missing_from_the_database_counts_as_not_met_before(self):
        """A record missing from the database counts as not met before."""
        department = self.department("Open")
        Department.objects.filter(pk=department.pk).delete()
        self.assertEqual(criteria_met_before_save(department), {})

    def test_no_before_state_runs_as_entering_the_criteria(self):
        """A rule turned on between pre_save and post_save, or a failed pre_save."""
        department = self.department("Open")
        self.execute.reset_mock()
        execute_workflow_rule(self.rule, department, self.user, "on_update")
        self.assertEqual(self.execute.call_count, 1)
        execute_workflow_rule(
            self.rule, department, self.user, "on_update", met_before={}
        )
        self.assertEqual(self.execute.call_count, 2)
        execute_workflow_rule(
            self.rule,
            department,
            self.user,
            "on_update",
            met_before={self.rule.pk: True},
        )
        self.assertEqual(self.execute.call_count, 2)

    def test_new_raw_and_unregistered_saves_read_nothing(self):
        """New, raw and unregistered saves read nothing."""
        department = self.department("Open")
        self.assertNotIn(WorkflowRule, FEATURE_REGISTRY.get("workflow_models", []))
        with self.assertNumQueries(0):
            signals.remember_workflow_criteria_before_save(
                Department, Department(department_name="New")
            )
            signals.remember_workflow_criteria_before_save(
                Department, department, raw=True
            )
            signals.remember_workflow_criteria_before_save(WorkflowRule, self.rule)
            # Not even the table check of is_running_migrations() runs.
            signals.trigger_workflow_rules_on_save(
                WorkflowRule, self.rule, created=False
            )
        self.assertNotIn(signals._MET_BEFORE_ATTR, department.__dict__)

    def test_a_save_made_by_a_workflow_action_reads_nothing(self):
        """A save made by a workflow action reads nothing."""
        department = self.department("Open")
        previous = getattr(_thread_local, "_workflow_executing", None)
        _thread_local._workflow_executing = {(Department, department.pk)}
        try:
            with self.assertNumQueries(0):
                signals.remember_workflow_criteria_before_save(Department, department)
        finally:
            _thread_local._workflow_executing = previous or set()
        self.assertNotIn(signals._MET_BEFORE_ATTR, department.__dict__)

    def test_state_left_by_an_earlier_save_is_not_reused(self):
        """State left by an earlier save is not reused."""
        department = self.department("Closed")
        # As left by a save that raised between pre_save and post_save.
        department.__dict__[signals._MET_BEFORE_ATTR] = {self.rule.pk: True}
        self.save(department, description="Open")
        self.assert_runs(1)
        self.assertNotIn(signals._MET_BEFORE_ATTR, department.__dict__)

    def test_leaving_ends_a_repeat_and_reentry_starts_a_new_one(self):
        """Leaving ends a repeat, and re-entry starts a new one."""
        WorkflowTimeTriggerAction.objects.filter(rule=self.rule).update(
            repeat_every_value=1, repeat_every_unit="days"
        )
        department = self.department("Closed")
        self.save(department, description="Open")
        first = self.pending().get()
        execute_workflow_time_trigger(first.pk)
        second = self.pending().get()
        self.assertEqual(second.scheduled_at, first.scheduled_at + timedelta(days=1))
        self.save(department, description="Closed")
        self.assertFalse(self.pending().exists())
        second.refresh_from_db()
        self.assertEqual(second.status, ScheduledWorkflowExecution.STATUS_SKIPPED)
        # Back in: a new repeat, counted from the new entry.
        self.save(department, description="Open")
        third = self.pending().get()
        self.assertNotIn(third.pk, (first.pk, second.pk))
        self.assertGreater(third.scheduled_at, first.scheduled_at)

    def test_a_rule_without_criteria_keeps_one_repeat_per_record(self):
        """A rule without criteria keeps one repeat per record."""
        self.rule.conditions.all().delete()
        WorkflowTimeTriggerAction.objects.filter(rule=self.rule).update(
            repeat_every_value=1, repeat_every_unit="days"
        )
        department = self.department("Closed")
        self.save(department, department_name="Help desk")
        self.save(department, department_name="Service desk")
        # The immediate action runs on each save; the repeat is not doubled.
        self.assertEqual(self.execute.call_count, 3)
        self.assertEqual(self.pending().count(), 1)


class RepeatTimeTriggerTests(WorkflowTestCase):
    """
    A time trigger that repeats every day on a rule with the criteria
    "status is scheduled": each completed run schedules the next one while
    the activity still meets the criteria.
    """

    def setUp(self):
        super().setUp()
        WorkflowCondition.objects.create(
            rule=self.rule,
            field="status",
            operator="exact",
            value="scheduled",
            **self.common,
        )
        self.trigger = self.action(
            "fake_sms",
            {"template_id": str(self.notification_template.pk), "to": "self"},
            model=WorkflowTimeTriggerAction,
            delay_value=1,
            delay_unit="days",
            trigger_date_field="rule_trigger_date",
            repeat_every_value=1,
            repeat_every_unit="days",
        )
        self.activity = Activity.objects.create(
            subject="Call", activity_type="task", status="scheduled", **self.common
        )
        self.first = self.execution(timezone.now() - timedelta(minutes=1))

    def execution(self, scheduled_at, **fields):
        """A scheduled execution due at ``scheduled_at``."""
        return ScheduledWorkflowExecution.objects.create(
            time_trigger=self.trigger,
            object_id=self.activity.pk,
            scheduled_at=scheduled_at,
            **self.common,
            **fields,
        )

    def run_execution(self, execution):
        """Run ``execution`` through the scheduler task and return it."""
        execute_workflow_time_trigger(execution.pk)
        execution.refresh_from_db()
        return execution

    def pending(self):
        """The trigger's executions still waiting to fire."""
        return ScheduledWorkflowExecution.all_objects.filter(
            time_trigger=self.trigger,
            status=ScheduledWorkflowExecution.STATUS_PENDING,
        )

    def set_trigger(self, **fields):
        """Update the trigger's fields without saving the model."""
        WorkflowTimeTriggerAction.objects.filter(pk=self.trigger.pk).update(**fields)

    def test_a_trigger_without_repeat_runs_once(self):
        """A trigger without repeat runs once."""
        self.set_trigger(repeat_every_value=None)
        execution = self.run_execution(self.first)
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_COMPLETED)
        self.assertFalse(self.pending().exists())

    def test_a_completed_run_schedules_the_next_one_interval_after_it(self):
        """A completed run schedules the next one an interval after it."""
        self.run_execution(self.first)
        following = self.pending().get()
        self.assertEqual(
            following.scheduled_at, self.first.scheduled_at + timedelta(days=1)
        )
        self.assertEqual(following.object_id, self.activity.pk)
        self.assertEqual(following.company, self.company)

    def test_it_keeps_repeating_while_the_record_meets_the_criteria(self):
        """It keeps repeating while the record meets the criteria."""
        execution = self.first
        for _ in range(3):
            self.run_execution(execution)
            execution = self.pending().get()
        self.assertEqual(len(self.fake.sent), 3)
        self.assertEqual(
            execution.scheduled_at, self.first.scheduled_at + timedelta(days=3)
        )
        self.assertEqual(
            ScheduledWorkflowExecution.all_objects.filter(
                time_trigger=self.trigger,
                status=ScheduledWorkflowExecution.STATUS_COMPLETED,
            ).count(),
            3,
        )

    def test_the_repeat_ends_when_the_record_leaves_the_criteria(self):
        """The repeat ends when the record leaves the criteria."""
        self.run_execution(self.first)
        Activity.objects.filter(pk=self.activity.pk).update(status="completed")
        skipped = self.run_execution(self.pending().get())
        self.assertEqual(skipped.status, ScheduledWorkflowExecution.STATUS_SKIPPED)
        self.assertFalse(self.pending().exists())
        self.assertEqual(len(self.fake.sent), 1)

    def test_the_repeat_ends_when_the_rule_or_the_trigger_is_inactive(self):
        """The repeat ends when the rule or the trigger is inactive."""
        for model, pk in (
            (WorkflowRule, self.rule.pk),
            (WorkflowTimeTriggerAction, self.trigger.pk),
        ):
            with self.subTest(model=model.__name__):
                ScheduledWorkflowExecution.all_objects.filter(
                    time_trigger=self.trigger
                ).delete()
                model.objects.filter(pk=pk).update(is_active=False)
                execution = self.run_execution(self.execution(timezone.now()))
                self.assertEqual(
                    execution.status, ScheduledWorkflowExecution.STATUS_SKIPPED
                )
                self.assertFalse(self.pending().exists())
                model.objects.filter(pk=pk).update(is_active=True)
        self.assertEqual(self.fake.sent, [])

    def test_a_late_run_goes_to_the_next_time_still_ahead(self):
        """A late run goes to the next time still ahead."""
        start = self.first.scheduled_at
        late = schedule_next_repeat(self.first, now=start + timedelta(days=3, hours=12))
        self.assertEqual(late.scheduled_at, start + timedelta(days=4))
        late.delete()
        # Exactly on a slot: the next one is still ahead.
        on_slot = schedule_next_repeat(self.first, now=start + timedelta(days=2))
        self.assertEqual(on_slot.scheduled_at, start + timedelta(days=3))

    def test_minutes_and_hours(self):
        """Repeat intervals work in minutes and hours."""
        self.trigger.repeat_every_unit = "minutes"
        self.trigger.repeat_every_value = 30
        self.assertEqual(self.trigger.repeat_interval(), timedelta(minutes=30))
        self.trigger.repeat_every_unit = "hours"
        self.assertEqual(self.trigger.repeat_interval(), timedelta(hours=30))
        self.assertEqual(
            str(self.trigger.get_repeat_display()), "Repeats every 30 Hours"
        )
        self.trigger.repeat_every_value = None
        self.assertIsNone(self.trigger.repeat_interval())
        self.assertEqual(self.trigger.get_repeat_display(), "")

    def test_a_failed_send_still_schedules_the_next_run(self):
        """A failed send still schedules the next run."""
        with mock.patch.object(
            methods, "execute_action", side_effect=RuntimeError("provider down")
        ), self.assertLogs("horilla.contrib.workflow.tasks", "ERROR"):
            with self.assertRaises(RuntimeError):
                execute_workflow_time_trigger(self.first.pk)
        self.first.refresh_from_db()
        self.assertEqual(self.first.status, ScheduledWorkflowExecution.STATUS_FAILED)
        self.assertEqual(self.pending().count(), 1)

    def test_an_action_type_that_is_gone_ends_the_repeat(self):
        """An action type that is gone ends the repeat."""
        self.set_trigger(action_type="gone")
        with self.assertLogs("horilla.contrib.workflow.methods", "ERROR"):
            execution = self.run_execution(self.first)
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_FAILED)
        self.assertFalse(self.pending().exists())

    def test_a_deleted_record_ends_the_repeat(self):
        """A deleted record ends the repeat."""
        Activity.all_objects.filter(pk=self.activity.pk).delete()
        execution = self.run_execution(self.first)
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_FAILED)
        self.assertFalse(self.pending().exists())

    def test_clearing_the_repeat_lets_the_pending_run_happen_and_stops(self):
        """Clearing the repeat lets the pending run happen, then stops."""
        self.run_execution(self.first)
        self.set_trigger(repeat_every_value=None)
        execution = self.run_execution(self.pending().get())
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_COMPLETED)
        self.assertFalse(self.pending().exists())
        self.assertEqual(len(self.fake.sent), 2)

    def test_one_repeat_per_record(self):
        """There is one repeat per record."""
        # The rule fires again while a run waits: no second chain.
        _schedule_time_triggers(self.rule, self.activity)
        self.assertEqual(self.pending().count(), 1)
        # Another run waits when this one completes: nothing is added.
        other = self.execution(timezone.now() + timedelta(hours=5))
        self.run_execution(self.first)
        self.assertEqual(list(self.pending()), [other])

    def test_other_records_have_their_own_repeat(self):
        """Other records have their own repeat."""
        other = Activity.objects.create(
            subject="Other", activity_type="task", status="scheduled", **self.common
        )
        _schedule_time_triggers(self.rule, other)
        self.assertEqual(
            sorted(self.pending().values_list("object_id", flat=True)),
            sorted([self.activity.pk, other.pk]),
        )

    def test_a_trigger_that_runs_once_is_scheduled_on_every_match(self):
        """Unchanged: only repeating triggers keep one chain per record."""
        self.set_trigger(repeat_every_value=None)
        _schedule_time_triggers(self.rule, self.activity)
        self.assertEqual(self.pending().count(), 2)

    def test_a_trigger_that_runs_once_adds_no_queries(self):
        """A trigger that runs once adds no queries."""
        self.trigger.repeat_every_value = None
        self.first.time_trigger = self.trigger
        with self.assertNumQueries(0):
            self.assertIsNone(schedule_next_repeat(self.first))

    def test_an_error_while_scheduling_the_next_run_is_logged(self):
        """An error while scheduling the next run is logged."""
        with mock.patch.object(
            methods, "schedule_next_repeat", side_effect=RuntimeError("db")
        ), self.assertLogs("horilla.contrib.workflow.tasks", "ERROR"):
            execution = self.run_execution(self.first)
        self.assertEqual(execution.status, ScheduledWorkflowExecution.STATUS_COMPLETED)
        self.assertEqual(len(self.fake.sent), 1)


class RepeatFormAndPageTests(WorkflowTestCase):
    """The time-trigger modal sets the repeat and the rule page shows it."""

    def setUp(self):
        super().setUp()
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.admin = User.objects.create_superuser(
            username="workflow-admin",
            email="admin@example.com",
            password="x",
            company=self.company,
        )
        self.client.force_login(self.admin)
        self.add_url = reverse(
            "workflow:workflow_time_trigger_add_view", args=[self.rule.pk]
        )

    def post(self, **data):
        """Post the add form with ``data`` over the defaults."""
        values = {
            "rule": self.rule.pk,
            "order": 1,
            "delay_value": 1,
            "delay_unit": "days",
            "delay_direction": "after",
            "trigger_date_field": "rule_trigger_date",
            "action_type": "fake_sms",
            "channel_template_id": self.notification_template.pk,
            "channel_to": "self",
            "channel_also_send_to": "",
        }
        values.update(data)
        return self.client.post(self.add_url, values, HTTP_HX_REQUEST="true")

    def test_the_modal_has_the_repeat_row(self):
        """The modal has the repeat row."""
        response = self.client.get(self.add_url, HTTP_HX_REQUEST="true")
        self.assertContains(response, 'name="repeat_every_value"')
        self.assertContains(response, 'name="repeat_every_unit"')
        self.assertContains(response, "Leave empty to run once.")

    def test_saving_a_repeat(self):
        """Saving a repeat stores it."""
        self.post(repeat_every_value=2, repeat_every_unit="hours")
        trigger = WorkflowTimeTriggerAction.all_objects.get(rule=self.rule)
        self.assertEqual(trigger.repeat_interval(), timedelta(hours=2))

    def test_empty_runs_once(self):
        """An empty repeat runs once."""
        self.post(repeat_every_value="", repeat_every_unit="days")
        trigger = WorkflowTimeTriggerAction.all_objects.get(rule=self.rule)
        self.assertIsNone(trigger.repeat_every_value)

    def test_zero_or_negative_is_refused(self):
        """Zero or a negative value is refused."""
        for value in (0, -1):
            with self.subTest(value=value):
                response = self.post(repeat_every_value=value)
                self.assertContains(response, "Repeat")
                self.assertContains(response, "Every")
                self.assertFalse(
                    WorkflowTimeTriggerAction.all_objects.filter(
                        rule=self.rule
                    ).exists()
                )

    def test_the_edit_modal_shows_the_saved_repeat(self):
        """The edit modal shows the saved repeat."""
        trigger = self.action(
            "fake_sms",
            model=WorkflowTimeTriggerAction,
            delay_value=1,
            delay_unit="days",
            trigger_date_field="rule_trigger_date",
            repeat_every_value=3,
            repeat_every_unit="hours",
        )
        response = self.client.get(
            reverse("workflow:workflow_time_trigger_edit_view", args=[trigger.pk]),
            HTTP_HX_REQUEST="true",
        )
        content = response.content.decode()
        self.assertRegex(content, r'name="repeat_every_value"[^>]*value="3"')
        self.assertRegex(content, r'<option value="hours" selected>')

    def test_the_rule_page_shows_the_repeat(self):
        """The rule page shows the repeat."""
        self.action(
            "fake_sms",
            model=WorkflowTimeTriggerAction,
            delay_value=1,
            delay_unit="days",
            trigger_date_field="rule_trigger_date",
            repeat_every_value=1,
            repeat_every_unit="days",
        )
        response = self.client.get(
            reverse("workflow:workflow_rule_detail_view", args=[self.rule.pk]),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Repeats every 1 Days")


class RulePageActionDetailTests(WorkflowTestCase):
    """The rule page shows what each action does without opening its edit form."""

    def setUp(self):
        super().setUp()
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.admin = User.objects.create_superuser(
            username="workflow-admin",
            email="admin@example.com",
            password="x",
            company=self.company,
        )
        self.client.force_login(self.admin)

    def page(self):
        """The rule page's HTML."""
        response = self.client.get(
            reverse("workflow:workflow_rule_detail_view", args=[self.rule.pk]),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_an_assign_task_action_shows_its_task_fields(self):
        """The title, due date, priority and status of a task show on the page."""
        self.action(
            "assign_task",
            {
                "title": "Follow up with the account",
                "due_basis": "rule_trigger_date",
                "due_in_days": "2",
                "priority": "high",
                "status": "not_started",
            },
        )
        content = self.page()
        self.assertIn("Follow up with the account", content)
        self.assertIn("2 day(s) after Rule Trigger Date", content)
        self.assertIn("High", content)
        self.assertIn("Not Started", content)

    def test_a_notification_action_shows_its_recipient_and_message(self):
        """The recipient and custom message of a notification show on the page."""
        self.action(
            "notification",
            {"to": "self", "custom_message": "Please review this account"},
        )
        content = self.page()
        self.assertIn("Self (User who triggered)", content)
        self.assertIn("Please review this account", content)

    def test_a_time_trigger_shows_when_it_runs(self):
        """A time trigger shows its delay, direction and trigger date."""
        self.action(
            "notification",
            {"to": "self"},
            model=WorkflowTimeTriggerAction,
            delay_value=3,
            delay_unit="days",
            delay_direction="after",
            trigger_date_field="rule_trigger_date",
        )
        self.assertIn("3 Days After Rule Trigger Date", self.page())
