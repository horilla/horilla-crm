"""
Per-user view preferences (step 2 of 2): remove what 0017 copied.

Runs in its own transaction after ``0017_user_view_preferences``, which created
the new tables and copied the data, so the schema changes below never touch a
table written to in the same transaction (PostgreSQL "pending trigger events").

* The ``split_view`` rows of ``DetailFieldVisibility`` are deleted.
* The ``group_by`` rows of the kanban table are deleted, which makes the new
  unique key (model, app, user) safe to apply.
* ``unique_together`` of ``KanbanPreference`` drops ``view_type``, then the
  ``view_type`` column is removed.

Reversing restores the old rows from the new tables.
"""

from django.db import migrations

SPLIT_URL_NAME = "split_view"
GROUP_BY_VIEW_TYPE = "group_by"


def delete_split_view_rows(apps, schema_editor):
    """Delete the split-view rows that 0017 copied to SplitViewFieldVisibility."""
    Detail = apps.get_model("core", "DetailFieldVisibility")
    Detail._base_manager.filter(url_name=SPLIT_URL_NAME).delete()


def restore_split_view_rows(apps, schema_editor):
    """Reverse: write the split-view fields back as DetailFieldVisibility rows."""
    Detail = apps.get_model("core", "DetailFieldVisibility")
    Split = apps.get_model("core", "SplitViewFieldVisibility")
    for row in Split._base_manager.all():
        Detail._base_manager.update_or_create(
            user_id=row.user_id,
            app_label=row.app_label,
            model_name=row.model_name,
            url_name=SPLIT_URL_NAME,
            defaults={"details_fields": row.details_fields},
        )


def delete_group_by_kanban_rows(apps, schema_editor):
    """Delete the group_by rows that 0017 copied to GroupByPreference."""
    Kanban = apps.get_model("core", "KanbanPreference")
    Kanban._base_manager.filter(view_type=GROUP_BY_VIEW_TYPE).delete()


def restore_group_by_kanban_rows(apps, schema_editor):
    """Reverse: write the Group By choices back as kanban-table rows."""
    Kanban = apps.get_model("core", "KanbanPreference")
    GroupBy = apps.get_model("core", "GroupByPreference")
    for row in GroupBy._base_manager.all():
        Kanban._base_manager.update_or_create(
            user_id=row.user_id,
            app_label=row.app_label,
            model_name=row.model_name,
            view_type=GROUP_BY_VIEW_TYPE,
            defaults={"field_name": row.field_name},
        )


class Migration(migrations.Migration):
    """Delete the rows 0017 copied and drop the view_type column from KanbanPreference."""

    dependencies = [
        ("core", "0017_user_view_preferences"),
    ]

    operations = [
        migrations.RunPython(delete_split_view_rows, restore_split_view_rows),
        migrations.RunPython(delete_group_by_kanban_rows, restore_group_by_kanban_rows),
        migrations.AlterUniqueTogether(
            name="kanbanpreference",
            unique_together={("model_name", "app_label", "user")},
        ),
        migrations.RemoveField(
            model_name="kanbanpreference",
            name="view_type",
        ),
    ]
