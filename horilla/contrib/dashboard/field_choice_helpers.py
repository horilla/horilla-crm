"""Shared field-choice builders for the dashboard component form and its HTMX views."""

# Third-party imports (Django)
from django.conf import settings
from django.utils.encoding import force_str

from horilla.contrib.reports.utils import get_virtual_field

# First party imports (Horilla)
from horilla.core.exceptions import FieldDoesNotExist
from horilla.utils.choices import DISPLAYABLE_FIELD_TYPES
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .table_extras import get_extra_columns

NUMERIC_INTERNAL_TYPES = frozenset(
    {
        "IntegerField",
        "BigIntegerField",
        "SmallIntegerField",
        "PositiveIntegerField",
        "PositiveSmallIntegerField",
        "DecimalField",
        "FloatField",
    }
)

# Aggregations offered for every numeric field, as (key, name).
METRIC_AGGREGATIONS = (
    ("sum", _("Sum")),
    ("average", _("Average")),
    ("min", _("Minimum")),
    ("max", _("Maximum")),
)


def get_displayable_field_choices(model):
    """
    ``(name, label)`` pairs for fields usable as table columns or chart groupings:
    displayable (or choice) columns plus forward ForeignKeys. Labels are plain
    strings so they are safe for templates and JSON.
    """
    choices = []
    for field in model._meta.get_fields():
        if field.concrete and not field.is_relation:
            field_type = (
                field.get_internal_type() if hasattr(field, "get_internal_type") else ""
            )
            if field_type in DISPLAYABLE_FIELD_TYPES or (
                field_type and getattr(field, "choices", None)
            ):
                choices.append(
                    (field.name, force_str(field.verbose_name or field.name))
                )
        elif hasattr(field, "related_model") and field.many_to_one:
            choices.append((field.name, force_str(field.verbose_name or field.name)))
    return choices


def get_column_choices(model):
    """
    ``(name, label)`` pairs a table component can show as columns: everything that can
    be grouped on, plus the model's number fields (an amount, a revenue) and the extra
    columns the model registered (see ``table_extras``). Numbers are only offered here:
    a chart cannot group by every distinct amount.
    """
    choices = get_displayable_field_choices(model)
    taken = {name for name, _label in choices}
    for field in model._meta.concrete_fields:
        if (
            field.name not in taken
            and field.name != "id"
            and not field.is_relation
            and field.get_internal_type() in NUMERIC_INTERNAL_TYPES
        ):
            choices.append((field.name, force_str(field.verbose_name or field.name)))
            taken.add(field.name)
    choices.extend(
        (name, force_str(label))
        for name, label in get_extra_columns(model)
        if name not in taken
    )
    return choices


# A chart can group a date by these periods; stored as ``<field>:<period>``.
DATE_BUCKETS = (
    ("week", _("Week")),
    ("month", _("Month")),
    ("quarter", _("Quarter")),
    ("year", _("Year")),
)
DATE_INTERNAL_TYPES = ("DateField", "DateTimeField")


def _plain_field_of_type(field, internal_types):
    """Whether ``field`` is a plain (non-relation) column of one of ``internal_types``."""
    return not field.is_relation and field.get_internal_type() in internal_types


def _get_field_or_none(model, name):
    try:
        return model._meta.get_field(name)
    except FieldDoesNotExist:
        return None


def _grouped_label(field_label, kind):
    """``"Close Date (Month)"``: a field and how a chart groups it."""
    return force_str(
        _("%(field)s (%(period)s)") % {"field": field_label, "period": kind}
    )


def get_date_bucket_choices(model):
    """``("close_date:month", "Close Date (Month)")`` for every date field of ``model``."""
    choices = []
    for field in model._meta.get_fields():
        if field.concrete and _plain_field_of_type(field, DATE_INTERNAL_TYPES):
            label = force_str(field.verbose_name or field.name)
            choices.extend(
                (f"{field.name}:{key}", _grouped_label(label, period))
                for key, period in DATE_BUCKETS
            )
    return choices


def parse_date_bucket(model, grouping_field):
    """``(field_name, period)`` when ``grouping_field`` groups a date by a period, else None."""
    field_name, _separator, period = (grouping_field or "").partition(":")
    if period not in dict(DATE_BUCKETS):
        return None
    field = _get_field_or_none(model, field_name)
    if field is None or not _plain_field_of_type(field, DATE_INTERNAL_TYPES):
        return None
    return field_name, period


