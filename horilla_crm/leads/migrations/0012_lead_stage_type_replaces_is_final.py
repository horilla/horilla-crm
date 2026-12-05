"""Lead stages and lost reasons.

Part 1 - lead stages: add ``stage_type``, drop ``is_final``, reorder, clean references.

``is_final`` (the Converted stage) is replaced by ``stage_type == "won"``:

1. add ``stage_type`` (open / won / lost);
2. classify existing stages: the final stage (``is_final``) is Converted
   ("won"); a non-final stage with 0% probability is Lost; the rest are Open;
3. order stages: open stages, the Converted stage, Lost stages;
4. remove stored references to the ``is_final`` field (export schedules and
   import history);
5. drop ``is_final``.

Part 2 - lost reasons: add the per-company ``LostReason`` list, the optional
``Lead.lost_reason`` foreign key and the default reasons for existing
companies.

``atomic = False`` keeps the data updates and the column changes in separate
transactions (PostgreSQL refuses to ALTER a table that has pending trigger
events from updates in the same transaction).
"""

import json
import logging

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

logger = logging.getLogger(__name__)

RANK = {"open": 0, "won": 1, "lost": 2}

STAGE_MODELS = {"LeadStatus", "leadstatus"}
BIN_MODELS = {"leads.leadstatus"}
FIELD_NAMES = {"is_final"}  # is_final_col is a computed column and stays


def _drop_pairs(pairs):
    return [
        p for p in pairs if not (isinstance(p, (list, tuple)) and p[-1] in FIELD_NAMES)
    ]


def _manager(Model):
    """Historical models only carry managers marked ``use_in_migrations``."""
    return getattr(Model, "all_objects", Model._default_manager)


def _get_model(apps, app, model):
    try:
        return apps.get_model(app, model)
    except LookupError:
        return None


def _scrub_import_export(apps):
    """The lead stage model is registered for import_data and export_data, so
    its stored field names live in export schedules and import history."""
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
    """Field-level permissions can be set on any model's fields, so a role or
    user may have one on a stage's is_final. Carry it over to stage_type (the
    field that replaces it); drop it if stage_type already has its own rule."""
    Permission = _get_model(apps, "core", "FieldPermission")
    if Permission is None:
        return
    manager = _manager(Permission)
    for row in manager.filter(
        field_name="is_final",
        content_type__app_label="leads",
        content_type__model="leadstatus",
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
    """Deleted stages keep a JSON snapshot taken before this change. Give each
    one a stage_type (final -> won, 0% -> lost, else open, as for live stages)
    and drop is_final, so restoring it brings back the right kind of stage."""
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
        if final:
            stage_type = "won"
        elif no_probability:
            stage_type = "lost"
        else:
            stage_type = "open"
        data["stage_type"] = stage_type
        row.data = json.dumps(data)
        row.save(update_fields=["data"])


def forwards(apps, schema_editor):
    """Clean the stored references to ``is_final`` for lead stages."""
    # Cleaning stored references is best-effort: a problem here is logged but
    # must not stop the schema change.
    for step in (_scrub_field_permissions, _scrub_import_export, _scrub_recycle_bin):
        try:
            step(apps)
        except Exception:
            logger.warning(
                "is_final cleanup step %s failed", step.__name__, exc_info=True
            )


DEFAULT_REASONS = (
    "No response",
    "Not interested",
    "Budget",
    "Chose a competitor",
    "Bad timing",
    "Wrong contact / not a fit",
    "Duplicate or junk",
    "Other",
)


def seed_lost_reasons(apps, schema_editor):
    """Give every existing company the default lost reasons."""
    Company = apps.get_model("core", "Company")
    LostReason = apps.get_model("leads", "LostReason")
    companies = getattr(Company, "all_objects", Company._default_manager)
    reasons = getattr(LostReason, "all_objects", LostReason._default_manager)
    for company in companies.all():
        for name in DEFAULT_REASONS:
            reasons.get_or_create(company=company, name=name)


def classify_and_reorder(apps, schema_editor):
    """Set each lead stage's type from ``is_final``/probability, then reorder."""
    LeadStatus = apps.get_model("leads", "LeadStatus")
    manager = getattr(LeadStatus, "all_objects", LeadStatus._default_manager)

    for company_id in list(manager.values_list("company_id", flat=True).distinct()):
        stages = list(manager.filter(company_id=company_id).order_by("order", "pk"))

        finals = [s for s in stages if s.is_final]
        won = finals[-1] if finals else None  # one Converted stage per company
        for stage in stages:
            if stage is won:
                stage_type = "won"
            elif stage.is_final:
                stage_type = "open"  # surplus final stage
            elif not stage.probability:
                stage_type = "lost"
            else:
                stage_type = "open"
            if stage.stage_type != stage_type:
                stage.stage_type = stage_type
                manager.filter(pk=stage.pk).update(stage_type=stage_type)

        ordered = sorted(stages, key=lambda s: (RANK[s.stage_type], s.order, s.pk))
        for index, stage in enumerate(ordered):  # park, then place (no clashes)
            manager.filter(pk=stage.pk).update(order=100000 + index)
        for order, stage in enumerate(ordered, 1):
            manager.filter(pk=stage.pk).update(order=order)


class Migration(migrations.Migration):
    """Add ``stage_type`` and lost reasons to leads; drop ``is_final``."""

    atomic = False

    dependencies = [
        ("leads", "0011_alter_lead_country_alter_lead_email_and_more"),
        ("core", "0015_alter_exportschedule_day_of_month_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LostReason",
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
                        auto_now_add=True, db_index=True, verbose_name="Created At"
                    ),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="Updated At"),
                ),
                ("name", models.CharField(max_length=100, verbose_name="Lost Reason")),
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
            ],
            options={
                "verbose_name": "Lost Reason",
                "verbose_name_plural": "Lost Reasons",
                "ordering": ["name"],
            },
        ),
        migrations.AddField(
            model_name="lead",
            name="lost_reason",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="leads",
                to="leads.lostreason",
                verbose_name="Lost Reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="lostreason",
            constraint=models.UniqueConstraint(
                fields=("company", "name"), name="unique_lost_reason_per_company"
            ),
        ),
        migrations.AddField(
            model_name="leadstatus",
            name="stage_type",
            field=models.CharField(
                choices=[("open", "Open"), ("won", "Converted"), ("lost", "Lost")],
                db_index=True,
                default="open",
                help_text="Open stages form the funnel; Converted and Lost are where a lead ends.",
                max_length=10,
                verbose_name="Stage Type",
            ),
        ),
        migrations.RunPython(classify_and_reorder, migrations.RunPython.noop),
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RunPython(seed_lost_reasons, migrations.RunPython.noop),
        migrations.RemoveField(model_name="leadstatus", name="is_final"),
    ]
