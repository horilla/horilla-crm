"""Shared field-resolution and filter-value helpers for the reports engine.

Centralizes the "dotted related-field" lookup (e.g. "relation__field") so
filters, row/column groups, and verbose-name lookups can all traverse exactly
one level of a forward ForeignKey/OneToOneField relation, in addition to
plain direct fields on the report's own model. Also defines a small,
app-agnostic registry for "virtual fields" — values computed at query time
via annotate() (e.g. "days_open" = now() - created_at) that have no backing
database column. This module has no knowledge of which apps use it; any app
registers its own virtual fields via `register_virtual_field(...)`, the same
way models register for report eligibility via `register_model_for_feature`.
"""

# Standard library imports
import json
from datetime import timedelta

# Third-party imports (Django)
from django.core.exceptions import FieldDoesNotExist
from django.db.models import (
    DecimalField,
    DurationField,
    FloatField,
    ForeignKey,
    IntegerField,
    OneToOneField,
)

from horilla.contrib.generics.related_fields import get_default_related_fields
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import View

# Populated exclusively via register_virtual_field() — this module defines
# no virtual fields of its own, only the mechanism.
_VIRTUAL_FIELD_REGISTRY = {}


class VirtualField:
    """Duck-types the small subset of Django Field attributes the reports
    engine reads (verbose_name/choices/related_model), for a computed value
    that isn't a real column. `annotation` is what gets passed to
    queryset.annotate(field_name=annotation). `show_in_detail` lets the field
    also appear as a column in the report detail table (the rows carry the
    annotated value)."""

    related_model = None
    is_relation = False
    editable = True

    def __init__(
        self, name, verbose_name, annotation, choices=None, show_in_detail=False
    ):
        self.name = name
        self.verbose_name = verbose_name
        self.annotation = annotation
        self.choices = choices
        self.show_in_detail = show_in_detail
        self.output_field = getattr(annotation, "output_field", None)


def register_virtual_field(
    app_label,
    model_name,
    field_name,
    verbose_name,
    annotation,
    choices=None,
    show_in_detail=False,
):
    """Register a computed field for reports on app_label.model_name.

    `annotation` is any Django ORM expression suitable for
    `queryset.annotate(field_name=annotation)`, e.g.
    `ExpressionWrapper(Now() - F("created_at"), output_field=DurationField())`
    for a "days since created" value. Pass `show_in_detail=True` to also show
    it as a column of the report detail table. Call this from the owning
    app's own `registration.py`, not from this module.
    """
    key = f"{app_label}.{model_name.lower()}"
    _VIRTUAL_FIELD_REGISTRY.setdefault(key, {})[field_name] = VirtualField(
        field_name,
        verbose_name,
        annotation,
        choices=choices,
        show_in_detail=show_in_detail,
    )


# Per report model: {"app_label.model_name": {relation_name: fields}} overrides.
_REPORT_RELATIONS = {}


def register_report_related_fields(app_label, model_name, relations):
    """Override the related fields shown for relations of a report model.

    `relations` is ``{relation_name: [field_names]}``. Relations don't need
    registering: by default only models with registered default fields
    (e.g. the user) expand. Use this only to show different fields, or an empty list to show none (the
    relation itself stays selectable). Call from the report model's app
    `registration.py`.
    """
    _REPORT_RELATIONS.setdefault(f"{app_label}.{model_name.lower()}", {}).update(
        {name: list(fields) for name, fields in relations.items()}
    )


# {"app_label.model_name": {field_name: callable}} for funnel report charts.
_REPORT_FUNNELS = {}
_DEFAULT_REPORT_FUNNEL = None


def register_report_funnel(app_label, model_name, field_name, builder):
    """Let a report's funnel chart on `field_name` show a custom funnel.

    `builder(queryset, field_name, value_field)` returns rows of
    ``{"name", "count", "total", "ids"}`` in funnel order. Call from the report
    model's app `registration.py`. Most models need no call: see
    ``register_default_report_funnel``.
    """
    _REPORT_FUNNELS.setdefault(f"{app_label}.{model_name.lower()}", {})[
        field_name
    ] = builder


