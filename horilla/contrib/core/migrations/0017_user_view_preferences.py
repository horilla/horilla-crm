"""
Per-user view preferences: one table for each kind of preference (step 1 of 2).

This migration only creates and fills the new structures. The old rows are
removed in ``0018_cleanup_user_view_preferences``, in a separate transaction:
PostgreSQL refuses to alter a table that was just written to in the same
transaction ("pending trigger events").

* Split view fields (``DetailFieldVisibility`` with ``url_name="split_view"``)
  are copied into the new ``SplitViewFieldVisibility`` table.
* Group By choices (``KanbanGroupBy`` with ``view_type="group_by"``) are copied
  into the new ``GroupByPreference`` table.
* ``KanbanGroupBy`` is renamed to ``KanbanPreference`` and gains ``card_fields``.

Nothing is deleted here, so a failure leaves every saved choice in place.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

SPLIT_URL_NAME = "split_view"
GROUP_BY_VIEW_TYPE = "group_by"


def copy_split_view_fields(apps, schema_editor):
    """Copy each user's split-view fields into SplitViewFieldVisibility."""
    Detail = apps.get_model("core", "DetailFieldVisibility")
    Split = apps.get_model("core", "SplitViewFieldVisibility")
    for row in Detail._base_manager.filter(url_name=SPLIT_URL_NAME):
        Split._base_manager.update_or_create(
            user_id=row.user_id,
            app_label=row.app_label,
            model_name=row.model_name,
            defaults={"details_fields": row.details_fields},
        )


def copy_group_by_preferences(apps, schema_editor):
    """Copy each user's Group By choice into GroupByPreference."""
    Kanban = apps.get_model("core", "KanbanPreference")
    GroupBy = apps.get_model("core", "GroupByPreference")
    for row in Kanban._base_manager.filter(view_type=GROUP_BY_VIEW_TYPE):
        GroupBy._base_manager.update_or_create(
            user_id=row.user_id,
            app_label=row.app_label,
            model_name=row.model_name,
            defaults={"field_name": row.field_name},
        )


class Migration(migrations.Migration):
    """Move the per user view settings into their own tables and copy the saved values."""

    dependencies = [
        ("core", "0016_alter_company_auto_fetch_exchange_rate_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # ---- schema: user foreign keys share one related_name -------------
        migrations.AlterField(
            model_name="detailfieldvisibility",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="%(class)s_set",
                to=settings.AUTH_USER_MODEL,
                verbose_name="User",
            ),
        ),
        migrations.AlterField(
            model_name="kanbangroupby",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="%(class)s_set",
                to=settings.AUTH_USER_MODEL,
                verbose_name="User",
            ),
        ),
        migrations.AlterField(
            model_name="listcolumnvisibility",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="%(class)s_set",
                to=settings.AUTH_USER_MODEL,
                verbose_name="User",
            ),
        ),
        # ---- schema: new tables, with their final definitions -------------
        migrations.CreateModel(
            name="SplitViewFieldVisibility",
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
                ("model_name", models.CharField(max_length=100)),
                ("app_label", models.CharField(max_length=100)),
                ("details_fields", models.JSONField(default=list)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="%(class)s_set",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="User",
                    ),
                ),
            ],
            options={
                "unique_together": {("user", "app_label", "model_name")},
            },
            managers=[
                ("all_objects", models.Manager()),
            ],
        ),
        migrations.CreateModel(
            name="GroupByPreference",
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
                ("model_name", models.CharField(max_length=100)),
                ("app_label", models.CharField(max_length=100)),
                (
                    "field_name",
                    models.CharField(
                        help_text=(
                            "Field used for grouping (ChoiceField or ForeignKey); "
                            "sub-group fields follow it, comma-separated, in order."
                        ),
                        max_length=100,
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="%(class)s_set",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="User",
                    ),
                ),
            ],
            options={
                "unique_together": {("model_name", "app_label", "user")},
            },
            managers=[
                ("all_objects", models.Manager()),
            ],
        ),
        # ---- schema: KanbanGroupBy becomes KanbanPreference ---------------
        migrations.RenameModel(
            old_name="KanbanGroupBy",
            new_name="KanbanPreference",
        ),
        migrations.AddField(
            model_name="kanbanpreference",
            name="card_fields",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AlterField(
            model_name="kanbanpreference",
            name="model_name",
            field=models.CharField(max_length=100),
        ),
        migrations.AlterField(
            model_name="kanbanpreference",
            name="field_name",
            field=models.CharField(
                blank=True,
                default="",
                help_text=(
                    "Name of the field that can be used for grouping "
                    "(ChoiceField or ForeignKey)."
                ),
                max_length=100,
            ),
        ),
        # ---- data: copy only; the old rows stay until 0018 ----------------
        # Reversing does nothing here: 0018 restores the old rows when it is
        # reversed, and then this migration only drops the empty new tables.
        migrations.RunPython(copy_split_view_fields, migrations.RunPython.noop),
        migrations.RunPython(copy_group_by_preferences, migrations.RunPython.noop),
    ]
