"""
Charts that compare what a component measures with a target.

A module that has targets (the forecast app registers one for opportunities)
supplies them through ``register_target_provider``; the four chart types below then
draw the component's own value against that target:

* gauge             - the percent of the target reached
* clustered_column  - target and value side by side, one pair per owner (or per group)
* multi_line        - the value added up over time against a pro-rated target line
* stacked_target    - the groups stacked in one column against the target line

A module without targets of its own still gets all four. The target then comes from
the component: the total of its "Target Field" (each group of a clustered chart gets
that group's own total).
"""

# Standard library imports
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

# Third-party imports (Django)
from django.contrib.auth import get_user_model

# First party imports (Horilla)
from horilla.contrib.reports.utils import resolve_report_field
from horilla.contrib.utils.methods import get_section_info_for_model
from horilla.utils import timezone
from horilla.utils.translation import gettext as _

# Local imports
from .field_choice_helpers import get_field_label, get_metric_choices, parse_date_bucket
from .utils import (
    component_aggregate,
    component_filter_url,
    date_bucket_series,
    format_compact_number,
    metric_aggregate,
)

TARGET_CHART_TYPES = ("gauge", "clustered_column", "multi_line", "stacked_target")

COLOR_TARGET = "#cbd5e1"
COLOR_ACHIEVED = "#60a5fa"
COLOR_PLAN = "#94a3b8"
MAX_OWNERS = 10


@dataclass
class Target:
    """What a user is aiming for over ``start``..``end``: the total, and per owner."""

    total: Decimal
    start: date = None  # a typed target has no period: the chart's own range is used
    end: date = None
    label: str = ""
    by_owner: dict = field(default_factory=dict)


_PROVIDERS = {}


def register_target_provider(model, provider):
    """``provider(user)`` returns the ``Target`` for ``model`` records, or None."""
    _PROVIDERS[model] = provider


def has_target_provider(model):
    """Whether ``model`` supplies targets of its own."""
    return model in _PROVIDERS


def get_target(model, user, typed=None):
    """
    The target to compare with: ``typed`` (the total of the component's Target Field)
    when given, else the one ``model``'s provider gives ``user``. None when there is none.
    """
    if typed:
        return Target(total=Decimal(typed), label=str(_("Total")))
    provider = _PROVIDERS.get(model)
    target = provider(user) if provider else None
    return target if target and target.total > 0 else None


def _gauge(achieved, target, url):
    percent = round(float(achieved / target.total * 100))
    left = target.total - achieved
    text = (
        _("%(done)s of %(target)s target · %(left)s to go")
        if left > 0
        else _("%(done)s of %(target)s target · target reached")
    ) % {
        "done": format_compact_number(achieved),
        "target": format_compact_number(target.total),
        "left": format_compact_number(left),
    }
    return {
        "labels": [text],
        "data": [percent],
        "urls": [url],
        "labelField": _("Progress to target"),
    }


def _clustered(model, queryset, conditions, component, target, agg):
    """A target and a value for each owner that has a target, the biggest values first."""
    group = component.grouping_field
    field_obj = resolve_report_field(model, group) if group else None
    if not (
        field_obj
        and field_obj.is_relation
        and field_obj.related_model is get_user_model()
    ):
        return None  # needs a grouping by owner to pair a value with each target
    achieved = {
        row[group]: row["value"] or 0
        for row in queryset.filter(**{f"{group}__in": list(target.by_owner)})
        .values(group)
        .annotate(value=agg)
    }
    owners = sorted(target.by_owner, key=lambda pk: (-achieved.get(pk, 0), pk))
    owners = owners[: component.row_limit or MAX_OWNERS]
    names = {
        user.pk: user.get_full_name() or str(user)
        for user in get_user_model().objects.filter(pk__in=owners)
    }
    section_info = get_section_info_for_model(model)
    urls = [
        component_filter_url(section_info, conditions, [(group, "exact", str(pk))])
        for pk in owners
    ]
    return {
        "labels": [],
        "data": [],
        "urls": urls,
        "labelField": _("Target vs value"),
        "hasMultipleGroups": True,
        "stackedData": {
            "categories": [names.get(pk, str(pk)) for pk in owners],
            "series": [
                {
                    "name": str(_("Target")),
                    "color": COLOR_TARGET,
                    "data": [
                        {"value": float(target.by_owner[pk]), "url": "#"}
                        for pk in owners
                    ],
                },
                {
                    "name": str(_("Achieved")),
                    "color": COLOR_ACHIEVED,
                    "data": [
                        {"value": float(achieved.get(pk, 0)), "url": url}
                        for pk, url in zip(owners, urls)
                    ],
                },
            ],
        },
    }


def _metric_name(model, metric):
    """What a metric such as ``sum__budget_cost`` is called: "Budget Cost"."""
    kind, _separator, field_name = (metric or "").partition("__")
    if kind == "sum" and field_name:
        return get_field_label(model, field_name)
    return str(dict(get_metric_choices(model)).get(metric) or metric)