def register_default_report_funnel(builder):
    """Use `builder` (same signature as ``register_report_funnel``) for the
    funnel chart on every stage field: a field pointing to a model that has a
    ``stage_type`` and an ``order``. Without one, or for another field, the
    funnel chart is a plain grouping."""
    global _DEFAULT_REPORT_FUNNEL
    _DEFAULT_REPORT_FUNNEL = builder


def _is_stage_field(model_class, field_name):
    """Whether the field points to stages: a related model with an order and a type."""
    try:
        field = model_class._meta.get_field(field_name)
    except Exception:  # pylint: disable=broad-exception-caught
        return False
    if not field.is_relation or not field.related_model:
        return False
    names = {f.name for f in field.related_model._meta.get_fields()}
    return {"stage_type", "order"} <= names


def get_report_funnel(model_class, field_name):
    """The funnel builder for the model's field: the one registered for it, else
    the default for stage fields, else None."""
    key = f"{model_class._meta.app_label}.{model_class._meta.model_name}"
    builder = _REPORT_FUNNELS.get(key, {}).get(field_name)
    if (
        builder is None
        and _DEFAULT_REPORT_FUNNEL
        and _is_stage_field(model_class, field_name)
    ):
        return _DEFAULT_REPORT_FUNNEL
    return builder


def get_report_related_fields(model_class, relation_name, related_model):
    """Field names of related_model to list behind `relation_name` of
    model_class: the override, else the model's registered default (see
    ``horilla.contrib.generics.related_fields``), else none."""
    key = f"{model_class._meta.app_label}.{model_class._meta.model_name}"
    overrides = _REPORT_RELATIONS.get(key, {})
    if relation_name in overrides:
        return overrides[relation_name]
    return get_default_related_fields(related_model)


class ReportFieldProvider(View):
    """
    Extension seam for report fields that depend on who is asking.

    ``register_virtual_field`` is process-wide and static. Fields created at
    runtime, or visible to some users only (e.g. user-defined fields), come
    from an ``_inherit_view`` extension overriding :meth:`get_virtual_fields`,
    resolved through :func:`get_report_field_provider` (the same late-binding
    pattern as ``ExtraFieldsProvider``). Never dispatched via ``as_view()``.
    """

    def get_virtual_fields(self, model_class):
        """Return ``{field_name: VirtualField}`` for ``model_class``."""
        return {}


def get_report_field_provider():
    """Return a ReportFieldProvider with ``_inherit_view`` extensions applied."""
    from horilla.extension.view.resolve import resolve_view_class

    return resolve_view_class(ReportFieldProvider)()


def _virtual_fields_for(model_class):
    """Return the virtual fields registered or provided for model_class."""
    key = f"{model_class._meta.app_label}.{model_class._meta.model_name}"
    fields = dict(_VIRTUAL_FIELD_REGISTRY.get(key, {}))
    fields.update(get_report_field_provider().get_virtual_fields(model_class))
    return fields


def detail_virtual_fields(model_class):
    """Column-picker entries for virtual fields that can be detail table columns.

    Same dict shape as the entries built from model fields for the report
    panel's Columns tab: name / verbose_name / field_type.
    """
    return [
        {
            "name": name,
            "verbose_name": str(virtual_field.verbose_name),
            "field_type": "VirtualField",
        }
        for name, virtual_field in _virtual_fields_for(model_class).items()
        if virtual_field.show_in_detail
    ]


def virtual_field_choices(model_class, purpose):
    """``(name, verbose_name)`` pairs of virtual fields for a field picker.

    ``purpose`` is "detail" (shown as a table column), "grouping" (has
    choices, so values can be grouped) or "numeric" (computed number, so it can
    be summed or averaged).
    """
    numeric_types = (DecimalField, FloatField, IntegerField)
    choices = []
    for name, virtual_field in _virtual_fields_for(model_class).items():
        if purpose == "detail":
            suitable = virtual_field.show_in_detail
        elif purpose == "grouping":
            suitable = bool(virtual_field.choices)
        else:
            suitable = isinstance(virtual_field.output_field, numeric_types)
        if suitable:
            choices.append((name, str(virtual_field.verbose_name)))
    return choices


