"""Models for reports and folders used by `horilla.contrib.reports`.

Includes `Report` and `ReportFolder` models with helper properties
for presentation and serialization used by the reports UI.
"""

# Standard library imports
import json
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

# Third-party imports (Django)
from django.apps import apps
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db.models import (
    BooleanField,
    DateField,
    DateTimeField,
    DecimalField,
    FloatField,
    ForeignKey,
    IntegerField,
    TextField,
)
from django.db.models.fields.json import KT
from django.db.models.functions import Cast
from django.utils.functional import lazy

from horilla.contrib.core.models import HorillaContentType, HorillaCoreModel
from horilla.contrib.reports.utils import (
    _virtual_fields_for,
    get_report_related_fields,
    register_virtual_field,
    resolve_report_field,
)
from horilla.contrib.utils.methods import format_date_pattern, render_template

# First party imports (Horilla)
from horilla.db import models, transaction
from horilla.registry.feature import register_model_for_feature
from horilla.registry.limiters import limit_content_types
from horilla.registry.permission_registry import permission_exempt_model
from horilla.urls import reverse_lazy
from horilla.utils.translation import gettext_lazy as _

logger = logging.getLogger(__name__)


def _title_lazy_eval(template, *parts):
    return template.format(*parts).title()


_title_lazy = lazy(_title_lazy_eval, str)


@permission_exempt_model
class ReportFolder(HorillaCoreModel):
    """Model representing a folder for organizing reports."""

    name = models.CharField(max_length=200, verbose_name=_("Folder Name"))
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        verbose_name=_("Folder"),
    )
    favourited_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="favourite_report_folders",
        blank=True,
        verbose_name=_("Favourited By"),
    )
    report_folder_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="report_folders",
        verbose_name=_("Folder Owner"),
    )

    OWNER_FIELDS = ["report_folder_owner"]

    class Meta:
        """Meta options for ReportFolder."""

        verbose_name = _("Report Folder")
        verbose_name_plural = _("Report Folders")

    def __str__(self):
        """Return the folder name as its string representation."""
        return str(self.name)

    def get_item_type(self):
        """Return a short label describing the item type (Folder)."""
        return _("Folder")

    def get_detail_view_url(self):
        """
        This method to get detail view url
        """
        return reverse_lazy("reports:report_folder_detail", kwargs={"pk": self.pk})

    def _row_actions(self, move):
        """The row actions of the folder; ``move`` offers the Move button."""
        return render_template(
            path="reports/object_actions.html",
            context={
                "instance": self,
                "kind": "folder",
                "owner": self.report_folder_owner,
                "move": move,
            },
        )

    def actions(self):
        """Row actions in the folder lists (no Move button)."""
        return self._row_actions(move=False)

    def actions_detail(self):
        """Row actions on the page of a folder (with the Move button)."""
        return self._row_actions(move=True)


