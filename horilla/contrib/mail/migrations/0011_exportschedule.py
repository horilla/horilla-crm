"""
Move ExportSchedule from the core app to the mail app (step 1 of 4).

Mail's migration state learns the model exactly as it is in the public
``core`` history (through ``core.0016``), still pointing at the existing
``core_exportschedule`` table. No database operation runs here, so no data is
touched. The steps that follow:

* ``0012`` adds the delivery columns (mail server, last status, ...);
* ``0013`` renames the table to ``mail_exportschedule`` and moves the content
  type and permissions;
* ``0014`` gives existing schedules a default mail server;
* ``core.0019`` removes the model from core's state.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Add ExportSchedule to mail's migration state on the existing core_exportschedule table."""

    dependencies = [
        ("core", "0016_alter_company_auto_fetch_exchange_rate_and_more"),
        ("mail", "0010_alter_horillamailconfiguration_display_name_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="ExportSchedule",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        (
                            "is_active",
                            models.BooleanField(
                                db_index=True, default=True, verbose_name="Is Active"
                            ),
                        ),
                        (
                            "additional_info",
                            models.JSONField(
                                blank=True, null=True, verbose_name="Additional Info"
                            ),
                        ),
                        (
                            "created_at",
                            models.DateTimeField(
                                auto_now_add=True,
                                db_index=True,
                                verbose_name="Created At",
                            ),
                        ),
                        (
                            "updated_at",
                            models.DateTimeField(
                                auto_now=True, verbose_name="Updated At"
                            ),
                        ),
                        (
                            "modules",
                            models.JSONField(
                                help_text="List of model names, e.g. ['Employee', 'Department']",
                                verbose_name="Modules",
                            ),
                        ),
                        (
                            "export_format",
                            models.CharField(
                                choices=[
                                    ("csv", "CSV"),
                                    ("xlsx", "Excel"),
                                    ("pdf", "PDF"),
                                ],
                                max_length=5,
                                verbose_name="Export Format",
                            ),
                        ),
                        (
                            "frequency",
                            models.CharField(
                                choices=[
                                    ("daily", "Daily"),
                                    ("weekly", "Weekly"),
                                    ("monthly", "Monthly"),
                                    ("yearly", "Yearly"),
                                ],
                                max_length=10,
                                verbose_name="Frequency",
                            ),
                        ),
                        (
                            "day_of_month",
                            models.PositiveSmallIntegerField(
                                blank=True,
                                help_text="1-31 for monthly",
                                null=True,
                                verbose_name="Day of Month",
                            ),
                        ),
                        (
                            "weekday",
                            models.CharField(
                                blank=True,
                                choices=[
                                    ("sun", "Sunday"),
                                    ("mon", "Monday"),
                                    ("tue", "Tuesday"),
                                    ("wed", "Wednesday"),
                                    ("thu", "Thursday"),
                                    ("fri", "Friday"),
                                    ("sat", "Saturday"),
                                ],
                                max_length=9,
                                null=True,
                                verbose_name="Day of Week",
                            ),
                        ),
                        (
                            "start_date",
                            models.DateField(
                                blank=True, null=True, verbose_name="Start Date"
                            ),
                        ),
                        (
                            "end_date",
                            models.DateField(
                                blank=True, null=True, verbose_name="End Date"
                            ),
                        ),
                        (
                            "yearly_day_of_month",
                            models.PositiveSmallIntegerField(
                                blank=True, null=True, verbose_name="Day of Month"
                            ),
                        ),
                        (
                            "yearly_month",
                            models.PositiveSmallIntegerField(
                                blank=True,
                                choices=[(i, i) for i in range(1, 13)],
                                null=True,
                                verbose_name="Month",
                            ),
                        ),
                        (
                            "last_run",
                            models.DateField(
                                blank=True,
                                null=True,
                                verbose_name="Last Executed On",
                            ),
                        ),
                        (
                            "company",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.CASCADE,
                                to="core.company",
                                verbose_name="Company",
                            ),
                        ),
                        (
                            "created_by",
                            models.ForeignKey(
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="%(class)s_created",
                                to=settings.AUTH_USER_MODEL,
                                verbose_name="Created By",
                            ),
                        ),
                        (
                            "updated_by",
                            models.ForeignKey(
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="%(class)s_updated",
                                to=settings.AUTH_USER_MODEL,
                                verbose_name="Updated By",
                            ),
                        ),
                        (
                            "user",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="export_schedules",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "fields",
                            models.JSONField(
                                blank=True,
                                default=dict,
                                help_text="Dict of {model_name: [field_name, ...]}. Empty/missing entries export all exportable fields for that model.",
                                verbose_name="Fields",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Export Schedule",
                        "verbose_name_plural": "Export Schedules",
                        "db_table": "core_exportschedule",
                    },
                ),
            ],
        ),
    ]
