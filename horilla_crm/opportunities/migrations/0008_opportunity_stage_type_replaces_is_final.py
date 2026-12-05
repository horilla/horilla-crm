"""Opportunity stages: fold ``is_final`` into ``stage_type``, drop it, reorder.

* the final stage becomes Closed Won; any other stage that was only typed
  "won" (e.g. a custom 100% stage) becomes Open, so each company keeps exactly
  one Closed Won stage, as before;
* a non-final stage with 0% probability becomes Closed Lost; other stages keep
  their type;
* stage order becomes: open stages, Closed Won, Closed Lost;
* stored references to ``is_final`` are cleaned up: field permissions move to
  ``stage_type``, export schedules select ``stage_type`` instead, import
  history drops the field, and recycle-bin snapshots of deleted stages get a
  ``stage_type``;
* ``is_final`` is dropped.

``atomic = False`` keeps the data updates and the column drop in separate
transactions (needed on PostgreSQL).
"""

import json
import logging

from django.db import migrations

logger = logging.getLogger(__name__)

RANK = {"open": 0, "won": 1, "lost": 2}

STAGE_MODELS = {"OpportunityStage", "opportunitystage"}
BIN_MODELS = {"opportunities.opportunitystage"}
FIELD_NAMES = {"is_final"}  # is_final_col is a computed column and stays


def _manager(Model):
    """Historical models only carry managers marked ``use_in_migrations``."""
    return getattr(Model, "all_objects", Model._default_manager)


def _get_model(apps, app, model):
    try:
        return apps.get_model(app, model)
    except LookupError:
        return None


def _scrub_import_export(apps):
    """The stage model is registered for import_data and export_data, so its
    stored field names live in export schedules and import history."""
    Export = _get_model(apps, "core", "ExportSchedule")
    if Export is not None:
        for row in _manager(Export).all():
            fields = row.fields if isinstance(row.fields, dict) else {}
            changed = False
            for model in STAGE_MODELS & set(fields):
                # is_final is replaced by stage_type: keep the column selected
                # (in the same position) instead of silently unchecking it.
                kept = []
                for f in fields[model]:
                    if f in FIELD_NAMES:
                        f = "stage_type"
                    if f not in kept:
                        kept.append(f)
                if kept != fields[model]:
                    fields[model], changed = kept, True
            if changed:
                row.fields = fields
                row.save(update_fields=["fields"])
    History = _get_model(apps, "core", "ImportHistory")
    if History is not None:
        for row in _manager(History).filter(module_name__in=STAGE_MODELS):
            match = [f for f in (row.match_fields or []) if f not in FIELD_NAMES]
            mappings = {
                k: v
                for k, v in (row.field_mappings or {}).items()
                if k not in FIELD_NAMES
            }
            if match != row.match_fields or mappings != row.field_mappings:
                row.match_fields, row.field_mappings = match, mappings
                row.save(update_fields=["match_fields", "field_mappings"])


def _scrub_field_permissions(apps):
    """Carry a field permission on a stage's is_final over to stage_type (the
    field that replaces it); drop it if stage_type already has its own rule."""
    Permission = _get_model(apps, "core", "FieldPermission")
    if Permission is None:
        return
    manager = _manager(Permission)
    for row in manager.filter(
        field_name="is_final",
        content_type__app_label="opportunities",
        content_type__model="opportunitystage",
    ):
        clash = manager.filter(
            user_id=row.user_id,
            role_id=row.role_id,
            content_type_id=row.content_type_id,
            field_name="stage_type",
        ).exists()
        if clash:
            row.delete()
        else:
            row.field_name = "stage_type"
            row.save(update_fields=["field_name"])


def _scrub_recycle_bin(apps):
    """Deleted stages keep a JSON snapshot taken before this change. Fold its
    is_final into stage_type so restoring it brings back the right stage.
    stage_type was stored independently of is_final, so an explicit Lost
    stays Lost even when the stage was final."""
    Bin = _get_model(apps, "core", "RecycleBin")
    if Bin is None:
        return
    for row in _manager(Bin).filter(model_name__in=BIN_MODELS):
        try:
            data = json.loads(row.data)
        except ValueError:
            continue
        final = bool(data.pop("is_final", False))
        try:
            no_probability = not float(data.get("probability") or 0)
        except (TypeError, ValueError):
            no_probability = False
        current = data.get("stage_type")
        if current == "lost":
            stage_type = "lost"
        elif final:
            stage_type = "won"
        elif no_probability:
            stage_type = "lost"
        elif current in (None, "won"):
            stage_type = "open"
        else:
            stage_type = current
        data["stage_type"] = stage_type
        row.data = json.dumps(data)
        row.save(update_fields=["data"])


def clean_references(apps, schema_editor):
    """Clean the stored references to ``is_final`` for opportunity stages."""
    # Cleaning stored references is best-effort: a problem here is logged but
    # must not stop the schema change.
    for step in (_scrub_field_permissions, _scrub_import_export, _scrub_recycle_bin):
        try:
            step(apps)
        except Exception:
            logger.warning(
                "is_final cleanup step %s failed", step.__name__, exc_info=True
            )


def classify_and_reorder(apps, schema_editor):
    """Set each opportunity stage's type from ``is_final``/probability, then reorder."""
    OpportunityStage = apps.get_model("opportunities", "OpportunityStage")
    manager = getattr(
        OpportunityStage, "all_objects", OpportunityStage._default_manager
    )

    for company_id in list(manager.values_list("company_id", flat=True).distinct()):
        stages = list(manager.filter(company_id=company_id).order_by("order", "pk"))

        # A final stage explicitly typed Lost stays Lost (stage_type was
        # stored independently of is_final).
        finals = [s for s in stages if s.is_final and s.stage_type != "lost"]
        typed_won = [s for s in stages if s.stage_type == "won"]
        won = finals[-1] if finals else (typed_won[-1] if typed_won else None)
        for stage in stages:
            if stage is won:
                stage_type = "won"
            elif not stage.probability:
                stage_type = "lost"
            elif stage.stage_type == "won":
                stage_type = "open"
            else:
                stage_type = stage.stage_type
            if stage.stage_type != stage_type:
                stage.stage_type = stage_type
                manager.filter(pk=stage.pk).update(stage_type=stage_type)

        ordered = sorted(
            stages, key=lambda s: (RANK.get(s.stage_type, 0), s.order, s.pk)
        )
        # (company, order) is unique: park everything first, then place it.
        for index, stage in enumerate(ordered):
            manager.filter(pk=stage.pk).update(order=100000 + index)
        for order, stage in enumerate(ordered, 1):
            manager.filter(pk=stage.pk).update(order=order)


class Migration(migrations.Migration):
    """Fold ``is_final`` into ``stage_type`` for opportunity stages."""

    atomic = False

    dependencies = [
        ("opportunities", "0007_team_selling_access"),
        ("core", "0015_alter_exportschedule_day_of_month_and_more"),
    ]

    operations = [
        migrations.RunPython(classify_and_reorder, migrations.RunPython.noop),
        migrations.RunPython(clean_references, migrations.RunPython.noop),
        migrations.RemoveField(model_name="opportunitystage", name="is_final"),
    ]