def get_virtual_field(model_class, field_name):
    """Return the VirtualField for field_name on model_class, or None."""
    return _virtual_fields_for(model_class).get(field_name)


def is_duration_virtual_field(model_class, field_name):
    """True if field_name is a registered virtual field whose annotation
    produces a DurationField (timedelta) value — e.g. "days_open", as
    opposed to a date/datetime-producing virtual field like "close_month"."""
    virtual_field = get_virtual_field(model_class, field_name)
    return virtual_field is not None and isinstance(
        virtual_field.output_field, DurationField
    )


def annotate_virtual_fields(queryset, model_class, field_names):
    """Annotate queryset with any virtual fields referenced in field_names.

    Safe to call with a mix of real and virtual field names — only the
    virtual ones (present in the registry) get annotated; unknown/real names
    are ignored here and resolved normally by the ORM.
    """
    virtual_fields = _virtual_fields_for(model_class)
    to_annotate = {
        name: virtual_fields[name].annotation
        for name in field_names
        if name in virtual_fields
    }
    if to_annotate:
        queryset = queryset.annotate(**to_annotate)
    return queryset


def resolve_report_field(model_class, field_name):
    """Resolve a field name (optionally one level of "relation__field") on model_class.

    Supports exactly one level of forward FK/OneToOne traversal, e.g.
    "relation__field" resolves to the related model's field through
    the report model's "relation" foreign key. Also resolves registered virtual fields (e.g.
    "days_open"), returning a VirtualField in place of a real Django Field.
    Raises FieldDoesNotExist if the field, or the relation it traverses,
    isn't a real forward relation field and isn't a registered virtual field.
    """
    virtual_field = get_virtual_field(model_class, field_name)
    if virtual_field is not None:
        return virtual_field
    if "__" in field_name:
        relation_name, remote_name = field_name.split("__", 1)
        if "__" in remote_name:
            raise FieldDoesNotExist(
                f"Related field traversal is limited to one level: '{field_name}'"
            )
        relation_field = model_class._meta.get_field(relation_name)
        if not isinstance(relation_field, (ForeignKey, OneToOneField)):
            raise FieldDoesNotExist(
                f"'{relation_name}' is not a forward relation on {model_class.__name__}"
            )
        return relation_field.related_model._meta.get_field(remote_name)
    return model_class._meta.get_field(field_name)


def coerce_virtual_filter_value(model_class, field_name, value):
    """Coerce a raw (always-string) filter value to the type a virtual
    field's annotation actually stores at the DB level.

    Currently only DurationField-backed virtual fields need this: the
    filter UI collects a plain number of days (e.g. "3"), but the ORM
    requires an actual timedelta to compare against a DurationField.
    Non-duration virtual fields, or non-virtual fields, are returned as-is.
    """
    if not is_duration_virtual_field(model_class, field_name):
        return value
    try:
        return timedelta(days=float(value))
    except (TypeError, ValueError):
        return value


def parse_in_operator_value(value):
    """Parse an 'in' filter value from a comma-separated or JSON-list string into a list."""
    if isinstance(value, list):
        return value
    value = (value or "").strip()
    if not value:
        return []
    if value.startswith("[") and value.endswith("]"):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
        except (json.JSONDecodeError, TypeError):
            pass
    return [v.strip() for v in value.split(",") if v.strip()]


# Operators that need no value input (same set the list filter uses)
# Report-only date operators (the list filter does not offer these): calendar
# periods before and after today, as (key, label). They need no value input.
REPORT_DATE_OPERATORS = (
    ("last_7_days", _("Last 7 Days")),
    ("last_30_days", _("Last 30 Days")),
    ("last_90_days", _("Last 90 Days")),
    ("next_7_days", _("Next 7 Days")),
    ("next_30_days", _("Next 30 Days")),
    ("next_90_days", _("Next 90 Days")),
    ("last_week", _("Last Week")),
    ("next_week", _("Next Week")),
    ("last_month", _("Last Month")),
    ("next_month", _("Next Month")),
    ("this_quarter", _("This Quarter")),
    ("last_quarter", _("Last Quarter")),
    ("next_quarter", _("Next Quarter")),
    ("last_year", _("Last Year")),
    ("next_year", _("Next Year")),
)

