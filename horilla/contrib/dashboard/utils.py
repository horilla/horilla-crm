"""Utility functions for dashboard app."""

# Standard library imports
import copy
import json
import logging
import math
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

# Third-party imports (Django)
from django.core.paginator import Paginator
from django.db.models.functions import TruncMonth, TruncQuarter, TruncWeek, TruncYear
from django.utils.encoding import force_str
from django.utils.http import urlencode

from horilla.contrib.generics.formatting import DateTimeFormatter
from horilla.contrib.generics.views.helpers.queryset_utils import (
    apply_conditions,
    get_owned_queryset,
    get_viewable_queryset,
)
from horilla.contrib.process.approvals.mixin_extensions import (
    exclude_pending_approval_records,
)
from horilla.contrib.process.reviews.list_visibility import (
    exclude_pending_review_records,
)
from horilla.contrib.utils.methods import (
    format_date_pattern,
    get_section_info_for_model,
)
from horilla.contrib.utils.middlewares import _thread_local

# First party imports (Horilla)
from horilla.db.models import (
    Avg,
    Case,
    Count,
    DateField,
    IntegerField,
    Max,
    Min,
    Q,
    Sum,
    Value,
    When,
)
from horilla.utils import timezone
from horilla.utils.date_ranges import (
    DATE_RANGE_KEYS,
    get_calendar_period,
    get_preset_date_bounds,
)
from horilla.utils.text import slugify
from horilla.utils.translation import get_language_bidi
from horilla.utils.translation import gettext as _

# Local imports
from .field_choice_helpers import NUMBER_RANGE, get_grouping_label

logger = logging.getLogger(__name__)


def is_valid_date_range(value, date_from=None, date_to=None):
    """Return True if value is a valid date_range (including 'custom' when date_from or date_to given)."""
    if value in (None, "", "all"):
        return True
    if str(value) == "custom":
        return bool(date_from or date_to)
    return str(value) in DATE_RANGE_KEYS


def parse_date_param(value):
    """Parse YYYY-MM-DD string to date; return None if invalid or empty.
    Only accepts exactly 10-character YYYY-MM-DD (rejects trailing junk)."""
    if not value:
        return None
    s = str(value).strip()
    if len(s) != 10:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def get_date_field_for_model(model_class):
    """Get the first date field from model."""
    for field in model_class._meta.fields:
        if field.get_internal_type() in ["DateField", "DateTimeField"]:
            return field.name
    return None


def _custom_dates_invalid(date_from_raw, date_to_raw, parsed_from, parsed_to):
    """Return True if any supplied custom date param failed to parse (invalid format)."""
    had_from = date_from_raw is not None and str(date_from_raw).strip()
    had_to = date_to_raw is not None and str(date_to_raw).strip()
    return (had_from and parsed_from is None) or (had_to and parsed_to is None)


def validate_custom_date_params(date_range, date_from, date_to):
    """If date_range is 'custom' and any of date_from/date_to is invalid, return (None, None, None).
    Otherwise return (date_range, date_from, date_to). For valid custom range, date_from/date_to
    are returned as date objects so templates never display raw input."""
    if date_range != "custom" or (not date_from and not date_to):
        return (date_range, date_from, date_to)
    parsed_from = parse_date_param(date_from) if date_from else None
    parsed_to = parse_date_param(date_to) if date_to else None
    if _custom_dates_invalid(date_from, date_to, parsed_from, parsed_to):
        return (None, None, None)
    return (date_range, parsed_from, parsed_to)


def get_date_range_context(request):
    """
    Resolve date filter params from the request for dashboard views.
    Returns (date_range, date_from, date_to, date_range_base_url), where
    date_range_base_url is the current path with the existing query string
    minus the date filter params (so templates can append their own).
    """
    date_range = request.GET.get("date_range")
    if date_range == "all":
        date_range = None
    date_from = request.GET.get("date_from")
    date_to = request.GET.get("date_to")
    date_range, date_from, date_to = validate_custom_date_params(
        date_range, date_from, date_to
    )
    if date_range is None:
        date_from = None
        date_to = None

    base_url = request.build_absolute_uri(request.path).split("?")[0]
    query_params = request.GET.copy()
    query_params.pop("date_range", None)
    query_params.pop("date_from", None)
    query_params.pop("date_to", None)
    base_query = query_params.urlencode()
    date_range_base_url = f"{base_url}?{base_query}" if base_query else base_url

    return date_range, date_from, date_to, date_range_base_url


def validate_date_range_request(request):
    """
    Validate date_range, date_from, date_to from request and return resolved values.
    Returns (date_range, date_from, date_to, redirect_url).
    If redirect_url is not None, the view should return redirect(redirect_url).
    Handles: invalid/malformed keys (date_range[]), duplicate keys, invalid dates, junk in dates, empty strings.
    """
    date_range = request.GET.get("date_range")
    date_from = request.GET.get("date_from") or None
    date_to = request.GET.get("date_to") or None
    if date_from == "":
        date_from = None
    if date_to == "":
        date_to = None

    date_range, date_from, date_to = validate_custom_date_params(
        date_range, date_from, date_to
    )
    if date_range is None and request.GET.get("date_range") == "custom":
        date_range = "all"
    if date_range is not None and not is_valid_date_range(
        date_range, date_from=date_from, date_to=date_to
    ):
        date_range = "all"
        date_from = date_to = None
    if date_range is None or date_range == "all":
        date_from = date_to = None

    query_params = request.GET.copy()
    for key in list(query_params.keys()):
        if (
            key in ("date_range", "date_from", "date_to")
            or key.startswith("date_range")
            or key.startswith("date_from")
            or key.startswith("date_to")
        ):
            query_params.pop(key, None)
    if date_range is None or date_range == "all":
        query_params["date_range"] = "all"
    elif date_range == "custom":
        query_params["date_range"] = "custom"
        if date_from is not None:
            query_params["date_from"] = (
                date_from.strftime("%Y-%m-%d")
                if hasattr(date_from, "strftime")
                else str(date_from)
            )
        if date_to is not None:
            query_params["date_to"] = (
                date_to.strftime("%Y-%m-%d")
                if hasattr(date_to, "strftime")
                else str(date_to)
            )
    else:
        query_params["date_range"] = str(date_range)

    date_keys = [
        k
        for k in request.GET.keys()
        if k in ("date_range", "date_from", "date_to")
        or k.startswith("date_range")
        or k.startswith("date_from")
        or k.startswith("date_to")
    ]
    malformed = any(k not in ("date_range", "date_from", "date_to") for k in date_keys)
    cur_dr = request.GET.get("date_range")
    cur_df = request.GET.get("date_from") or ""
    cur_dt = request.GET.get("date_to") or ""
    want_dr = query_params.get("date_range")
    want_df = query_params.get("date_from", "")
    want_dt = query_params.get("date_to", "")
    needs_redirect = (
        malformed or cur_dr != want_dr or cur_df != want_df or cur_dt != want_dt
    )
    if not date_keys and (date_range is None or date_range == "all"):
        needs_redirect = False
    redirect_url = None
    if needs_redirect:
        base_path = request.build_absolute_uri(request.path).split("?")[0]
        redirect_url = base_path + (
            "?" + query_params.urlencode() if query_params else ""
        )

    return redirect_url


