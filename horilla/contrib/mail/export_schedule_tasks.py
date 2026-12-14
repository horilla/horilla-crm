"""Celery tasks for scheduled exports.

- Process due schedules (daily, weekly, monthly, yearly)
- Generate the export files and email them through the schedule's mail server
- Record failures and clean up expired schedules

Task names use the ``horilla.contrib.mail.tasks`` prefix. Registered with
Celery because ``tasks.py`` imports this module.
"""

# Standard library imports
import io
import logging
import zipfile
from datetime import timedelta

# Third-party imports
from celery import shared_task

# Third-party imports (Django)
from django.core.mail import get_connection

# First party imports (Horilla)
from horilla.contrib.utils.middlewares import _thread_local
from horilla.db import models
from horilla.utils import timezone
from horilla.utils.translation import gettext as _

# Local imports
from .export_schedule_provider import generate_export_files, get_content_type
from .export_schedule_utils import ExportMailError, resolve_export_mail_server
from .models import ExportSchedule

logger = logging.getLogger(__name__)


@shared_task(name="horilla.contrib.mail.tasks.process_scheduled_exports")
def process_scheduled_exports():
    """
    Main task to process all due scheduled exports.
    This should be run periodically (e.g., every hour or every 15 minutes).
    """
    now = timezone.now()
    current_date = now.date()
    current_weekday = now.strftime("%A").lower()

    logger.info("=== process_scheduled_exports running at %s ===", now)
    logger.info("Current: date=%s, weekday=%s", current_date, current_weekday)

    # Get all active schedules
    schedules = ExportSchedule.objects.filter(start_date__lte=current_date).filter(
        models.Q(end_date__isnull=True) | models.Q(end_date__gte=current_date)
    )

    logger.info("Found %s active schedules", schedules.count())

    for schedule in schedules:
        try:
            logger.info(
                "Checking schedule %s: frequency=%s, last_run=%s",
                schedule.id,
                schedule.frequency,
                schedule.last_run,
            )
            if (
                schedule.last_status == "failed"
                and schedule.last_attempt == current_date
            ):
                # Already tried today and failed: retry on the next due day, or
                # right away once the schedule is edited (which clears this).
                logger.info("✗ Schedule %s failed today, not retrying", schedule.id)
            elif should_run_schedule(schedule, current_date, current_weekday):
                logger.info(
                    "✓ Schedule %s should run - triggering execute_scheduled_export",
                    schedule.id,
                )
                execute_scheduled_export.delay(schedule.id)
            else:
                logger.info("✗ Schedule %s should NOT run yet", schedule.id)
        except Exception as e:
            logger.error("Error checking schedule %s: %s", schedule.id, e)
            logger.exception(e)

    return f"Processed {schedules.count()} schedules"


def should_run_schedule(schedule, current_date, current_weekday):
    """
    Determine if a schedule should run based on frequency and last_run date.
    Ensures the schedule only runs once per frequency period.
    """
    last_run = schedule.last_run

    if last_run is None:
        logger.info("Schedule has never run before")
        return check_frequency_match(schedule, current_date, current_weekday)

    days_since_last_run = (current_date - last_run).days
    logger.info("Days since last run: %s", days_since_last_run)

    if schedule.frequency == "daily":
        should_run = days_since_last_run >= 1
        logger.info(
            "  Daily schedule: days_since_last_run=%s, should_run=%s",
            days_since_last_run,
            should_run,
        )
        return should_run and check_frequency_match(
            schedule, current_date, current_weekday
        )

    if schedule.frequency == "weekly":
        should_run = days_since_last_run >= 7 and current_weekday == schedule.weekday
        logger.info(
            "  Weekly schedule: days_since_last_run=%s, weekday_match=%s, should_run=%s",
            days_since_last_run,
            current_weekday == schedule.weekday,
            should_run,
        )
        return should_run

    if schedule.frequency == "monthly":
        month_changed = current_date.year > last_run.year or (
            current_date.year == last_run.year and current_date.month > last_run.month
        )
        day_matches = current_date.day == schedule.day_of_month
        should_run = month_changed and day_matches
        logger.info(
            "  Monthly schedule: month_changed=%s, day_matches=%s, should_run=%s",
            month_changed,
            day_matches,
            should_run,
        )
        return should_run

    if schedule.frequency == "yearly":
        year_changed = current_date.year > last_run.year
        date_matches = (
            current_date.day == schedule.yearly_day_of_month
            and current_date.month == schedule.yearly_month
        )
        should_run = year_changed and date_matches
        logger.info(
            "  Yearly schedule: year_changed=%s, date_matches=%s, should_run=%s",
            year_changed,
            date_matches,
            should_run,
        )
        return should_run

    logger.info("  ✗ Unknown frequency: %s", schedule.frequency)
    return False