COMPANY_COLUMN_NAMES = ("company", "company__name")


def filter_company_column(choices, request, selected=()):
    """Table column choices without Company, unless "show all companies" is on.

    List views hide the Company column in the same case, so offering it here
    would let a table pick a column that is then never shown. A Company column
    already ``selected`` (saved earlier) stays, so the component still saves.
    """
    if request is not None and request.session.get("show_all_companies", False):
        return list(choices)
    return [
        choice
        for choice in choices
        if choice[0] not in COMPANY_COLUMN_NAMES or choice[0] in selected
    ]


def get_metric_label(aggregation, field_label):
    """``"Sum of Amount"``: a field and the aggregation of it a component shows."""
    return force_str(
        _("%(metric)s of %(field)s") % {"metric": aggregation, "field": field_label}
    )


def _aggregation_choices(field_name, field_label):
    """One ``<agg>__<field_name>`` choice per aggregation for a numeric field."""
    return [
        (f"{agg_key}__{field_name}", get_metric_label(agg_label, field_label))
        for agg_key, agg_label in METRIC_AGGREGATIONS
    ]


def get_metric_choices(model, extra_fields=()):
    """
    Metric choices: "Count of records" plus Sum/Average/Minimum/Maximum of every
    numeric field on ``model``. ``extra_fields`` are extra ``(name, label)`` pairs
    (e.g. custom fields) that get the same aggregations. Metrics are stored as
    ``<agg>__<field_name>`` so the metric configuration can be parsed unambiguously.
    """
    choices = [("count", force_str(_("Count of records")))]
    if not model:
        return choices

    for field in model._meta.get_fields():
        if not getattr(field, "concrete", False) or getattr(
            field, "is_relation", False
        ):
            continue
        field_type = (
            field.get_internal_type() if hasattr(field, "get_internal_type") else ""
        )
        if field_type not in NUMERIC_INTERNAL_TYPES:
            continue
        label = force_str(getattr(field, "verbose_name", field.name))
        choices.extend(_aggregation_choices(field.name, label))

    for field_name, field_label in extra_fields:
        choices.extend(_aggregation_choices(field_name, force_str(field_label)))
    return choices


def add_current_metric_choice(choices, current_metric):
    """
    Make sure the stored metric stays selectable even if its field is no longer
    offered, labelling it from the stored key. Appends to ``choices`` in place.
    """
    if not current_metric or current_metric in {value for value, _label in choices}:
        return choices

    parts = current_metric.split("__", 1)
    if len(parts) == 2:
        agg_key, field_name = parts
        agg_label = dict(METRIC_AGGREGATIONS).get(
            agg_key, agg_key.replace("_", " ").title()
        )
        label = get_metric_label(agg_label, field_name.replace("_", " ").title())
    else:
        label = current_metric.replace("_", " ").title()
    choices.append((current_metric, label))
    return choices


# Columns a condition can use that the generic list may leave out.
_FLAG_NUMBER_TYPES = NUMERIC_INTERNAL_TYPES | {"BooleanField", "NullBooleanField"}


def _is_flag_number_or_choice(field):
    return not field.is_relation and (
        _plain_field_of_type(field, _FLAG_NUMBER_TYPES)
        or bool(getattr(field, "choices", None))
    )


def _is_choice_or_boolean(field):
    return not field.is_relation and (
        bool(getattr(field, "choices", None))
        or field.get_internal_type() == "BooleanField"
    )


def get_extra_condition_field_choices(model, existing):
    """
    Condition fields the generic list leaves out, as ``(name, label)`` pairs: the
    model's non-editable flags, numbers, dates and choices (a lead's "Is Converted"),
    and the numbers, flags and choices behind each relation
    (``lead_status__probability``). Names in ``existing`` are skipped.
    """
    choices = []
    for field in model._meta.concrete_fields:
        if field.name in existing or getattr(field, "editable", True):
            continue
        if _is_flag_number_or_choice(field) or _plain_field_of_type(
            field, DATE_INTERNAL_TYPES
        ):
            choices.append((field.name, force_str(field.verbose_name)))

    choices.extend(
        get_related_field_choices(model, existing, _is_flag_number_or_choice)
    )
    return choices


