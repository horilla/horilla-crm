"""
Rename the ExportSchedule table and move its content type (step 3 of 4).

* ``core_exportschedule`` becomes ``mail_exportschedule``, renamed in place so
  every schedule keeps its id and data.
* The ``django_content_type`` row is re-labelled ``core`` -> ``mail`` in place,
  so everything pointing at it keeps working: ``auth_permission`` (and through
  it role, group and user permissions), field permissions and notifications. The permission codenames do not change; only the permission
  string does (``core.view_exportschedule`` -> ``mail.view_exportschedule``).
* Recycle bin rows store the model as plain text (``core.exportschedule``), not
  as a content type, so they are re-pointed to ``mail.exportschedule`` here;
  otherwise restoring a deleted schedule would fail to find the model.

No schedule row is written here, so PostgreSQL has no pending trigger events on
the table being renamed. Reversing renames the table back and re-labels the
content type.
"""

from django.db import migrations

MODEL = "exportschedule"
OLD_LABEL = "core.exportschedule"
NEW_LABEL = "mail.exportschedule"


def _relabel_recycle_bin(apps, schema_editor, old, new):
    """Re-point recycle bin rows from the ``old`` model label to ``new``."""
    recycle_bin = apps.get_model("core", "RecycleBin")
    # _base_manager: the default manager filters by the active company.
    recycle_bin._base_manager.using(schema_editor.connection.alias).filter(
        model_name=old
    ).update(model_name=new)


def move_content_type_to_mail(apps, schema_editor):
    """Re-label the ExportSchedule content type from ``core`` to ``mail``."""
    content_type = apps.get_model("contenttypes", "ContentType")
    db = schema_editor.connection.alias
    old = content_type.objects.using(db).filter(app_label="core", model=MODEL)
    _relabel_recycle_bin(apps, schema_editor, OLD_LABEL, NEW_LABEL)
    if not old.exists():
        # Fresh database: the content types are created after migrating.
        return
    # A mail row can only be an empty one from an earlier post-migrate run;
    # drop it so the existing row, and everything pointing at it, is kept.
    content_type.objects.using(db).filter(app_label="mail", model=MODEL).delete()
    old.update(app_label="mail")


def move_content_type_to_core(apps, schema_editor):
    """Reverse of ``move_content_type_to_mail``."""
    content_type = apps.get_model("contenttypes", "ContentType")
    db = schema_editor.connection.alias
    _relabel_recycle_bin(apps, schema_editor, NEW_LABEL, OLD_LABEL)
    current = content_type.objects.using(db).filter(app_label="mail", model=MODEL)
    if not current.exists():
        return
    content_type.objects.using(db).filter(app_label="core", model=MODEL).delete()
    current.update(app_label="core")


class Migration(migrations.Migration):
    """Rename the table to mail_exportschedule, move its content type and recycle bin rows."""

    dependencies = [
        ("contenttypes", "0002_remove_content_type_name"),
        ("mail", "0012_exportschedule_mail_server_status"),
    ]

    operations = [
        # The state's db_table goes from "core_exportschedule" to the default,
        # "mail_exportschedule".
        migrations.AlterModelTable(name="exportschedule", table=None),
        migrations.RunPython(move_content_type_to_mail, move_content_type_to_core),
    ]