# "Is Me": a user field equals the person viewing the report ("My ...").
CURRENT_USER_OPERATOR = "is_me"

NO_VALUE_OPERATORS = (
    "isnull",
    "isnotnull",
    "today",
    "yesterday",
    "this_week",
    "this_month",
    "this_year",
    "this_fiscal_period",
    "this_fiscal_quarter",
    "this_fiscal_year",
    *(key for key, _label in REPORT_DATE_OPERATORS),
    CURRENT_USER_OPERATOR,
)


def get_report_date_bounds(operator):
    """Inclusive ``(start, end)`` dates for a report-only date operator, or
    ``(None, None)`` when `operator` is not one of them."""
    # Standard library imports
    from calendar import monthrange
    from datetime import date

    # First party imports (Horilla)
    from horilla.utils import timezone

    today = timezone.localdate()

    def month_start(year, month):
        year += (month - 1) // 12
        month = (month - 1) % 12 + 1
        return date(year, month, 1)

    def month_end(year, month):
        start = month_start(year, month)
        return start.replace(day=monthrange(start.year, start.month)[1])

    def quarter(shift):
        year, index = divmod(today.year * 4 + (today.month - 1) // 3 + shift, 4)
        first_month = index * 3 + 1
        return month_start(year, first_month), month_end(year, first_month + 2)

    days = {
        "last_7_days": (-7, -1),
        "last_30_days": (-30, -1),
        "last_90_days": (-90, -1),
        "next_7_days": (1, 7),
        "next_30_days": (1, 30),
        "next_90_days": (1, 90),
    }
    if operator in days:
        a, b = days[operator]
        return today + timedelta(days=a), today + timedelta(days=b)
    week_start = today - timedelta(days=today.weekday())
    if operator == "last_week":
        return week_start - timedelta(days=7), week_start - timedelta(days=1)
    if operator == "next_week":
        return week_start + timedelta(days=7), week_start + timedelta(days=13)
    if operator == "last_month":
        return (
            month_start(today.year, today.month - 1),
            month_end(today.year, today.month - 1),
        )
    if operator == "next_month":
        return (
            month_start(today.year, today.month + 1),
            month_end(today.year, today.month + 1),
        )
    if operator in ("this_quarter", "last_quarter", "next_quarter"):
        return quarter(
            {"this_quarter": 0, "last_quarter": -1, "next_quarter": 1}[operator]
        )
    if operator == "last_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if operator == "next_year":
        return date(today.year + 1, 1, 1), date(today.year + 1, 12, 31)
    return None, None


def get_report_filter_field_type(model_class, field_name):
    """Return the list-filter field type key ("text", "number", "date", "choice",
    "foreignkey", ...) for a report field, including one-level related paths."""
    # First party imports (Horilla)
    from horilla.utils.choices import FIELD_TYPE_MAP

    try:
        field = resolve_report_field(model_class, field_name)
    except Exception:
        return "other"
    if isinstance(field, VirtualField):
        return "number"
    class_name = field.__class__.__name__
    if class_name == "ForeignKey":
        return "foreignkey"
    if getattr(field, "choices", None):
        return "choice"
    if class_name in ("BooleanField", "NullBooleanField"):
        return "boolean"
    return FIELD_TYPE_MAP.get(class_name, "other")


def get_report_filter_operators(model_class, field_name):
    """Operators offered for a report field - identical to the list filter's."""
    # First party imports (Horilla)
    from horilla.contrib.generics.filters import OPERATOR_CHOICES

    field_type = get_report_filter_field_type(model_class, field_name)
    operators = list(OPERATOR_CHOICES.get(field_type, OPERATOR_CHOICES["other"]))
    if field_type in ("date", "datetime"):
        # After the relative dates, before "Is Empty"
        at = next(
            (i for i, (key, _l) in enumerate(operators) if key == "isnull"),
            len(operators),
        )
        operators[at:at] = list(REPORT_DATE_OPERATORS)
    elif field_type == "foreignkey" and _is_user_field(model_class, field_name):
        operators.insert(1, (CURRENT_USER_OPERATOR, _("Is Me")))
    return operators


def _is_user_field(model_class, field_name):
    """True when the field is a foreign key to the user model."""
    # Third-party imports (Django)
    from django.contrib.auth import get_user_model

    try:
        field = resolve_report_field(model_class, field_name)
    except Exception:
        return False
    return isinstance(field, ForeignKey) and field.related_model is get_user_model()


def build_report_filter_q(model_class, field, operator, value):
    """Build the Q for one report filter row, or None when it contributes nothing.

    Supports the same operators as the list filter (not-equals, starts/ends
    with, is empty, between, relative dates) plus the report-only "in".
    """
    # Third-party imports (Django)
    from django.db.models import Q

    # First party imports (Horilla)
    from horilla.contrib.core.services.relative_dates import get_relative_date_bounds

    try:
        field_obj = resolve_report_field(model_class, field)
    except Exception:
        field_obj = None
    is_datetime = field_obj.__class__.__name__ == "DateTimeField"
    is_string = field_obj.__class__.__name__ in (
        "CharField",
        "TextField",
        "EmailField",
        "URLField",
        "SlugField",
    )
    date_lookup = "__date" if is_datetime else ""

    if operator == "isnull":
        if is_string:
            return Q(**{f"{field}__isnull": True}) | Q(**{f"{field}__exact": ""})
        return Q(**{f"{field}__isnull": True})
    if operator == "isnotnull":
        if is_string:
            return ~Q(**{f"{field}__isnull": True}) & ~Q(**{f"{field}__exact": ""})
        return Q(**{f"{field}__isnull": False})

    if operator == CURRENT_USER_OPERATOR:
        # First party imports (Horilla)
        from horilla.contrib.utils.middlewares import get_current_request

        request = get_current_request()
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return Q(pk__in=[])  # nobody is "me": match nothing, not everything
        return Q(**{field: user})

    if operator in NO_VALUE_OPERATORS:  # relative dates
        start, end = get_report_date_bounds(operator)
        if start is None:
            start, end = get_relative_date_bounds(operator)
        if start is None:
            return None
        if start == end:
            return Q(**{f"{field}{date_lookup}": start})
        return Q(
            **{f"{field}{date_lookup}__gte": start, f"{field}{date_lookup}__lte": end}
        )

    if value in (None, ""):
        return None

    if operator == "between":
        parts = [p.strip() for p in str(value).split(",", 1)]
        start = parts[0] if parts else ""
        end = parts[1] if len(parts) > 1 else ""
        kwargs = {}
        if start:
            kwargs[f"{field}{date_lookup}__gte"] = start
        if end:
            kwargs[f"{field}{date_lookup}__lte"] = end
        return Q(**kwargs) if kwargs else None
    if operator == "in":
        return Q(**{f"{field}__in": parse_in_operator_value(value)})
    if operator == "ne":
        return ~Q(**{f"{field}{date_lookup}": value})
    if operator == "exact":
        is_choice_or_fk = bool(getattr(field_obj, "choices", None)) or (
            field_obj.__class__.__name__ == "ForeignKey"
        )
        if is_choice_or_fk:
            values = [v for v in str(value).split(",") if v]
            if len(values) > 1:
                return Q(**{f"{field}__in": values})
        return Q(**{f"{field}{date_lookup}": value})
    if operator in ("gt", "lt", "gte", "lte"):
        return Q(**{f"{field}{date_lookup}__{operator}": value})
    if operator in ("icontains", "istartswith", "iendswith"):
        return Q(**{f"{field}__{operator}": value})
    return None