class Report(HorillaCoreModel):
    """Model to represent a report in the system."""

    CHART_TYPES = [
        ("column", _("Column Chart")),
        ("line", _("Line Chart")),
        ("pie", _("Pie Chart")),
        ("funnel", _("Funnel")),
        ("bar", _("Bar Chart")),
        ("donut", _("Donut")),
        ("stacked_vertical", _("Stacked Vertical Chart")),
        ("stacked_horizontal", _("Stacked Horizontal Chart")),
        ("scatter", _("Scatter Chart")),
        ("treemap", _("Treemap")),
        ("area", _("Area Chart")),
        ("heatmap", _("Heatmap")),
        ("sankey", _("Sankey")),
        ("radar", _("Radar Chart")),
    ]
    report_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reports",
        verbose_name=_("Report Owner"),
    )

    name = models.CharField(max_length=200, verbose_name=_("Report Name"))
    module = models.ForeignKey(
        HorillaContentType,
        on_delete=models.CASCADE,
        verbose_name=_("Module"),
        limit_choices_to=limit_content_types("report_models"),
    )
    folder = models.ForeignKey(
        ReportFolder,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name=_("Folder"),
    )

    selected_columns = models.TextField(blank=True)
    row_groups = models.TextField(blank=True)
    column_groups = models.TextField(blank=True)
    aggregate_columns = models.TextField(blank=True)
    filters = models.TextField(blank=True)

    chart_type = models.CharField(max_length=20, choices=CHART_TYPES, default="bar")
    chart_field = models.CharField(
        max_length=200, blank=True, null=True, verbose_name=_("Chart Field")
    )
    chart_field_stacked = models.CharField(
        max_length=200, blank=True, null=True, verbose_name=_("Secondary Field")
    )
    chart_value_field = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        verbose_name=_("Value Field (Y-axis)"),
    )
    chart_limit = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Show Largest Groups"),
        help_text=_(
            "Keep only the largest groups of the first row group, ranked by the "
            "first aggregate column (record count when there is none). The chart, "
            "pivot and details all show only these groups; empty shows all."
        ),
    )

    favourited_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="favourite_reports",
        blank=True,
        verbose_name=_("Favourited By"),
    )
    shared_with = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="shared_reports"
    )

    OWNER_FIELDS = ["report_owner"]

    class Meta:
        """Meta options for Report."""

        verbose_name = _("Report")
        verbose_name_plural = _("Reports")

    def __str__(self):
        """Return the report name as its string representation."""
        return str(self.name)

    def get_item_type(self):
        """Return a short label describing the item type (Report)."""
        return _("Report")

    @property
    def model_class(self):
        """Get the actual model class from ContentType"""
        return self.module.model_class()

    @property
    def module_verbose_name(self):
        """Return the verbose name of the module's model"""
        model = self.model_class
        return model._meta.verbose_name

    @property
    def selected_columns_list(self):
        """Get selected columns as list"""
        if self.selected_columns:
            return [
                col.strip() for col in self.selected_columns.split(",") if col.strip()
            ]
        return []

    @property
    def row_groups_list(self):
        """Get row groups as list"""
        if self.row_groups:
            return [
                group.strip() for group in self.row_groups.split(",") if group.strip()
            ]
        return []

    @property
    def column_groups_list(self):
        """Get column groups as list"""
        if self.column_groups:
            return [
                group.strip()
                for group in self.column_groups.split(",")
                if group.strip()
            ]
        return []

    @property
    def aggregate_columns_dict(self):
        """Get aggregate columns as a list of dictionaries with validated structure"""
        if not self.aggregate_columns:
            return []

        try:
            data = json.loads(self.aggregate_columns)
            # Convert single dict to list for backward compatibility
            if isinstance(data, dict):
                data = [data]
            elif not isinstance(data, list):
                return []

            # Validate each item has 'field' and 'aggfunc' keys
            validated_data = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                # Ensure 'field' and 'aggfunc' exist, provide defaults if missing
                if "field" not in item or not item["field"]:
                    continue  # Skip invalid entries
                item.setdefault(
                    "aggfunc", "sum"
                )  # Default to 'sum' if 'aggfunc' missing
                validated_data.append(item)

            return validated_data
        except (json.JSONDecodeError, TypeError):
            return []

    @property
    def filters_dict(self):
        """Get filters as dictionary"""
        if self.filters:
            try:
                return json.loads(self.filters)
            except (json.JSONDecodeError, TypeError):
                return {}
        return {}

    def get_available_fields(self):
        """Get all non-JSON fields from the selected model"""
        if not self.model_class:
            return []

        fields_info = []
        excluded_field_types = [
            "JSONField",
            "TextField",
            "BinaryField",
            "FileField",
            "ImageField",
        ]

        for field in self.model_class._meta.get_fields():
            # Skip reverse relations and excluded field types
            if hasattr(field, "related_model") and field.related_model:
                continue
            # Skip id/pk and non-editable fields in report detail
            if field.name in ("id", "pk"):
                continue
            if not getattr(field, "editable", True):
                continue

            field_type = field.__class__.__name__
            if field_type in excluded_field_types:
                continue

            if hasattr(field, "verbose_name"):
                fields_info.append(
                    {
                        "name": field.name,
                        "verbose_name": str(field.verbose_name),
                        "type": field_type,
                        "is_relation": hasattr(field, "related_model"),
                        "is_numeric": field_type
                        in [
                            "IntegerField",
                            "FloatField",
                            "DecimalField",
                            "BigIntegerField",
                        ],
                        "choices": getattr(field, "choices", None),
                    }
                )

        for name, virtual_field in _virtual_fields_for(self.model_class).items():
            fields_info.append(
                {
                    "name": name,
                    "verbose_name": str(virtual_field.verbose_name),
                    "type": "VirtualField",
                    "is_relation": False,
                    "is_numeric": True,
                    "choices": None,
                }
            )

        return fields_info

    def get_available_grouping_fields(self):
        """Get direct fields first, then one level of related-field paths (e.g. "relation__field").

        Used for filter/row-group/column-group pickers, which (unlike plain
        column selection) may traverse a single forward ForeignKey/OneToOne
        relation to reach a scalar field on the related model. Direct fields
        on the report's own model are listed before any related-field entries.
        """
        if not self.model_class:
            return []

        excluded_field_types = [
            "JSONField",
            "TextField",
            "BinaryField",
            "FileField",
            "ImageField",
        ]
        numeric_field_types = [
            "IntegerField",
            "FloatField",
            "DecimalField",
            "BigIntegerField",
        ]

        # Never expose these through a related-field path (e.g. owner__password)
        sensitive_field_names = {
            "password",
            "last_login",
            "date_joined",
            "is_superuser",
            "is_staff",
            "user_permissions",
            "groups",
            "token",
            "secret",
            "api_key",
        }

        def _is_excluded(field):
            if field.name in ("id", "pk"):
                return True
            if not getattr(field, "editable", True):
                return True
            return field.__class__.__name__ in excluded_field_types

        direct_fields = []
        related_fields = []
        for field in self.model_class._meta.get_fields():
            if field.many_to_many or field.one_to_many:
                continue
            if _is_excluded(field):
                continue

            is_relation = isinstance(field, (models.ForeignKey, models.OneToOneField))
            if is_relation:
                direct_fields.append(
                    {
                        "name": field.name,
                        "verbose_name": str(field.verbose_name),
                        "type": field.__class__.__name__,
                        "is_relation": True,
                        "is_numeric": False,
                        "choices": None,
                    }
                )
                related_model = field.related_model
                # Django's ContentType internals (app label, model name) are
                # not meaningful report fields.
                if related_model._meta.label in (
                    "contenttypes.ContentType",
                    "core.HorillaContentType",
                ):
                    continue
                # Only relations the report model registers are expanded, and only
                # with the fields registered for them.
                useful_names = set(
                    get_report_related_fields(
                        self.model_class, field.name, related_model
                    )
                )
                for related_field in related_model._meta.get_fields():
                    if related_field.many_to_many or related_field.one_to_many:
                        continue
                    if related_field.name not in useful_names:
                        continue
                    # A related model's own FKs (e.g. owner -> role) are listed
                    # as leaves; credentials/permission internals never are.
                    if related_field.name in sensitive_field_names:
                        continue
                    if _is_excluded(related_field):
                        continue
                    if not hasattr(related_field, "verbose_name"):
                        continue
                    related_fields.append(
                        {
                            "name": f"{field.name}__{related_field.name}",
                            "verbose_name": f"{field.verbose_name} - {related_field.verbose_name}",
                            "type": related_field.__class__.__name__,
                            "is_relation": False,
                            "is_numeric": related_field.__class__.__name__
                            in numeric_field_types,
                            "choices": getattr(related_field, "choices", None),
                        }
                    )
                continue

            if hasattr(field, "verbose_name"):
                direct_fields.append(
                    {
                        "name": field.name,
                        "verbose_name": str(field.verbose_name),
                        "type": field.__class__.__name__,
                        "is_relation": False,
                        "is_numeric": field.__class__.__name__ in numeric_field_types,
                        "choices": getattr(field, "choices", None),
                    }
                )

        for name, virtual_field in _virtual_fields_for(self.model_class).items():
            direct_fields.append(
                {
                    "name": name,
                    "verbose_name": str(virtual_field.verbose_name),
                    "type": "VirtualField",
                    "is_relation": False,
                    "is_numeric": True,
                    "choices": None,
                }
            )

        return direct_fields + related_fields

    def get_available_columns_choices(self):
        """Get available columns as choices for the multiple select field"""
        fields = self.get_available_fields()
        return [
            (field["name"], f"{field['verbose_name']} ({field['name']})")
            for field in fields
        ]

    def get_detail_view_url(self):
        """
        This method to get detail view url
        """

        return reverse_lazy("reports:report_detail", kwargs={"pk": self.pk})

    def get_field_choices(self, field_name):
        """Get choices for a choice field or related objects for a foreign key."""
        try:
            field = resolve_report_field(self.model_class, field_name)
            if hasattr(field, "choices") and field.choices:
                return [
                    {"value": value, "display": display}
                    for value, display in field.choices
                ]
            if hasattr(field, "related_model") and field.related_model:
                related_objects = field.related_model.objects.all()
                # Honour the field's own limit_choices_to (e.g. Activity's
                # related content type only offers models registered for it).
                if hasattr(field, "get_limit_choices_to"):
                    limit = field.get_limit_choices_to()
                    if limit:
                        related_objects = related_objects.complex_filter(limit)
                return [
                    {"value": obj.pk, "display": str(obj)} for obj in related_objects
                ]
            return []
        except Exception:
            return []

    def is_choice_or_foreign_key_field(self, field_name):
        """Check if a field is a choice field or foreign key."""
        try:
            field = resolve_report_field(self.model_class, field_name)
            return (hasattr(field, "choices") and field.choices) or (
                hasattr(field, "related_model") and field.related_model
            )
        except Exception:
            return False

    def actions(self):
        """Row actions of a report in the lists."""
        return render_template(
            path="reports/object_actions.html",
            context={
                "instance": self,
                "kind": "report",
                "owner": self.report_owner,
                "move": True,
            },
        )

    def actions_detail(self):
        """Row actions of a report on the page of a folder (the same as in the lists)."""
        return self.actions()


