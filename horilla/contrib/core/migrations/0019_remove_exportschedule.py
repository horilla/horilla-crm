"""
Remove ExportSchedule from core's migration state.

The model now belongs to the mail app (``mail.0011`` to ``mail.0014``), which
also renamed the table, so no database operation runs here: dropping the table
would delete every schedule.

Core does not depend on the mail app. The ordering (mail moves the data and
permissions first, then core forgets the model) comes from ``run_before`` on
``mail.0014_populate_exportschedule_mail_server``, which only applies when mail
is installed. Without mail this just removes the model from core's state.
"""

from django.db import migrations


class Migration(migrations.Migration):
    """Forget ExportSchedule in core's migration state only; the mail app owns the table."""

    dependencies = [
        ("core", "0018_cleanup_user_view_preferences"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.DeleteModel(name="ExportSchedule"),
            ],
        ),
    ]