def apply_date_range_to_queryset(
    queryset, model_class, date_range=None, date_from=None, date_to=None
):
    """Filter queryset by date range: either a named preset (today, this_week, ...) or custom
    start/end (at least one required for custom).
    If custom range is requested but any date param is invalid, returns unfiltered queryset (all data).
    """
    date_field = get_date_field_for_model(model_class)
    if not date_field:
        return queryset

    if str(date_range) in DATE_RANGE_KEYS:
        start, end = get_preset_date_bounds(date_range, timezone.localdate())
        return queryset.filter(
            **{f"{date_field}__date__gte": start, f"{date_field}__date__lte": end}
        )

    if date_range == "custom" or date_from is not None or date_to is not None:
        date_from_raw = date_from
        date_to_raw = date_to
        if date_from is not None and not hasattr(date_from, "year"):
            date_from = parse_date_param(date_from)
        if date_to is not None and not hasattr(date_to, "year"):
            date_to = parse_date_param(date_to)
        if date_range == "custom" and _custom_dates_invalid(
            date_from_raw, date_to_raw, date_from, date_to
        ):
            return queryset
        if date_from is None and date_to is None:
            return queryset
        if date_from is not None:
            queryset = queryset.filter(**{f"{date_field}__date__gte": date_from})
        if date_to is not None:
            queryset = queryset.filter(**{f"{date_field}__date__lte": date_to})
        return queryset
    return queryset


def apply_request_date_range(queryset, model_class, request):
    """Apply the ``date_range`` / ``date_from`` / ``date_to`` GET params to a queryset.

    Only a known preset or ``custom`` filters; anything else (missing, ``all``,
    unknown) returns the queryset unchanged. ``date_from`` and ``date_to`` are
    only read for ``custom``.
    """
    date_range = request.GET.get("date_range")
    if not date_range or (
        str(date_range) not in DATE_RANGE_KEYS and date_range != "custom"
    ):
        return queryset
    is_custom = date_range == "custom"
    return apply_date_range_to_queryset(
        queryset,
        model_class,
        date_range,
        date_from=request.GET.get("date_from") if is_custom else None,
        date_to=request.GET.get("date_to") if is_custom else None,
    )


def filtered_list_url(model_class, conditions, extra_params=None, any_of=None):
    """
    URL of ``model_class``'s list page with ``conditions`` applied as filters.

    ``conditions`` is a list of tuples: ``(field, operator, value)`` for an
    ordinary filter, e.g. ``("stage__stage_type", "exact", "open")``, or
    ``(field, "between", start, end)`` for a date range. Used so a home-page KPI
    opens the list narrowed to the records it counted.

    ``any_of`` is a list of ``(field, operator, value)`` rows of which at least one
    must match, for a record that can belong to a user through several fields. The
    filter engine reads rows left to right, so they go first and are joined with OR;
    every ordinary condition after them must also match.
    """
    any_of = list(any_of or [])
    # (condition, how it joins the rows before it); the first row's join is ignored
    rows = [(row, "OR" if i else "AND") for i, row in enumerate(any_of)]
    rows += [(condition, "AND") for condition in conditions]

    section_info = get_section_info_for_model(model_class)
    params = [("section", section_info["section"]), ("apply_filter", "true")]
    params += list((extra_params or {}).items())
    has_range = any(len(condition) == 4 for condition, _logic in rows)
    for condition, logic in rows:
        field, operator = condition[0], condition[1]
        is_range = len(condition) == 4
        params += [
            ("field", field),
            ("operator", operator),
            ("value", "" if is_range else condition[2]),
        ]
        if has_range:
            # start/end values are matched to filter rows by position
            params += [
                ("start_value", condition[2] if is_range else ""),
                ("end_value", condition[3] if is_range else ""),
            ]
        if len(any_of) > 1:
            params.append(("logic", logic))
    return f"{section_info['url']}?{urlencode(params)}"


_NOT_SPECIAL = object()

# Operators that take no value (the list page reads them the same way)
# Windows around today for date conditions. ``in_the_past`` and
# ``until_next_7_days`` have no start, so records long overdue are included.
WINDOW_DATE_OPERATORS = (
    "next_7_days",
    "next_30_days",
    "last_7_days",
    "last_30_days",
    "last_6_months",
    "in_the_past",
    "until_next_7_days",
)


def _window_bounds(operator, today):
    """Inclusive ``(start, end)`` of a window around ``today``."""
    day = timedelta(days=1)
    if operator in ("next_7_days", "next_30_days"):
        return today, today + int(operator.split("_")[1]) * day
    if operator in ("last_7_days", "last_30_days"):
        return today - int(operator.split("_")[1]) * day, today
    if operator == "last_6_months":
        # the current month and the five before it
        return (
            get_calendar_period("month", today, shift=-5)[0],
            get_calendar_period("month", today)[1],
        )
    if operator == "in_the_past":
        return date.min, today - day
    return date.min, today + 7 * day  # until_next_7_days


NO_VALUE_CONDITION_OPERATORS = (
    "isnull",
    "isnotnull",
    "is_null",
    "is_not_null",
    "today",
    "yesterday",
    "this_week",
    "this_month",
    "this_year",
    "this_fiscal_period",
    "this_fiscal_quarter",
    "this_fiscal_year",
    *WINDOW_DATE_OPERATORS,
)


def _special_condition_q(model, condition):
    """
    ``Q`` for the conditions the Add Component form offers but
    ``apply_conditions`` does not read: relative dates (This Month...), Between,
    and Equals or Not Equals with several chosen values (Owner = A or B). They are
    built by the list page's own filter, so a component and the list it links to
    agree.

    Returns ``None`` for one that has to be skipped, ``_NOT_SPECIAL`` for any
    other condition.
    """
    # First party imports (Horilla): the filter imports lazily, as the picker does
    from horilla.contrib.generics.filters import (
        RELATIVE_DATE_OPERATORS,
        HorillaFilterSet,
    )
    from horilla.contrib.generics.related_fields import resolve_field_path

    field, operator = condition.field, condition.operator
    value = condition.value or ""
    # only its Q builders are used, so the queryset it wants can be empty
    list_filter = HorillaFilterSet(queryset=model._base_manager.none())
    field_obj = resolve_field_path(model, field)
    if field_obj is None:  # custom fields and the like: apply_conditions knows them
        return _NOT_SPECIAL

    if operator in WINDOW_DATE_OPERATORS:
        start, end = _window_bounds(operator, timezone.localdate())
        if field_obj.get_internal_type() == "DateTimeField":
            field = f"{field}__date"
        return Q(**{f"{field}__gte": start, f"{field}__lte": end})
    if operator in RELATIVE_DATE_OPERATORS:
        return list_filter._relative_date_q(model, field, operator)
    if operator == "between":
        start, _separator, end = value.partition(",")
        return list_filter._build_row_q(
            model, field, operator, 0, [], [start.strip()], [end.strip()]
        )
    is_choice_or_relation = bool(field_obj.choices) or field_obj.is_relation
    if operator in ("exact", "ne") and "," in value and is_choice_or_relation:
        values = [item.strip() for item in value.split(",") if item.strip()]
        if not values:
            return None
        chosen = Q(**{f"{field}__in": values})
        return ~chosen if operator == "ne" else chosen
    return _NOT_SPECIAL


# The value a user field's condition holds for "whoever is looking at the dashboard"
# (Owner is Current User), so one component shows each viewer their own records.
CURRENT_USER = "__me__"


def resolve_current_user(value):
    """
    ``value`` with the Current User marker replaced by the id of the signed-in user.
    Without a signed-in user it becomes an id nobody has, so a condition meant for
    "my" records never falls back to showing everyone's.
    """
    if CURRENT_USER not in (value or ""):
        return value
    user = getattr(getattr(_thread_local, "request", None), "user", None)
    user_id = str(user.pk) if getattr(user, "is_authenticated", False) else "0"
    return ",".join(
        user_id if part.strip() == CURRENT_USER else part for part in value.split(",")
    )


def with_current_user(conditions):
    """``conditions`` as a list, those on Current User holding the viewer's id."""
    resolved = []
    for condition in conditions:
        if CURRENT_USER in (condition.value or ""):
            condition = copy.copy(condition)
            condition.value = resolve_current_user(condition.value)
        resolved.append(condition)
    return resolved