def check_frequency_match(schedule, current_date, current_weekday):
    """
    Check if the current date matches the schedule's frequency requirements.
    Used for first-time runs.
    """
    if schedule.frequency == "daily":
        logger.info("  ✓ Daily schedule - will run")
        return True

    if schedule.frequency == "weekly":
        match = current_weekday == schedule.weekday
        logger.info(
            "  Weekly: current=%s, required=%s, match=%s",
            current_weekday,
            schedule.weekday,
            match,
        )
        return match

    if schedule.frequency == "monthly":
        match = current_date.day == schedule.day_of_month
        logger.info(
            "  Monthly: current_day=%s, required=%s, match=%s",
            current_date.day,
            schedule.day_of_month,
            match,
        )
        return match

    if schedule.frequency == "yearly":
        match = (
            current_date.day == schedule.yearly_day_of_month
            and current_date.month == schedule.yearly_month
        )
        logger.info(
            "  Yearly: current=%s/%s, required=%s/%s, match=%s",
            current_date.month,
            current_date.day,
            schedule.yearly_month,
            schedule.yearly_day_of_month,
            match,
        )
        return match

    return False


@shared_task(name="horilla.contrib.mail.tasks.execute_scheduled_export")
def execute_scheduled_export(schedule_id):
    """
    Execute a specific scheduled export and send via email.
    Updates the last_run timestamp after successful execution.
    """
    logger.info(
        "=== Starting execute_scheduled_export for schedule_id: %s ===",
        schedule_id,
    )

    try:
        schedule = ExportSchedule.objects.get(id=schedule_id)
        logger.info(
            "Found schedule: user=%s, company=%s, modules=%s",
            schedule.user.email,
            schedule.company,
            schedule.modules,
        )
    except ExportSchedule.DoesNotExist:
        logger.error("ExportSchedule %s not found", schedule_id)
        return

    if not schedule.user.has_perm("core.can_view_horilla_export"):
        logger.warning(
            "Skipping schedule %s: user %s no longer has export permission",
            schedule_id,
            schedule.user.email,
        )
        return

    try:
        logger.info("Generating export files for %s modules", len(schedule.modules))
        export_files = generate_export_files(
            schedule.modules,
            schedule.export_format,
            user=schedule.user,
            fields_by_model=schedule.fields,
        )

        if not export_files:
            logger.error("No files generated for schedule %s", schedule_id)
            return

        logger.info("Generated %s export files", len(export_files))

        logger.info("Sending email to %s", schedule.user.email)
        send_export_email(
            user=schedule.user,
            export_format=schedule.export_format,
            export_files=export_files,
            modules=schedule.modules,
            company=schedule.company,
            mail_server=schedule.mail_server,
        )

        today = timezone.now().date()
        schedule.last_run = today
        schedule.last_attempt = today
        schedule.last_status = "success"
        schedule.last_error = ""
        schedule.save(
            update_fields=["last_run", "last_attempt", "last_status", "last_error"]
        )
        logger.info("Updated last_run to %s", schedule.last_run)

        logger.info("=== Successfully executed schedule %s ===", schedule_id)

    except Exception as e:
        logger.error("=== Error executing schedule %s: %s ===", schedule_id, e)
        logger.exception(e)
        record_export_failure(schedule, e)


def record_export_failure(schedule, error):
    """
    Remember that a scheduled export failed and tell its owner.

    ``last_run`` is left alone so the schedule is not counted as done, and
    ``last_attempt`` stops it from being retried again today.
    """
    message = str(error) or error.__class__.__name__
    try:
        schedule.last_status = "failed"
        schedule.last_error = message
        schedule.last_attempt = timezone.now().date()
        schedule.save(update_fields=["last_status", "last_error", "last_attempt"])

        from horilla.contrib.notifications.methods import create_notification

        create_notification(
            user=schedule.user,
            message=_("Scheduled export failed: {}").format(message),
            instance=schedule,
        )
    except Exception as exc:  # never let bookkeeping hide the original error
        logger.error("Could not record failure of schedule %s: %s", schedule.pk, exc)