def _paired(groups, targets, target_name=None, value_name=None):
    """
    Each group of the component beside its target (``targets``: one number per
    group). The two are called Target and Achieved unless given other names.
    """
    return {
        "labels": [],
        "data": [],
        "urls": groups["urls"],
        "labelField": groups["labelField"],
        "hasMultipleGroups": True,
        "stackedData": {
            "categories": groups["labels"],
            "series": [
                {
                    "name": target_name or str(_("Target")),
                    "color": COLOR_TARGET,
                    "data": [{"value": value, "url": "#"} for value in targets],
                },
                {
                    "name": value_name or str(_("Achieved")),
                    "color": COLOR_ACHIEVED,
                    "data": [
                        {"value": value, "url": url}
                        for value, url in zip(groups["data"], groups["urls"])
                    ],
                },
            ],
        },
    }


def _cumulative(model, queryset, conditions, component, target, agg):
    """The value added up period by period against a target rising evenly to its end."""
    bucket = parse_date_bucket(model, component.grouping_field)
    if not bucket:
        return None  # needs a date grouped by Week, Month, Quarter or Year
    field_name, period = bucket
    series = date_bucket_series(
        queryset, field_name, period, agg, since=target.start, until=target.end
    )
    if not series:
        return None
    # a typed target has no period: it is reached at the end of the chart's range
    start = target.start or series[0]["start"]
    end = target.end or series[-1]["end"]
    today = timezone.localdate()
    total_days = (end - start).days + 1
    # The value also adds up what the first period holds before the target's start
    counted_from = min(start, series[0]["start"])
    section_info = get_section_info_for_model(model)
    running, achieved, plan, urls = 0.0, [], [], []
    for step in series:
        running += step["value"]
        elapsed = min(max((step["end"] - start).days + 1, 0), total_days)
        plan.append(
            {"value": round(float(target.total * elapsed / total_days), 2), "url": "#"}
        )
        url = component_filter_url(
            section_info,
            conditions,
            [
                (
                    field_name,
                    "between",
                    f"{counted_from.isoformat()},{step['end'].isoformat()}",
                )
            ],
        )
        urls.append(url)
        # nothing to say about a step that has not begun
        achieved.append(
            None if step["start"] > today else {"value": running, "url": url}
        )
    return {
        "labels": [],
        "data": [],
        "urls": urls,
        "labelField": _("Cumulative vs target"),
        "hasMultipleGroups": True,
        "stackedData": {
            "categories": [step["label"] for step in series],
            "series": [
                {"name": str(_("Achieved")), "color": COLOR_ACHIEVED, "data": achieved},
                {
                    "name": str(_("Target (pro-rated)")),
                    "color": COLOR_PLAN,
                    "dashed": True,
                    "data": plan,
                },
            ],
        },
    }


def _stacked(groups, target):
    """The component's groups (labels, values, links) stacked in one column."""
    return {
        "labels": [],
        "data": [],
        "urls": groups["urls"],
        "labelField": groups["labelField"],
        "hasMultipleGroups": True,
        "stackedData": {
            "categories": [target.label],
            "series": [
                {"name": label, "data": [{"value": value, "url": url}]}
                for label, value, url in zip(
                    groups["labels"], groups["data"], groups["urls"]
                )
            ],
            "target": float(target.total),
            "targetLabel": str(_("Target")),
        },
    }


def target_chart_data(component, queryset, conditions, user, plain_chart):
    """
    Chart data for a component whose chart type compares with a target, or None
    when there is no target or the component lacks what the type needs.

    ``queryset`` already has the component's conditions applied. ``plain_chart`` is
    a function that returns the component's ordinary grouped chart data (used by the
    stacked type).
    """
    model = queryset.model
    typed = None
    if component.target_metric:
        typed = queryset.aggregate(total=metric_aggregate(component.target_metric))[
            "total"
        ]
        if not typed:
            return None
    target = get_target(model, user, typed)
    if not target:
        return None
    agg = component_aggregate(component)
    kind = component.chart_type

    if kind == "gauge":
        achieved = queryset.aggregate(value=agg)["value"] or Decimal("0")
        url = component_filter_url(get_section_info_for_model(model), conditions)
        data = _gauge(Decimal(achieved), target, url)
    elif kind == "clustered_column":
        if target.by_owner:
            data = _clustered(model, queryset, conditions, component, target, agg)
        else:
            groups = plain_chart()
            names = {}
            if component.target_metric:
                # the same grouping, measured by the target field
                own = plain_chart(
                    y_axis_metric_type=component.target_metric, row_limit=None
                )
                by_label = dict(zip(own["labels"], own["data"])) if own else {}
                targets = [by_label.get(label, 0) for label in groups["labels"]]
                # called by their fields: Actual Cost beside Budget Cost
                names = {
                    "target_name": _metric_name(model, component.target_metric),
                    "value_name": _metric_name(model, component.y_axis_metric_type),
                }
            else:
                targets = [float(target.total)] * len(groups["labels"])
            data = _paired(groups, targets, **names) if groups else None
    elif kind == "multi_line":
        data = _cumulative(model, queryset, conditions, component, target, agg)
    else:
        groups = plain_chart()
        data = _stacked(groups, target) if groups else None
    if not data:
        return None
    return {
        **data,
        "x_axis_label": data["labelField"],
        "is_condition_based": conditions.exists(),
    }