def _condition_queryset(queryset, condition):
    """``queryset`` narrowed by one condition (unchanged when it is skipped)."""
    special = _special_condition_q(queryset.model, condition)
    if special is _NOT_SPECIAL:
        return apply_conditions(queryset, [condition])
    if special is None:
        return queryset
    try:
        return queryset.filter(special)
    except Exception:
        logger.exception("Could not apply condition %s", condition.field)
        return queryset


def apply_component_conditions(queryset, conditions):
    """
    Apply a component's conditions to ``queryset``, joined by their
    ``logical_operator``.

    Conditions are joined left to right, the way the list page joins its filter
    rows: a condition's ``logical_operator`` (``"and"`` or ``"or"``) says how it
    joins the ones before it, and the first one's is ignored. Each condition is
    applied by ``apply_conditions`` (value types, related fields, custom fields) or,
    for the ones it does not read, by the list page's filter. With an OR, the
    records each condition matches are combined by primary key.
    """
    conditions = with_current_user(conditions)
    if not any(
        str(condition.logical_operator or "").lower() == "or"
        for condition in conditions[1:]
    ):
        for condition in conditions:
            queryset = _condition_queryset(queryset, condition)
        return queryset

    model = queryset.model
    combined = None
    for condition in conditions:
        matching = _condition_queryset(model._base_manager.all(), condition)
        if not matching.query.where:
            continue  # skipped (no value, bad value): it takes no part in the join
        condition_q = Q(pk__in=matching.values("pk"))
        if combined is None:
            combined = condition_q
        elif str(condition.logical_operator or "").lower() == "or":
            combined |= condition_q
        else:
            combined &= condition_q
    return queryset if combined is None else queryset.filter(combined)


def component_filter_rows(conditions):
    """
    ``(field, operator, value, join)`` rows for a component's conditions, as the
    list page's filter reads them. ``join`` is how the row joins the ones before it
    (``"AND"``/``"OR"``). Rows ``apply_component_conditions`` skips (no value) are
    left out, so the list shows the records the component counted.
    """
    rows = []
    for condition in with_current_user(conditions):
        no_value = condition.operator in NO_VALUE_CONDITION_OPERATORS
        if not condition.value and not no_value:
            continue
        join = "AND"
        if rows and str(condition.logical_operator or "").lower() == "or":
            join = "OR"
        operator, value = condition.operator, condition.value
        if operator == "equals":
            operator = "exact"
        elif operator in WINDOW_DATE_OPERATORS:
            # The list page has no such operator: give it the dates themselves
            start, end = _window_bounds(operator, timezone.localdate())
            operator = "between"
            value = f"{'' if start == date.min else start},{end}"
        rows.append((condition.field, operator, value, join))
    return rows


def component_filter_url(section_info, conditions, extra_conditions=None):
    """
    URL of the list page showing the records a dashboard component counted.

    ``conditions`` are the component's own conditions, joined by their
    ``logical_operator``. ``extra_conditions`` are ``(field, operator, value)``
    rows that must also match (the clicked chart slice); the filter reads rows left
    to right, so they go last and apply to the whole of the conditions before them.
    """
    rows = component_filter_rows(conditions)
    # a null group key used to go out as the text "None"; keep that
    rows += [
        (field, op, "None" if value is None else value, "AND")
        for field, op, value in extra_conditions or []
    ]

    params = [("section", section_info["section"])]
    if rows:
        params.append(("apply_filter", "true"))
    has_range = any(operator == "between" for _field, operator, _v, _j in rows)
    for field, operator, value, _join in rows:
        is_range = operator == "between"
        params += [
            ("field", field),
            ("operator", operator),
            ("value", "" if is_range else value),
        ]
        if has_range:
            # start/end values are matched to filter rows by position
            start, _separator, end = str(value).partition(",")
            params += [
                ("start_value", start.strip() if is_range else ""),
                ("end_value", end.strip() if is_range else ""),
            ]
    if any(join == "OR" for *_row, join in rows):
        params += [("logic", join) for *_row, join in rows]
    return f"{section_info['url']}?{urlencode(params)}"


def stage_ids(model_class, stage_type):
    """Comma-separated ids of the stages of one type, for a Stage filter.

    The list's filter form only knows the model's own fields, so a related path
    like ``stage__stage_type`` would not show up in the form; ``stage`` does.
    """
    stage_model = model_class._meta.get_field("stage").related_model
    ids = stage_model.objects.filter(stage_type=stage_type).values_list("pk", flat=True)
    return ",".join(str(pk) for pk in ids)


def ratio_chart_data(numerator, divisor, numerator_name, divisor_name):
    """
    ``numerator`` chart data divided, group by group, by ``divisor``'s (groups are matched
    by label; a group the divisor lacks or has 0 for is left out), biggest first.
    None when either is not a plain one-value-per-group chart.
    """
    if not numerator or not divisor or not numerator.get("labels"):
        return None
    below = dict(zip(divisor.get("labels") or [], divisor.get("data") or []))
    rows = [
        (label, round(float(value) / float(below[label]), 2), url)
        for label, value, url in zip(
            numerator["labels"],
            numerator["data"],
            numerator.get("urls") or [None] * len(numerator["labels"]),
        )
        if below.get(label)
    ]
    if not rows:
        return None
    rows.sort(key=lambda row: row[1], reverse=True)
    label_field = f"{numerator_name} ÷ {divisor_name}"
    return {
        **numerator,
        "labels": [row[0] for row in rows],
        "data": [row[1] for row in rows],
        "urls": [row[2] for row in rows],
        "labelField": label_field,
        "x_axis_label": label_field,
    }


def group_text(value):
    """
    The text a chart shows for a group that has no name of its own: a date in the
    user's calendar, a yes/no value or an empty one in their language.
    """
    if value is None:
        return _("None")
    if isinstance(value, bool):
        return _("True") if value else _("False")
    if isinstance(value, date) and not isinstance(value, datetime):
        return format_chart_date(value, "%Y-%m-%d")
    return force_str(value)


def metric_aggregate(metric):
    """Aggregate for a metric such as ``sum__amount``: sum/average/min/max of a field, else a count."""
    aggregates = {"sum": Sum, "average": Avg, "min": Min, "max": Max}
    kind, _separator, field_name = (metric or "").partition("__")
    if kind in aggregates and field_name:
        return aggregates[kind](field_name)
    return Count("id")


def component_aggregate(component):
    """Aggregate a chart component's Y axis asks for: a count, or sum/average/min/max of a field."""
    return metric_aggregate(component.y_axis_metric_type)


def bucket_bounds(day, period):
    """
    Inclusive ``(first_day, last_day)`` of the week, month, quarter or year that
    ``day`` falls in, in the calendar the user reads dates in.

    Asked of the datetime formatter, so a calendar extension such as Jalali gives
    its own weeks (Saturday to Friday), months, quarters and years. Plain
    Gregorian bounds when the formatter has none for the period.
    """
    return get_calendar_period(period, day)


def _bucket_start(day, period):
    """The first day of the week, month, quarter or year that ``day`` falls in."""
    return bucket_bounds(day, period)[0]


def _uses_calendar_buckets(period, day):
    """
    Whether the user's calendar cuts ``period`` differently from the database's
    Gregorian ``Trunc`` functions, so the periods have to be built here.
    """
    return bucket_bounds(day, period) != DateTimeFormatter().period_bounds(period, day)


def _bucket_label(start, period):
    """The chart label of the period beginning on ``start``."""
    if period == "week":
        return format_chart_date(start, "%d %b")
    if period == "month":
        return format_chart_date(start, "%b %Y")
    if period == "quarter":
        return format_chart_quarter(start)
    return format_chart_date(start, "%Y")