def send_export_email(
    user, export_format, export_files, modules, company=None, mail_server=None
):
    """
    Send email with export files attached using HorillaDefaultMailBackend.

    The mail goes through ``mail_server`` (the one saved on the schedule) when
    it is still usable, otherwise the company's default server. With no usable
    server the export fails with ``ExportMailError``: the backend would
    otherwise fall back to localhost and drop the mail without a trace.
    """
    logger.info("Starting email send for user: %s, company: %s", user.email, company)

    server = resolve_export_mail_server(company, preferred=mail_server)
    if server is None:
        raise ExportMailError(
            _(
                "No outgoing mail server is available. Open the schedule and "
                "select a mail server."
            )
        )
    logger.info(
        "Sending through mail server %s (%s)",
        server.pk,
        "saved on the schedule" if server == mail_server else "default for company",
    )

    subject = _("Scheduled Export - {}").format(
        timezone.now().strftime("%Y-%m-%d %H:%M")
    )

    module_names = ", ".join(modules)

    body = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
    </head>
    <body style="font-family: Arial, sans-serif; background-color: #f4f4f4; margin: 0; padding: 20px;">
        <div style="max-width: 650px; margin: auto; background: white; border-radius: 12px; padding: 35px; box-shadow: 0 4px 12px rgba(0,0,0,0.08);">

            <!-- Header -->
            <h2 style="color: #000000; text-align: center; font-size: 24px; margin-bottom: 25px;">
                Scheduled Export Completed
            </h2>

            <!-- Intro -->
            <p style="font-size: 14px; color: #333; line-height: 1.6;">
                Hi {user},
            </p>

            <p style="font-size: 14px; color: #333; line-height: 1.6;">
                Your scheduled export has been completed successfully. The exported data is now ready and attached to this email.
            </p>

            <!-- Info Box -->
            <div style="margin: 20px 0; padding: 15px; background: #fdf2f1; border-left: 4px solid #e54f38; border-radius: 6px;">
                <p style="margin: 6px 0; font-size: 14px; color: #333;">
                    📊 <strong>Export Details:</strong>
                </p>
                <p style="margin: 6px 0; font-size: 14px; color: #333;">
                    • <strong>Modules:</strong> {module_names}
                </p>
                <p style="margin: 6px 0; font-size: 14px; color: #333;">
                    • <strong>Format:</strong> {export_format.upper()}
                </p>
                <p style="margin: 6px 0; font-size: 14px; color: #333;">
                    • <strong>Generated:</strong> {timezone.now().strftime("%B %d, %Y at %I:%M %p")}
                </p>
            </div>

            <p style="font-size: 14px; color: #333; line-height: 1.6;">
                Please find the exported file(s) attached to this email. You can download and use them as needed.
            </p>

            <!-- Footer -->
            <hr style="margin: 30px 0; border: none; border-top: 1px solid #eee;">

            <p style="font-size: 12px; color: #888; text-align: center; line-height: 1.5;">
                This is an automated message from <strong>{company}</strong>.<br>
                If you did not schedule this export, please contact your administrator.
            </p>
        </div>
    </body>
    </html>
    """

    try:
        from django.core.mail import EmailMultiAlternatives

        _thread_local.from_mail_id = server.pk
        connection = get_connection(
            backend="horilla.contrib.mail.backends.HorillaDefaultMailBackend",
            fail_silently=False,
        )

        email = EmailMultiAlternatives(
            subject=subject, body="", to=[user.email], connection=connection
        )
        email.attach_alternative(body, "text/html")

        # Attach files
        if len(export_files) == 1:
            filename, file_data = export_files[0]
            email.attach(
                filename, file_data.getvalue(), get_content_type(export_format)
            )
        else:
            zip_buffer = io.BytesIO()
            with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
                for filename, file_data in export_files:
                    zip_file.writestr(filename, file_data.getvalue())

            zip_buffer.seek(0)
            zip_filename = (
                f"export_{export_format}_{timezone.now().strftime('%Y%m%d_%H%M%S')}.zip"
            )
            email.attach(zip_filename, zip_buffer.getvalue(), "application/zip")

        if not email.send(fail_silently=False):
            raise ExportMailError(
                _("The mail server did not accept the email ({}).").format(server)
            )
        logger.info("Export email sent successfully to %s", user.email)

    except Exception as e:
        logger.error("Failed to send export email to %s: %s", user.email, e)
        logger.exception(e)
        raise
    finally:
        # Clean up thread local
        for attr in ("request", "from_mail_id"):
            if hasattr(_thread_local, attr):
                delattr(_thread_local, attr)


@shared_task(name="horilla.contrib.mail.tasks.cleanup_old_schedules")
def cleanup_old_schedules():
    """
    Cleanup task to remove expired schedules.
    Run this daily to keep the database clean.
    """
    cutoff_date = timezone.now().date() - timedelta(days=30)

    deleted_count = ExportSchedule.objects.filter(end_date__lt=cutoff_date).delete()[0]

    logger.info("Cleaned up %s expired schedules", deleted_count)
    return f"Deleted {deleted_count} expired schedules"