@permission_exempt_model
class HistoricalSnapshot(models.Model):
    """
    The tracked values of one record in one period, for historical trend reports.

    One row per record per period (month by default), written by
    ``HistoricalTrendModel.take_snapshots``; the row of a period
    holds the values as they stood at its end.
    """

    content_type = models.ForeignKey(
        HorillaContentType,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("Model"),
    )
    object_id = models.PositiveBigIntegerField(verbose_name=_("Record ID"))
    snapshot_date = models.DateField(verbose_name=_("Snapshot Date"))
    values = models.JSONField(default=dict, verbose_name=_("Values"))
    company = models.ForeignKey(
        "core.Company",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Company"),
    )

    class Meta:
        """Meta options for HistoricalSnapshot."""

        verbose_name = _("Historical Snapshot")
        verbose_name_plural = _("Historical Snapshots")
        constraints = [
            models.UniqueConstraint(
                fields=["content_type", "object_id", "snapshot_date"],
                name="unique_snapshot_per_record_per_day",
            )
        ]
        indexes = [
            models.Index(
                fields=["content_type", "snapshot_date"], name="hist_snap_model_date"
            ),
        ]

    # Reports treat these rows as a time series: a line chart over two groupings
    # draws one line per group, and the snapshot date reads as a period.
    is_historical_trend = True

    DEFAULT_RETENTION_MONTHS = 24
    BATCH_SIZE = 1000

    @classmethod
    def granularity(cls):
        """How long a snapshot period is: "day", "week" or "month" (the
        ``HISTORICAL_TREND_GRANULARITY`` setting, month by default)."""
        value = getattr(settings, "HISTORICAL_TREND_GRANULARITY", "month")
        return value if value in ("day", "week", "month") else "month"

    @classmethod
    def period_start(cls, day=None):
        """First day of the snapshot period `day` falls in (today by default)."""
        # First party imports (Horilla)
        from horilla.utils import timezone

        day = day or timezone.localdate()
        granularity = cls.granularity()
        if granularity == "day":
            return day
        if granularity == "week":
            return day - timedelta(days=day.weekday())
        return day.replace(day=1)

    @classmethod
    def format_report_value(cls, field_name, value):
        """Period label for the snapshot date ("Nov 2026"), None for anything else."""
        if field_name != "snapshot_date" or not hasattr(value, "strftime"):
            return None
        granularity = cls.granularity()
        if granularity == "month":
            return format_date_pattern(value, "%b %Y")
        if granularity == "week":
            return _("Week of %(date)s") % {
                "date": format_date_pattern(value, "%d %b %Y")
            }
        return format_date_pattern(value, "%d %b %Y")

    @classmethod
    def prune(cls, retention_months=None, today=None):
        """
        Thin rows older than the retention period to one per record per month
        (the last row of that month), so old history stays small. Month
        granularity already keeps one row a month, so only day and week rows
        are thinned. Returns the number of rows deleted.
        """
        # First party imports (Horilla)
        from horilla.utils import timezone

        months = retention_months or getattr(
            settings, "HISTORICAL_TREND_RETENTION_MONTHS", cls.DEFAULT_RETENTION_MONTHS
        )
        today = today or timezone.localdate()
        total = today.year * 12 + today.month - 1 - int(months)
        cutoff = date(total // 12, total % 12 + 1, 1)

        old_rows = cls.objects.filter(snapshot_date__lt=cutoff)
        keep = {}
        for pk, content_type_id, object_id, snapshot_date in old_rows.values_list(
            "pk", "content_type_id", "object_id", "snapshot_date"
        ).iterator(chunk_size=cls.BATCH_SIZE):
            key = (content_type_id, object_id, snapshot_date.year, snapshot_date.month)
            if key not in keep or snapshot_date > keep[key][1]:
                keep[key] = (pk, snapshot_date)
        keep_pks = {pk for pk, _date in keep.values()}

        doomed = [
            pk
            for (pk,) in old_rows.values_list("pk").iterator(chunk_size=cls.BATCH_SIZE)
            if pk not in keep_pks
        ]
        deleted = 0
        for start in range(0, len(doomed), cls.BATCH_SIZE):
            chunk = doomed[start : start + cls.BATCH_SIZE]
            deleted += cls.objects.filter(pk__in=chunk).delete()[0]
        return deleted

    def __str__(self):
        return f"{self.content_type_id}:{self.object_id} @ {self.snapshot_date}"


class HistoricalTrendManager(models.Manager):
    """Only the snapshot rows of the model a history proxy tracks."""

    def get_queryset(self):
        """
        The snapshot rows of the tracked model only.

        Narrows ``HistoricalSnapshot`` to the content type of the model that
        this history proxy tracks. Returns an empty queryset when that model's
        app is not installed.
        """
        tracked = self.model.get_tracked_model()
        queryset = super().get_queryset()
        if tracked is None:
            return queryset.none()
        content_type = ContentType.objects.get_for_model(tracked)
        return queryset.filter(content_type_id=content_type.pk)


class HistoricalTrendModel(models.Model):
    """
    Abstract base of a "<Model> (Historical)" report model.

    An app remembers a model's values over time by declaring a proxy of
    ``HistoricalSnapshot`` that also extends this class::

        class CompanyHistory(HistoricalTrendModel, HistoricalSnapshot):
            tracked_model = "core.Company"
            tracked_fields = ["annual_revenue", "no_of_employees", "hq"]

            class Meta:
                proxy = True

    The proxy lives, and migrates, in the app that owns the tracked model.
    It only shows that model's rows, becomes a report type, and its columns
    are the tracked values as they were. This class also does the work: it
    stores the snapshots (``take_snapshots``) and registers the report fields
    (``register_reports``), so an app only names the model and its fields.

    A foreign key is stored as its id plus its display name at the time, so an
    old owner or status keeps the name it had.
    """

    tracked_model = None  # "app_label.ModelName"
    tracked_fields = []  # field names; "relation__field" reads a related value

    RELATED_SEPARATOR = "__"
    LABEL_SUFFIX = "_label"  # key of the stored display name of a foreign key

    objects = HistoricalTrendManager()

    # Every concrete subclass, added when its class is defined (the same way an
    # onboarding step registers itself), so no app calls a register function.
    history_models = []

    class Meta:
        """Meta options for HistoricalTrendModel."""

        abstract = True

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.tracked_model and cls not in HistoricalTrendModel.history_models:
            HistoricalTrendModel.history_models.append(cls)

    @classmethod
    def get_tracked_model(cls):
        """The tracked model class, or None when its app is not installed."""
        try:
            return apps.get_model(cls.tracked_model)
        except (LookupError, ValueError):
            return None

    @classmethod
    def history_key(cls, name):
        """Key/report field name of a tracked field: a related value such as
        "relation__field" becomes "relation_field" (a report field name
        cannot hold a double underscore)."""
        return name.replace(cls.RELATED_SEPARATOR, "_")

    # ----------------------------------------------------------- snapshots

    @classmethod
    def snapshot_values(cls, instance):
        """The tracked values of one record: ``{key: stored value}``.

        ``record_name`` is the record's display name. A field with no value is
        left out (its key is missing, which reads as empty). A foreign key
        also stores its display name under ``<field>_label``.
        """

        def jsonable(value):
            if isinstance(value, Decimal):
                return str(value)
            if isinstance(value, (datetime, date)):
                return value.isoformat()
            return value

        values = {"record_name": str(instance)}
        for name in cls.tracked_fields:
            if cls.RELATED_SEPARATOR in name:
                # A value of the related record ("relation__field")
                relation, _sep, leaf = name.partition(cls.RELATED_SEPARATOR)
                related = getattr(instance, relation, None)
                value = getattr(related, leaf, None) if related is not None else None
                if value is not None:
                    values[cls.history_key(name)] = jsonable(value)
                continue
            field = instance._meta.get_field(name)
            value = getattr(instance, field.attname)
            if value is None:
                continue
            values[name] = jsonable(value)
            if isinstance(field, ForeignKey):
                related = getattr(instance, name, None)
                if related is not None:
                    values[f"{name}{cls.LABEL_SUFFIX}"] = str(related)
        return values

    @classmethod
    def take_snapshot(cls, period):
        """Replace this model's rows of `period` with the current values of
        every record, whatever company it belongs to. Returns the row count."""
        model = cls.get_tracked_model()
        manager = getattr(model, "all_objects", None) or model._base_manager
        relations = [
            name.split(cls.RELATED_SEPARATOR)[0]
            for name in cls.tracked_fields
            if cls.RELATED_SEPARATOR in name
            or isinstance(model._meta.get_field(name), ForeignKey)
        ]
        records = manager.all()
        if relations:
            records = records.select_related(*relations)

        content_type = ContentType.objects.get_for_model(model)
        rows = [
            HistoricalSnapshot(
                content_type_id=content_type.pk,
                object_id=instance.pk,
                snapshot_date=period,
                values=cls.snapshot_values(instance),
                company_id=getattr(instance, "company_id", None),
            )
            for instance in records.iterator(chunk_size=HistoricalSnapshot.BATCH_SIZE)
        ]
        with transaction.atomic():
            HistoricalSnapshot.objects.filter(
                content_type_id=content_type.pk, snapshot_date=period
            ).delete()
            HistoricalSnapshot.objects.bulk_create(
                rows, batch_size=HistoricalSnapshot.BATCH_SIZE
            )
        return len(rows)

    @classmethod
    def take_snapshots(cls, snapshot_date=None):
        """
        Store the current values of every tracked record for the current period.

        One row per record per period: the first run of a period creates the
        rows and each later run in the same period replaces them, so the row
        left at the end of the period holds its closing values. Returns
        ``{"model label": rows written}``.
        """
        period = HistoricalSnapshot.period_start(snapshot_date)
        written = {}
        for history_model in HistoricalTrendModel.history_models:
            # A report type only appears in the Module list once its content
            # type exists; ``migrate`` normally makes it.
            ContentType.objects.get_for_model(history_model, for_concrete_model=False)
            model = history_model.get_tracked_model()
            if model is None:
                logger.warning(
                    "Historical trend model %s is not installed",
                    history_model.tracked_model,
                )
                continue
            written[model._meta.label] = history_model.take_snapshot(period)
        return written

    # ------------------------------------------------------ report fields

    @classmethod
    def register_reports(cls):
        """Make every history proxy a report type with a report field per
        tracked value. Runs once when the reports app is ready, after all
        models are loaded."""
        for history_model in HistoricalTrendModel.history_models:
            if history_model.get_tracked_model() is None:
                logger.warning(
                    "Historical trend model %s is not installed",
                    history_model.tracked_model,
                )
                continue
            history_model.register_report()

    @classmethod
    def register_report(cls):
        """Register this proxy as a report type and each tracked value as a
        report field reading the stored JSON, so reports can group, filter
        and total the values as they were."""
        model = cls.get_tracked_model()
        app_label = cls._meta.app_label
        name = cls.__name__

        register_model_for_feature(
            app_label=app_label, model_name=name, features=["report_choices"]
        )
        # The record itself, then each tracked value.
        register_virtual_field(
            app_label=app_label,
            model_name=name,
            field_name="record_name",
            verbose_name=_("Record"),
            annotation=cls._text("record_name"),
            show_in_detail=True,
        )
        for field_name in cls.tracked_fields:
            if cls.RELATED_SEPARATOR in field_name:
                relation, _sep, leaf = field_name.partition(cls.RELATED_SEPARATOR)
                relation_field = model._meta.get_field(relation)
                leaf_field = relation_field.related_model._meta.get_field(leaf)
                register_virtual_field(
                    app_label=app_label,
                    model_name=name,
                    field_name=cls.history_key(field_name),
                    verbose_name=_title_lazy(
                        "{} - {}", relation_field.verbose_name, leaf_field.verbose_name
                    ),
                    annotation=cls._typed(cls.history_key(field_name), leaf_field),
                    choices=getattr(leaf_field, "choices", None) or None,
                )
                continue
            field = model._meta.get_field(field_name)
            is_foreign_key = isinstance(field, ForeignKey)
            register_virtual_field(
                app_label=app_label,
                model_name=name,
                field_name=field_name,
                verbose_name=_title_lazy("{}", field.verbose_name),
                annotation=(
                    cls._text(f"{field_name}{cls.LABEL_SUFFIX}")
                    if is_foreign_key
                    else cls._typed(field_name, field)
                ),
                choices=(
                    None if is_foreign_key else getattr(field, "choices", None) or None
                ),
                show_in_detail=True,
            )

    @staticmethod
    def _text(key):
        """The stored value under `key` as text.

        Cast to a plain text column so filters (``exact``, ``contains``...)
        compare it as text: on a bare key lookup they treat it as JSON.
        """
        return Cast(KT(f"values__{key}"), TextField())

    @staticmethod
    def _typed(key, field):
        """The stored value under `key`, cast to the field's own type."""
        expression = KT(f"values__{key}")
        if isinstance(field, DecimalField):
            return Cast(
                expression,
                DecimalField(
                    max_digits=field.max_digits or 18,
                    decimal_places=field.decimal_places,
                ),
            )
        for field_type in (
            FloatField,
            IntegerField,
            DateTimeField,
            DateField,
            BooleanField,
        ):
            if isinstance(field, field_type):
                return Cast(expression, field_type())
        return Cast(expression, TextField())