def _calendar_bucket_totals(queryset, field_name, period, aggregate):
    """
    ``{first_day: aggregate}`` for each period of the user's calendar, built with
    one query: every record is put in the period its date falls in, then the
    aggregate is taken per period. Used instead of ``Trunc`` when the calendar's
    periods are not the Gregorian ones. Also returns the first and last day found.
    """
    field = queryset.model._meta.get_field(field_name)
    is_datetime = field.get_internal_type() == "DateTimeField"
    dated = queryset.filter(**{f"{field_name}__isnull": False})
    edges = dated.aggregate(first=Min(field_name), last=Max(field_name))
    if edges["first"] is None:
        return {}, None, None
    first, last = edges["first"], edges["last"]
    if is_datetime:
        first, last = timezone.localtime(first).date(), timezone.localtime(last).date()

    lookup = f"{field_name}__date__range" if is_datetime else f"{field_name}__range"
    periods = []
    cursor = _bucket_start(first, period)
    while cursor <= last:
        start, end = bucket_bounds(cursor, period)
        periods.append((start, end))
        cursor = end + timedelta(days=1)

    which = Case(
        *[When(**{lookup: (start, end)}, then=Value(start)) for start, end in periods],
        output_field=DateField(),
    )
    rows = (
        dated.annotate(bucket_start=which)
        .filter(bucket_start__isnull=False)
        .values("bucket_start")
        .annotate(value=aggregate)
    )
    return {row["bucket_start"]: row["value"] or 0 for row in rows}, first, last


def date_bucket_series(queryset, field_name, period, aggregate, since=None, until=None):
    """
    ``aggregate`` of ``queryset`` for each week, month, quarter or year of a date
    field, as ``[{"label", "value", "start", "end"}, ...]`` oldest first. Periods
    with no record between the first and the last are included with 0, so a line
    does not skip them; ``since`` and ``until`` widen that range. Records without a
    date are left out.

    The periods follow the user's calendar: with the Jalali calendar a month is a
    Shamsi month and not the Gregorian one.
    """
    if _uses_calendar_buckets(period, timezone.localdate()):
        totals, first, last = _calendar_bucket_totals(
            queryset, field_name, period, aggregate
        )
        days = [day for day in (first, last, since, until) if day]
        if not totals and not (since and until):
            return []
    else:
        truncate = {
            "week": TruncWeek,
            "month": TruncMonth,
            "quarter": TruncQuarter,
            "year": TruncYear,
        }[period]
        rows = (
            queryset.filter(**{f"{field_name}__isnull": False})
            .annotate(bucket_start=truncate(field_name))
            .values("bucket_start")
            .annotate(value=aggregate)
            .order_by("bucket_start")
        )
        totals = {}
        for row in rows:
            start = row["bucket_start"]
            totals[start.date() if isinstance(start, datetime) else start] = (
                row["value"] or 0
            )
        days = list(totals) + [day for day in (since, until) if day]
        if not totals and not (since and until):
            return []

    series = []
    cursor, last = _bucket_start(min(days), period), _bucket_start(max(days), period)
    while cursor <= last:
        end = bucket_bounds(cursor, period)[1]
        series.append(
            {
                "label": _bucket_label(cursor, period),
                "value": float(totals.get(cursor, 0)),
                "start": cursor,
                "end": end,
            }
        )
        cursor = end + timedelta(days=1)
    return series


def _window_range(conditions, field_name):
    """
    ``(since, until)`` of a date window condition (Last 6 Months...) on ``field_name``,
    so a chart of its months also shows the ones with no record. ``(None, None)``
    when there is none, or it has no start (In the Past).
    """
    for condition in conditions:
        if (
            condition.field == field_name
            and condition.operator in WINDOW_DATE_OPERATORS
        ):
            start, end = _window_bounds(condition.operator, timezone.localdate())
            if start != date.min:
                return start, end
    return None, None


def date_bucket_chart_data(queryset, component, conditions, field_name, period):
    """
    Chart data (labels, values, list links) of a component that groups a date field
    by week, month, quarter or year; None when there is nothing to show. Each period
    links to the list of its own dates, besides the component's conditions.
    """
    since, until = _window_range(conditions, field_name)
    series = date_bucket_series(
        queryset, field_name, period, component_aggregate(component), since, until
    )
    if not series:
        return None
    section_info = get_section_info_for_model(queryset.model)
    return {
        "labels": [row["label"] for row in series],
        "data": [row["value"] for row in series],
        "urls": [
            component_filter_url(
                section_info,
                conditions,
                [
                    (
                        field_name,
                        "between",
                        f"{row['start'].isoformat()},{row['end'].isoformat()}",
                    )
                ],
            )
            for row in series
        ],
        "labelField": get_grouping_label(queryset.model, f"{field_name}:{period}"),
    }


