"""
ExportSchedule delivery columns (step 2 of 4).

Adds the mail server a schedule is sent through and the outcome of its last
run. The columns are nullable (or have a default) so existing rows stay valid;
``0014`` fills ``mail_server`` for them.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Add the mail_server, last_status, last_error and last_attempt columns to ExportSchedule."""

    dependencies = [
        ("mail", "0011_exportschedule"),
    ]

    operations = [
        migrations.AddField(
            model_name="exportschedule",
            name="last_attempt",
            field=models.DateField(
                blank=True, null=True, verbose_name="Last Attempted On"
            ),
        ),
        migrations.AddField(
            model_name="exportschedule",
            name="last_error",
            field=models.TextField(blank=True, default="", verbose_name="Last Error"),
        ),
        migrations.AddField(
            model_name="exportschedule",
            name="last_status",
            field=models.CharField(
                blank=True,
                choices=[("success", "Success"), ("failed", "Failed")],
                max_length=10,
                null=True,
                verbose_name="Last Status",
            ),
        ),
        migrations.AddField(
            model_name="exportschedule",
            name="mail_server",
            field=models.ForeignKey(
                blank=True,
                help_text="Outgoing mail server used to email the exported file.",
                limit_choices_to={"mail_channel": "outgoing"},
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="export_schedules",
                to="mail.horillamailconfiguration",
                verbose_name="Mail Server",
            ),
        ),
    ]