def get_related_field_choices(model, existing, accepts):
    """``("stage__stage_type", "Stage - Stage Type")`` for the fields of each relation's
    model that ``accepts`` (a field predicate). Users and bookkeeping relations are skipped.
    """
    choices = []
    for relation in model._meta.concrete_fields:
        related_model = relation.related_model
        if (
            not relation.many_to_one
            or not relation.editable
            or relation.name in ("company", "created_by", "updated_by")
            or related_model._meta.label == settings.AUTH_USER_MODEL
        ):
            continue
        for field in related_model._meta.concrete_fields:
            path = f"{relation.name}__{field.name}"
            if path not in existing and accepts(field):
                choices.append(
                    (
                        path,
                        f"{force_str(relation.verbose_name)} - {force_str(field.verbose_name)}",
                    )
                )
    return choices


# A table's default order is stored in its grouping field as ``<field>:<direction>``.
SORT_DIRECTIONS = (("desc", _("Descending")), ("asc", _("Ascending")))
_SORTABLE_TYPES = (
    NUMERIC_INTERNAL_TYPES
    | set(DATE_INTERNAL_TYPES)
    | {
        "CharField",
        "EmailField",
    }
)


def _is_sortable(field):
    return field.concrete and _plain_field_of_type(field, _SORTABLE_TYPES)


def get_sort_choices(model):
    """``("annual_revenue:desc", "Annual Revenue (Descending)")`` for every sortable column."""
    return [
        (f"{field.name}:{key}", f"{force_str(field.verbose_name)} ({force_str(text)})")
        for field in model._meta.get_fields()
        if _is_sortable(field)
        for key, text in SORT_DIRECTIONS
    ]


def parse_sort(model, value):
    """``(field_name, "asc"|"desc")`` for a stored ``<field>:<direction>``, else ``None``."""
    name, _sep, direction = (value or "").partition(":")
    field = _get_field_or_none(model, name)
    if field and direction in dict(SORT_DIRECTIONS) and _is_sortable(field):
        return name, direction
    return None


NUMBER_RANGE = "range"


def get_number_range_choices(model):
    """``("amount:range", "Amount (Range)")`` for every number field of ``model``."""
    return [
        (
            f"{field.name}:{NUMBER_RANGE}",
            _grouped_label(force_str(field.verbose_name), _("Range")),
        )
        for field in model._meta.concrete_fields
        if _plain_field_of_type(field, NUMERIC_INTERNAL_TYPES)
    ]


def parse_number_range(model, grouping_field):
    """The field name when ``grouping_field`` groups a number into ranges, else None."""
    name, _separator, kind = (grouping_field or "").partition(":")
    if kind != NUMBER_RANGE:
        return None
    field = _get_field_or_none(model, name)
    if field and _plain_field_of_type(field, NUMERIC_INTERNAL_TYPES):
        return name
    return None


def get_extra_grouping_choices(model):
    """Groupings beyond the model's own columns: a date by period, a number by
    range, and the choice fields behind a relation (``stage__stage_type``)."""
    return (
        get_date_bucket_choices(model)
        + get_number_range_choices(model)
        + get_related_field_choices(model, (), _is_choice_or_boolean)
    )


def get_field_label(model, name):
    """
    What a chart calls the field ``name`` of ``model``, in the user's language:
    ``"Lead Owner"``, or ``"Stage - Stage Type"`` for a field behind a relation.
    """
    labels = []
    for part in name.split("__"):
        field = get_virtual_field(model, part) or _get_field_or_none(model, part)
        if field is None:
            return name.replace("_", " ").title()
        label = force_str(field.verbose_name or part)
        # Django names a field without a verbose name in lower case ("created at")
        labels.append(label.title() if label == label.lower() else label)
        model = getattr(field, "related_model", None) or model
    return " - ".join(labels)


def get_grouping_label(model, grouping_field):
    """
    What a chart calls its grouping, as the form offers it: ``"Close Date (Month)"``
    for ``close_date:month``, ``"Amount (Range)"`` for ``amount:range``, else the
    name of the field.
    """
    name, _separator, kind = (grouping_field or "").partition(":")
    label = get_field_label(model, name)
    kinds = {**dict(DATE_BUCKETS), NUMBER_RANGE: _("Range")}
    return _grouped_label(label, kinds[kind]) if kind in kinds else label