def number_range_chart_data(queryset, component, conditions, field_name, bands=5):
    """
    Chart data of a component that groups a number field into ranges: up to ``bands``
    equal ranges between the lowest and highest value, with a round width (1, 2 or 5
    times a power of ten). Each range links to the list of its own values, besides the
    component's conditions. ``None`` when no record has a value.
    """
    bounds = queryset.aggregate(low=Min(field_name), high=Max(field_name))
    if bounds["low"] is None:
        return None
    low, high = float(bounds["low"]), float(bounds["high"])
    magnitude = 10 ** math.floor(math.log10(max((high - low) / bands, 1e-9)))
    width = next(
        m * magnitude for m in (1, 2, 5, 10) if m * magnitude * bands >= high - low
    )
    first = math.floor(low / width) * width
    count = int((high - first) // width) + 1
    edges = [first + index * width for index in range(count + 1)]

    band = Case(
        *[
            When(
                **{f"{field_name}__gte": edges[i], f"{field_name}__lt": edges[i + 1]},
                then=Value(i),
            )
            for i in range(count)
        ],
        output_field=IntegerField(),
    )
    totals = {
        row["band"]: float(row["value"] or 0)
        for row in queryset.filter(**{f"{field_name}__isnull": False})
        .annotate(band=band)
        .values("band")
        .annotate(value=component_aggregate(component))
    }
    # In a right-to-left page "0 - 20K" would be drawn as "20K - 0" without this mark
    mark = "\u200e" if get_language_bidi() else ""
    section_info = get_section_info_for_model(queryset.model)
    return {
        "labels": [
            f"{mark}{format_compact_number(edges[i])} - {format_compact_number(edges[i + 1])}"
            for i in range(count)
        ],
        "data": [totals.get(i, 0.0) for i in range(count)],
        "urls": [
            component_filter_url(
                section_info,
                conditions,
                [(field_name, "gte", edges[i]), (field_name, "lt", edges[i + 1])],
            )
            for i in range(count)
        ],
        "labelField": get_grouping_label(
            queryset.model, f"{field_name}:{NUMBER_RANGE}"
        ),
    }


def hide_pending_records(queryset):
    """
    Leave out the records waiting for approval or review, as the lists and the
    home cards do, so a component counts what the list it links to shows.
    """
    return exclude_pending_review_records(exclude_pending_approval_records(queryset))


def format_chart_date(value, fmt):
    """
    Format a date for a chart label or description with the active calendar.

    Goes through the datetime formatter (see ``format_date_pattern``), so
    extensions such as Jalali apply; otherwise this is plain ``strftime``.

    Why not ``format_datetime_value``: that helper always formats with the
    user's (or company's) saved date format, e.g. ``18-12-2026``. Chart axes and
    descriptions need a short layout chosen by the caller, e.g. ``Dec 2026`` or
    ``18 Dec``, so the pattern is passed in and ``format_date`` is called directly.
    """
    return format_date_pattern(value, fmt)


def format_chart_quarter(value):
    """
    The quarter label of a date, e.g. ``Q1 2026``, in the active calendar.

    The month and the year are read back from the formatter, so a Jalali user
    gets the Jalali quarter and year. Persian digits are read by ``int``.
    """
    month = int(format_date_pattern(value, "%m"))
    return f"Q{(month - 1) // 3 + 1} {format_date_pattern(value, '%Y')}"


def format_compact_number(value):
    """Format a number for a KPI card: 12477385.3 -> "12.48M", 7190 -> "7.19K"."""
    number = float(value or 0)
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(number) >= limit:
            return f"{number / limit:.2f}{suffix}"
    return f"{number:,.0f}"


def build_grouped_chart(
    queryset,
    field,
    title,
    chart_type,
    label,
    value_field=None,
    extra_params=None,
    limit=None,
    url_for=None,
    scopes=None,
):
    """
    Build a home-page chart dict grouping ``queryset`` by ``field``.

    Counts rows per group, or sums ``value_field`` when given. Each slice links
    to the list view filtered on that value. ``extra_params`` is an optional
    callable ``(group_value) -> dict`` adding query parameters to each link (e.g.
    which tab to open). ``url_for`` is an optional callable ``(group_value) -> url``
    that replaces the link entirely, for a chart whose slices must carry more
    filters (``generator.list_url`` adds the owner filter on My Dashboard).
    ``scopes`` is where the chart is shown (see ``DefaultDashboardGenerator``).
    Returns None when there is no data.
    """
    aggregate = Sum(value_field) if value_field else Count("id")
    rows = queryset.values(field).annotate(total=aggregate).order_by("-total")
    rows = [row for row in rows if row["total"]]
    if limit:
        rows = rows[:limit]
    if not rows:
        return None
    section = get_section_info_for_model(queryset.model)
    if url_for:
        urls = [url_for(row[field]) for row in rows]
    else:
        urls = [
            f"{section['url']}?"
            + urlencode(
                {
                    "section": section["section"],
                    "apply_filter": "true",
                    "field": field,
                    "operator": "exact",
                    "value": row[field] or "",
                    **(extra_params(row[field]) if extra_params else {}),
                }
            )
            for row in rows
        ]
    return {
        "title": title,
        "type": chart_type,
        "data": {
            "labels": [row[field] or _("Unknown") for row in rows],
            "data": [
                float(row["total"]) if value_field else row["total"] for row in rows
            ],
            "urls": urls,
            "labelField": label,
        },
        "scopes": scopes,
    }


# The home dashboards (see ``scopes.py``) a component can be shown on. Admin and
# Manager always show the same components, so a component with no ``scopes`` of its
# own is shown on those two; add ``"my"`` (``SHARED_SCOPES``) to share it with My.
TEAM_SCOPES = ["admin", "manager"]
SHARED_SCOPES = ["admin", "manager", "my"]


class DefaultDashboardGenerator:
    """
    Simple dashboard generator for specific predefined models.

    Each ``extra_models`` entry may include:

    - ``chart_func``: a single callable ``(generator, queryset, model_info) -> dict``,
      or a list/tuple of such callables (multiple charts per registration).
    - ``table_func``: a single callable ``(generator, model_info) -> dict``, or a
      list/tuple of such callables (multiple tables per registration).
    - ``kpi_func``: optional callable or list of callables
      ``(generator, model_info) -> dict | list[dict] | None``. Use
      ``generator.get_queryset(model)`` then any filters, ``.count()``,
      ``.aggregate(...)``, etc. Each dict needs ``title`` and ``value``. Optional:
      ``icon``, ``color`` or ``color_style``, ``url``, ``section``. Display
      formatting is inferred from ``value`` (ints → whole numbers, floats/Decimal →
      decimals, str → plain text) unless you override with ``type``:
      ``count`` | ``decimal`` | ``text``.
    - ``always_chart``: if True the charts are built even when the user has no
      records of the model (for charts that read something else, like targets).
    - ``own_data``: if True the registration skips the model permission check,
      because its functions only read what belongs to the user (their pending
      approvals, their bookings).
    - ``chart_titles``: optional list of titles, one per ``chart_func``, shown on
      the empty-state card when the model has no records (falls back to
      ``"<name> (<n>)"`` when missing).
    - ``chart_keys`` / ``table_keys``: optional lists of stable names, one per
      ``chart_func`` / ``table_func`` (like ``chart_titles``). A KPI dict carries its
      own ``key``. The home page layouts refer to components by these keys; a
      component without one falls back to a key made from its title.
    - ``scopes``: optional list of home dashboards (``admin``, ``manager``, ``my``)
      the registration is built for, and the default for its components. Without
      it the registration is built everywhere and its components default to
      ``TEAM_SCOPES``: Admin and Manager (they show the same components), so My,
      a personal page, only shows what is shared with it. ``["my"]`` makes the whole
      registration My-only (a user's own approvals, bookings).
    - A component can set its own ``scopes`` to say where it is shown, usually
      ``SHARED_SCOPES`` to put it on all three: a ``"scopes"`` entry in the KPI, chart
      or table dict it returns. (The empty card of a chart with no records is made
      without calling the chart, so it follows the registration's scopes.)

    The home page can be built for a ``scope`` (see ``scopes.py``): the generator
    then reads only the records that dashboard is about and builds the components
    that dashboard shows, arranged by ``build_home_card_groups``.
    """

    extra_models = []

    KPI_COLOR_STYLES = {
        "primary": {"bg": "#FEF6F5", "icon": "#E54F38"},
        "secondary": {"bg": "#f1f5f9", "icon": "#334155"},
        "success": {"bg": "#dcfce7", "icon": "#15803d"},
        "green": {"bg": "#dcfce7", "icon": "#15803d"},
        "warning": {"bg": "#fef3c7", "icon": "#b45309"},
        "yellow": {"bg": "#fef3c7", "icon": "#b45309"},
        "danger": {"bg": "#fee2e2", "icon": "#b91c1c"},
        "red": {"bg": "#fee2e2", "icon": "#b91c1c"},
        "blue": {"bg": "#dbeafe", "icon": "#2563eb"},
        "indigo": {"bg": "#e0e7ff", "icon": "#4f46e5"},
        "purple": {"bg": "#f3e8ff", "icon": "#7e22ce"},
        "teal": {"bg": "#ccfbf1", "icon": "#0f766e"},
        "orange": {"bg": "#ffedd5", "icon": "#c2410c"},
        "gray": {"bg": "#f3f4f6", "icon": "#4b5563"},
        "slate": {"bg": "#f1f5f9", "icon": "#334155"},
    }

    @classmethod
    def resolve_kpi_color_style(cls, color_name):
        """Map KPI color keyword to stable bg/icon hex colors."""
        key = (color_name or "").strip().lower()
        return cls.KPI_COLOR_STYLES.get(key, cls.KPI_COLOR_STYLES["primary"])

    @staticmethod
    def _iter_callables(value):
        """Turn a single callable or a list/tuple of callables into a list."""
        if value is None:
            return []
        if callable(value):
            return [value]
        if isinstance(value, (list, tuple)):
            return [f for f in value if callable(f)]
        return []

    @staticmethod
    def _normalize_kpi_results(result):
        """Normalize kpi_func return value into a list of dicts."""
        if result is None:
            return []
        if isinstance(result, dict):
            return [result]
        if isinstance(result, (list, tuple)):
            return [x for x in result if isinstance(x, dict)]
        return []

    @staticmethod
    def _infer_kpi_display_type(value):
        """Choose template formatting from the computed value (if ``type`` omitted)."""
        if value is None:
            return "decimal"
        if isinstance(value, str):
            return "text"
        if isinstance(value, bool):
            return "count"
        if isinstance(value, int):
            return "count"
        if isinstance(value, float):
            return "decimal"
        if isinstance(value, Decimal):
            return "decimal"
        return "text"

    def _finalize_kpi_dict(self, raw, model_info, model_class):
        """
        Fill defaults for a KPI dict from ``kpi_func``.

        Expected keys on ``raw``: ``title``, ``value`` (required). Optional:
        ``icon``, ``color``, ``color_style``, ``url``, ``section``, ``type``
        (only if you need to override inferred formatting).
        """
        if not isinstance(raw, dict):
            return None
        title = raw.get("title")
        if title is None or str(title).strip() == "":
            return None
        if "value" not in raw:
            return None

        section_info = get_section_info_for_model(model_class)
        url = raw.get("url")
        if url is None:
            url = section_info.get("url")
        section = raw.get("section")
        if section is None:
            section = section_info.get("section")

        icon = raw.get("icon") or model_info.get("icon") or "fa-chart-bar"
        color = (
            raw.get("color")
            if raw.get("color") is not None
            else model_info.get("color")
        )

        color_style = raw.get("color_style")
        if not (
            isinstance(color_style, dict)
            and color_style.get("bg")
            and color_style.get("icon")
        ):
            color_style = self.resolve_kpi_color_style(color)

        val = raw["value"]
        explicit_type = raw.get("type")
        if explicit_type in ("count", "decimal", "text"):
            kpi_type = explicit_type
        else:
            kpi_type = self._infer_kpi_display_type(val)

        if val is None and kpi_type in ("count", "decimal"):
            val = 0

        return {
            "key": raw.get("key") or f"kpi.{slugify(force_str(title))}",
            "title": force_str(title),
            "value": val,
            "icon": icon,
            "color": color,
            "color_style": color_style,
            "url": url,
            "section": section,
            "type": kpi_type,
            "component_scopes": raw.get("scopes"),
        }

    def __init__(
        self,
        user,
        company=None,
        date_range=None,
        date_from=None,
        date_to=None,
        scope=None,
    ):
        self.user = user
        self.company = company
        # None keeps the original behaviour: whatever the user's permissions allow.
        self.scope = scope
        self.date_range = self._parse_date_range(date_range)
        parsed_from = parse_date_param(date_from) if date_from is not None else None
        parsed_to = parse_date_param(date_to) if date_to is not None else None
        if self.date_range == "custom" and _custom_dates_invalid(
            date_from, date_to, parsed_from, parsed_to
        ):
            self.date_range = None
            self.date_from = None
            self.date_to = None
        else:
            self.date_from = parsed_from
            self.date_to = parsed_to

        try:
            self.models = self.get_models()
        except ImportError:
            logger.warning("Horilla models not found, using empty model list")
            self.models = []

    @staticmethod
    def is_clear_range(date_range):
        """Return True if date_range means 'clear/no filter'."""
        return date_range in (None, "", "clear", "all")

    def _parse_date_range(self, date_range):
        """Parse and validate date_range (preset key or 'custom'). Returns None for clear or invalid."""
        if self.is_clear_range(date_range):
            return None
        if str(date_range) == "custom":
            return "custom"
        return str(date_range) if str(date_range) in DATE_RANGE_KEYS else None

    def apply_date_range_filter(self, queryset, model_class):
        """Filter queryset to records within the selected date range."""
        if self.date_range == "custom":
            return apply_date_range_to_queryset(
                queryset,
                model_class,
                date_range="custom",
                date_from=self.date_from,
                date_to=self.date_to,
            )
        return apply_date_range_to_queryset(queryset, model_class, self.date_range)

    def get_models(self):
        """
        Child apps override this to return model list.
        """
        models = [
            info
            for info in self.extra_models
            if not (
                self.scope and info.get("scopes") and self.scope not in info["scopes"]
            )
        ]
        return sorted(models, key=lambda info: info.get("order", 100))

    def list_url(self, model_class, conditions, extra_params=None):
        """
        ``filtered_list_url`` for a KPI of this dashboard.

        On My Dashboard the KPI counts only the user's own records, so the link also
        filters the list by owner: a match on any of the model's owner fields, like
        the count itself. Otherwise the list would open with everyone's records and
        not match the number on the card.
        """
        any_of = None
        if self.scope == "my":
            from horilla.contrib.generics.search_support import get_owner_field_names

            any_of = [
                (field, "exact", str(self.user.pk))
                for field in get_owner_field_names(model_class)
            ]
        return filtered_list_url(model_class, conditions, extra_params, any_of=any_of)

    def get_queryset(self, model_class):
        """Get filtered queryset for a model"""
        if self.scope == "my":
            return self._get_my_queryset(model_class)

        queryset = model_class.objects.all()

        app_label = model_class._meta.app_label
        model_name = model_class._meta.model_name

        has_view_all = self.user.has_perm(f"{app_label}.view_{model_name}")
        has_view_own = self.user.has_perm(f"{app_label}.view_own_{model_name}")

        if has_view_all:
            queryset = self.apply_date_range_filter(queryset, model_class)
            # Like the lists: records waiting for approval or review are hidden
            return hide_pending_records(queryset)

        if has_view_own:
            if hasattr(model_class, "company") and self.company:
                queryset = queryset.filter(company=self.company)

            # Same rule as the list views: the user's own records, those of the
            # users under them in the role hierarchy, and records shared with them.
            queryset = queryset.filter(
                pk__in=get_viewable_queryset(self.user, model_class).values("pk")
            )

            queryset = self.apply_date_range_filter(queryset, model_class)
            # Like the lists: records waiting for approval or review are hidden
            return hide_pending_records(queryset)

        return queryset.none()

    def _get_my_queryset(self, model_class):
        """Only the records the user owns (My Dashboard)."""
        queryset = get_owned_queryset(self.user, model_class)
        if hasattr(model_class, "company") and self.company:
            queryset = queryset.filter(company=self.company)
        queryset = self.apply_date_range_filter(queryset, model_class)
        return hide_pending_records(queryset)

    def has_model_permission(self, model_class):
        """Check if user has either view or view_own permission for a model"""
        app_label = model_class._meta.app_label
        model_name = model_class._meta.model_name

        has_view_all = self.user.has_perm(f"{app_label}.view_{model_name}")
        has_view_own = self.user.has_perm(f"{app_label}.view_own_{model_name}")

        return has_view_all or has_view_own

    def _shown_on_this_dashboard(self, item, model_info):
        """Whether a built component is for the dashboard being built (any, if no scope)."""
        if not self.scope:
            return True
        scopes = item.get("component_scopes") or model_info.get("scopes") or TEAM_SCOPES
        return self.scope in scopes

    def _collect(self, kind, build, needs_permission=lambda model_info: True):
        """
        Run ``build(model_info)`` for every registration the user may see and join
        the lists it returns, keeping the components this dashboard shows. A
        registration that fails is logged, with its model, and left out, so one
        broken component never takes the whole page down.
        """
        results = []
        for model_info in self.models:
            try:
                if needs_permission(model_info) and not self.has_model_permission(
                    model_info["model"]
                ):
                    continue
                results.extend(
                    item
                    for item in build(model_info)
                    if self._shown_on_this_dashboard(item, model_info)
                )
            except Exception:
                logger.exception(
                    "Could not build the %s of %s",
                    kind,
                    model_info["model"].__name__,
                )
        return results

    def generate_kpi_data(self):
        """Generate the KPIs of every registration's ``kpi_func``."""
        return self._collect("KPIs", self._kpis_of)

    def _kpis_of(self, model_info):
        kpis = []
        for kpi_func in self._iter_callables(model_info.get("kpi_func")):
            for raw in self._normalize_kpi_results(kpi_func(self, model_info)):
                finalized = self._finalize_kpi_dict(
                    raw, model_info, model_info["model"]
                )
                if finalized:
                    kpis.append(finalized)
        return kpis

    @staticmethod
    def _chart_key(model_info, idx, title):
        """Stable key of the ``idx``-th chart of a registration."""
        keys = model_info.get("chart_keys") or []
        if idx < len(keys) and keys[idx]:
            return keys[idx]
        return f"chart.{model_info['model']._meta.model_name}.{slugify(title) or idx}"

    def generate_chart_data(self):
        """Generate business-specific filtered charts"""
        return self._collect(
            "charts",
            self._charts_of,
            needs_permission=lambda model_info: bool(model_info.get("chart_func")),
        )

    def _charts_of(self, model_info):
        model_class = model_info["model"]
        chart_funcs = self._iter_callables(model_info.get("chart_func"))
        if not chart_funcs:
            return []

        queryset = self.get_queryset(model_class)
        # Charts that do not draw on the records themselves (the forecast ones read
        # targets) set ``always_chart`` so they are built even with no records.
        is_empty = not model_info.get("always_chart") and not queryset.exists()
        base_name = force_str(
            model_info.get("name", model_class._meta.verbose_name_plural)
        )
        multi = len(chart_funcs) > 1
        titles = model_info.get("chart_titles") or []
        descriptions = model_info.get("chart_descriptions") or []

        charts = []
        for idx, chart_func in enumerate(chart_funcs):
            description = (
                force_str(descriptions[idx])
                if idx < len(descriptions) and descriptions[idx]
                else ""
            )
            if is_empty:
                title = base_name
                if idx < len(titles) and titles[idx]:
                    title = titles[idx]
                elif multi:
                    title = _("%(name)s (%(index)d)") % {
                        "name": base_name,
                        "index": idx + 1,
                    }
                charts.append(
                    {
                        "key": self._chart_key(model_info, idx, force_str(title)),
                        "title": force_str(title),
                        "type": "pie",  # Default type, won't be rendered anyway
                        "data": {
                            "labels": [],
                            "data": [],
                            "urls": [],
                            "labelField": "",
                        },
                        "description": description,
                        "is_empty": True,
                        "no_record_msg": _("No %(name)s found.")
                        % {"name": base_name.lower()},
                    }
                )
                continue

            chart = chart_func(self, queryset, model_info)
            # Post-process chart data to handle choice fields
            if chart and isinstance(chart, dict) and "data" in chart:
                if chart.get("title") is not None:
                    chart["title"] = force_str(chart["title"])
                chart["key"] = chart.get("key") or self._chart_key(
                    model_info, idx, chart.get("title") or ""
                )
                chart = self._convert_choice_labels_in_chart(chart, model_class)
                chart["is_empty"] = False
                chart.setdefault("description", description)
                chart["component_scopes"] = chart.pop("scopes", None)
                charts.append(chart)
        return charts

    def _convert_choice_labels_in_chart(self, chart, model_class):
        """
        Generic method to convert choice field keys to display values in chart data
        """
        try:
            chart_data = chart.get("data", {})
            labels = chart_data.get("labels", [])

            if not labels:
                return chart

            # Try to find which field is being used by checking labelField or title
            label_field = chart_data.get("labelField", "")

            # Convert labelField back to field name (e.g., "Account Type" -> "account_type")
            field_name = label_field.lower().replace(" ", "_")

            # Try to get the field object
            field_obj = None
            try:
                field_obj = model_class._meta.get_field(field_name)
            except Exception:
                # If exact match fails, try to find a field that matches
                for field in model_class._meta.fields:
                    if (
                        field.name.lower() == field_name
                        or field.verbose_name.lower() == label_field.lower()
                    ):
                        field_obj = field
                        field_name = field.name
                        break

            # If we found the field and it has choices, convert the labels
            if field_obj and hasattr(field_obj, "choices") and field_obj.choices:
                new_labels = []
                for label in labels:
                    # Try to find matching choice
                    converted = False
                    for choice_value, choice_label in field_obj.choices:
                        if str(choice_value) == str(label) or choice_value == label:
                            new_labels.append(choice_label)
                            converted = True
                            break

                    if not converted:
                        new_labels.append(label)

                chart_data["labels"] = new_labels

            return chart

        except Exception as e:
            logger.warning("Failed to convert choice labels in chart: %s", e)
            return chart

    def get_date_field(self, model_class):
        """Get the first date field from model"""
        for field in model_class._meta.fields:
            if field.get_internal_type() in ["DateField", "DateTimeField"]:
                return field.name

        return None

    def generate_table_data(self):
        """
        Generate table data for configured models, respecting permissions.

        Invokes every registration's table functions and collects their results
        into a list of tables. A registration with ``own_data`` only ever shows the
        user's own records, so it skips the model permission check.
        """
        return self._collect(
            "tables",
            self._tables_of,
            needs_permission=lambda model_info: not model_info.get("own_data"),
        )

    def _tables_of(self, model_info):
        tables = []
        table_keys = model_info.get("table_keys") or []
        for idx, table_func in enumerate(
            self._iter_callables(model_info.get("table_func"))
        ):
            table = table_func(self, model_info)
            if table:
                # Not ``key``: the table dict is unpacked into the list
                # template's context, where that name could clash.
                table["component_key"] = table.get("component_key") or (
                    table_keys[idx]
                    if idx < len(table_keys) and table_keys[idx]
                    else f"table.{slugify(force_str(table.get('title')))}"
                )
                table["component_scopes"] = table.pop("scopes", None)
                tables.append(table)
        return tables

    def _home_components(self):
        """Every component the dashboard can show, by key: ``{key: (type, data)}``."""
        components = {}
        for kind, items in (
            ("kpi", self.generate_kpi_data()),
            ("chart", self.generate_chart_data()),
            ("table", self.generate_table_data()),
        ):
            for item in items:
                key = item.get("key") or item.get("component_key")
                if key and key not in components:
                    components[key] = (kind, item)
        return components

    def build_home_card_groups(self):
        """
        Arrange the dashboard's components for the home page.

        Returns two card groups, ``kpis`` (the KPI cards) and ``cards`` (charts and
        tables, one grid that flows on), as ``{"id", "columns", "cards"}`` where
        each card is ``{"key", "type", "data"}``. A component that is not there
        (no permission, no target set) is left out, and a card group left without
        any card is dropped.
        """
        components = self._home_components()
        kinds = {"kpi": [], "chart": [], "table": []}
        for key, (kind, _data) in components.items():
            kinds[kind].append(key)

        # Two charts, then a table, row after row: how the home page always was
        kpis, charts, tables = kinds["kpi"], kinds["chart"], kinds["table"]
        cards = []
        while charts or tables:
            cards += charts[:2] + tables[:1]
            charts, tables = charts[2:], tables[1:]

        card_groups = []
        for group_id, columns, keys in (("kpis", 5, kpis), ("cards", 3, cards)):
            if keys:
                card_groups.append(
                    {
                        "id": group_id,
                        "columns": columns,
                        "cards": [
                            {
                                "key": key,
                                "type": components[key][0],
                                "data": components[key][1],
                            }
                            for key in keys
                        ],
                    }
                )
        return card_groups

    def build_table_context(
        self,
        model_info,
        title,
        filter_kwargs,
        no_record_msg,
        view_id,
        request=None,
        table_fields=None,
        no_found_img=None,
        order_by=None,
        description=None,
        scopes=None,
    ):
        """
        Build table context with pagination for infinite scroll. ``scopes`` is where
        the table is shown (see ``DefaultDashboardGenerator``).
        """

        try:
            request = getattr(_thread_local, "request", None)
            qs = self.get_queryset(model_info["model"])
            if filter_kwargs:
                qs = qs.filter(**filter_kwargs)

            sort_field = request.GET.get("sort", None) if request else None
            sort_direction = request.GET.get("direction", "asc") if request else "asc"
            if sort_field:
                prefix = "-" if sort_direction == "desc" else ""
                try:
                    qs = qs.order_by(f"{prefix}{sort_field}")
                except Exception:
                    qs = qs.order_by("id")
            elif order_by:
                qs = qs.order_by(*order_by)
            else:
                date_field = self.get_date_field(model_info["model"])
                order_field = f"-{date_field}" if date_field else "-pk"
                qs = qs.order_by(order_field)

            table = self.build_table_from_queryset(
                model_info["model"],
                qs,
                title=title,
                view_id=view_id,
                no_record_msg=no_record_msg,
                table_fields=(
                    table_fields
                    if table_fields is not None
                    else (
                        model_info["table_fields_func"](model_info["model"])
                        if callable(model_info.get("table_fields_func"))
                        else None
                    )
                ),
                no_found_img=no_found_img,
                description=description,
                request=request,
                sort_field=sort_field,
                sort_direction=sort_direction,
                has_detail_link=True,
            )
            if table:
                table["scopes"] = scopes
            return table
        except Exception as e:
            logger.warning("Failed to generate table for : %s", e)
            return None

    def build_table_from_queryset(
        self,
        model,
        qs,
        *,
        title,
        view_id,
        no_record_msg,
        table_fields,
        description=None,
        no_found_img=None,
        request=None,
        sort_field=None,
        sort_direction="asc",
        has_detail_link=False,
        col_attrs=None,
        actions=None,
        sortable=True,
    ):
        """
        Turn a queryset into the context of a home page table (paged, list view).

        ``table_fields`` are ``{"name", "verbose_name"}`` dicts. ``actions`` are row
        actions as a list view declares them (``action``, ``src``, ``attrs`` ...).
        ``has_detail_link`` makes the first column open the record's detail page.
        """
        request = request or getattr(_thread_local, "request", None)
        page = request.GET.get("page", 1) if request else 1
        paginator = Paginator(qs, 10)
        try:
            page_obj = paginator.get_page(page)
        except Exception:
            page_obj = paginator.get_page(1)

        has_next = page_obj.has_next()
        next_page = page_obj.next_page_number() if has_next else None

        if not table_fields:
            return None

        columns = [(f["verbose_name"], f["name"]) for f in table_fields]
        filtered_ids = list(qs.values_list("id", flat=True))

        col_attrs = col_attrs or {}
        first_col_field = table_fields[0]["name"]
        if (
            has_detail_link
            and hasattr(model, "get_detail_url")
            and self.has_model_permission(model)
        ):
            section_info = get_section_info_for_model(model)
            section = section_info.get("section", "sales") if section_info else "sales"
            col_attrs = {
                first_col_field: {
                    "hx-get": f"{{get_detail_url}}?section={section}",
                    "hx-target": "#mainContent",
                    "hx-swap": "outerHTML",
                    "hx-push-url": "true",
                    "hx-select": "#mainContent",
                    "hx-select-oob": "#sideMenuContainer",
                    "class": "hover:text-primary-600",
                    "style": "cursor:pointer;",
                }
            }

        return {
            "id": f"table_{model._meta.model_name}_{uuid.uuid4().hex[:8]}",
            "title": force_str(title),
            "description": force_str(description) if description else "",
            "queryset": page_obj.object_list,
            "columns": columns,
            "view_id": view_id,
            "model_name": model._meta.model_name,
            "model_verbose_name": model._meta.verbose_name_plural,
            "total_records_count": qs.count(),
            "bulk_select_option": False,
            "bulk_export_option": False,
            "bulk_update_option": False,
            "bulk_delete_enabled": False,
            "enable_sorting": sortable,
            "visible_actions": actions or [],
            "dropdown_actions": [],
            "use_dropdown": False,
            "action_method": None,
            "additional_action_button": [],
            "custom_bulk_actions": [],
            "search_url": "",
            "search_params": request.GET.urlencode() if request else "",
            "filter_fields": [],
            "filter_set_class": None,
            "table_class": True,
            "table_width": False,
            "table_height_as_class": "h-[300px]",
            "header_attrs": {},
            "col_attrs": col_attrs,
            "selected_ids": filtered_ids,
            "selected_ids_json": json.dumps(filtered_ids),
            "current_sort": sort_field or "",
            "current_direction": sort_direction,
            "main_url": "",
            "view_type": "dashboard",
            "no_record_section": True,
            "no_record_msg": no_record_msg,
            "no_found_img": no_found_img,
            "no_record_add_button": {},
            "page_obj": page_obj,
            "has_next": has_next,
            "next_page": next_page,
        }


def annotate_component_virtual_fields(queryset, model, component):
    """Annotate virtual (computed) fields the component refers to.

    Grouping, secondary grouping, metrics and table columns can name a
    virtual field (e.g. a custom field); its value has to be on the queryset
    before the component groups, aggregates or lists it.
    """

    # First party imports (Horilla)
    from horilla.contrib.reports.utils import annotate_virtual_fields

    names = [component.grouping_field, component.secondary_grouping]
    for metric in (component.metric_type, component.y_axis_metric_type):
        if metric and "__" in metric:
            names.append(metric.split("__", 1)[1])
    columns = component.columns
    if isinstance(columns, str):
        try:
            columns = (
                json.loads(columns)
                if columns.startswith("[")
                else [col.strip() for col in columns.split(",")]
            )
        except ValueError:
            columns = []
    names.extend(columns or [])
    return annotate_virtual_fields(queryset, model, [name for name in names if name])


def user_can_change_dashboard(user, dashboard):
    """
    Whether ``user`` may change ``dashboard`` and so its components: the
    ``change_dashboard`` permission for any dashboard, ``change_own_dashboard`` for
    dashboards they own. Components have no permissions of their own.
    """
    return user.has_perm("dashboard.change_dashboard") or (
        user.has_perm("dashboard.change_own_dashboard")
        and dashboard.dashboard_owner == user
    )


def user_can_add_component(user, dashboard):
    """
    Whether ``user`` may add a component to ``dashboard``: the ``add_dashboard``
    permission for any dashboard, ``add_own_dashboard`` for dashboards they own.
    """
    return user.has_perm("dashboard.add_dashboard") or (
        user.has_perm("dashboard.add_own_dashboard")
        and dashboard.dashboard_owner == user
    )


def user_can_delete_dashboard(user, dashboard):
    """
    Whether ``user`` may delete ``dashboard`` or one of its components:
    ``delete_dashboard`` for any dashboard, ``delete_own_dashboard`` for dashboards
    they own.
    """
    return user.has_perm("dashboard.delete_dashboard") or (
        user.has_perm("dashboard.delete_own_dashboard")
        and dashboard.dashboard_owner == user
    )


# Any of these makes the row actions column of a list worth showing; each action is
# still checked per row in the actions templates.
DASHBOARD_ACTION_PERMS = [
    "dashboard.change_dashboard",
    "dashboard.change_own_dashboard",
    "dashboard.delete_dashboard",
    "dashboard.delete_own_dashboard",
]
DASHBOARD_FOLDER_ACTION_PERMS = [
    "dashboard.change_dashboardfolder",
    "dashboard.change_own_dashboardfolder",
    "dashboard.delete_dashboardfolder",
    "dashboard.delete_own_dashboardfolder",
]

# The component form (add and edit) loads its field choices and preview from helper
# views; they are open to whoever may add to or change a dashboard.
DASHBOARD_COMPONENT_FORM_PERMS = [
    "dashboard.add_dashboard",
    "dashboard.add_own_dashboard",
    "dashboard.change_dashboard",
    "dashboard.change_own_dashboard",
]
