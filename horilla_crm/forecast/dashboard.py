"""Home-page dashboard cards for the forecast module.

Forecast figures are read straight from the deals (``Opportunity``) so the cards
show data as soon as there are deals, without waiting for forecast rows to be
generated. Targets come from the Forecast Targets of the current period.

The cards follow the Forecast Type the period's targets belong to: the measure
(deal amount, expected amount or number of deals), its conditions and which
forecast categories it includes. That is what the Forecast page does, so the two
agree.
"""

# Standard library imports
import logging
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

# Third-party imports (Django)
from django.contrib.auth import get_user_model
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce
from django.utils.translation import ngettext

# First party imports (Horilla)
from horilla.contrib.core.models import Period
from horilla.contrib.dashboard.target_charts import Target, register_target_provider
from horilla.contrib.dashboard.utils import (
    SHARED_SCOPES,
    DefaultDashboardGenerator,
    filtered_list_url,
    format_compact_number,
    stage_ids,
)
from horilla.contrib.utils.methods import get_section_info_for_model
from horilla.extension.formatting import get_datetime_formatter
from horilla.utils import timezone
from horilla.utils.date_ranges import format_calendar_date, get_calendar_period
from horilla.utils.translation import gettext_lazy as _

# Local imports
from horilla_crm.forecast.models import ForecastTarget
from horilla_crm.forecast.utils import ForecastCalculator, get_forecast_owner_scope
from horilla_crm.opportunities.models import Opportunity

logger = logging.getLogger(__name__)

# The forecast type a dashboard follows when targets of several kinds exist.
KIND_ORDER = (
    "deal_revenue_amount",
    "deal_revenue_expected_amount",
    "deal_quantity",
)

# The Forecast Type switch that turns each forecast category on or off.
CATEGORY_FLAGS = {
    "closed": "include_closed",
    "commit": "include_commit",
    "best_case": "include_best_case",
    "pipeline": "include_pipeline",
}

# Chart colours: closed work in green, then cooler to warmer as certainty drops.
COLOR_TARGET = "#cbd5e1"
COLOR_ACHIEVED = "#60a5fa"
COLOR_PLAN = "#94a3b8"
COLOR_CLOSED = "#4ade80"
COLOR_COMMIT = "#60a5fa"
COLOR_BEST_CASE = "#fdba74"
COLOR_PIPELINE = "#d1d5db"

# Value of a deal weighted by its probability, when no expected revenue is stored.
WEIGHTED_AMOUNT = Coalesce(
    "expected_revenue",
    ExpressionWrapper(
        F("amount") * F("probability") / 100,
        output_field=DecimalField(max_digits=18, decimal_places=2),
    ),
    output_field=DecimalField(max_digits=18, decimal_places=2),
)

# Most owners and most points the charts draw.
MAX_OWNERS = 10
MAX_POINTS = 12


def _forecast_window(today=None):
    """
    The span the forecast cards cover, as ``(start, end, label, period)``.

    It is the current forecast period when one is defined, otherwise the current
    quarter of the user's calendar.
    """
    today = today or timezone.localdate()
    period = (
        Period.objects.filter(start_date__lte=today, end_date__gte=today)
        .order_by("-is_current", "start_date")
        .first()
    )
    if period:
        return period.start_date, period.end_date, _period_label(period), period

    start, end = get_calendar_period("quarter", today)
    return start, end, get_datetime_formatter().format_period("quarter", today), None


def _period_label(period):
    """
    What a forecast period is called on a card: its name.

    A standard fiscal year names its periods after Gregorian months ("December 2026"),
    which says little to a user of another calendar. They get the month of their own
    calendar, or the dates when the period is not one of its months.
    """
    start, end = period.start_date, period.end_date
    gregorian_name = start.strftime("%B %Y")
    if (
        period.name != gregorian_name
        or format_calendar_date(start, "%B %Y") == gregorian_name
    ):
        return str(period.name)
    if get_calendar_period("month", start) == (start, end):
        return get_datetime_formatter().format_period("month", start)
    return _window_label(start, end)


def _window_label(start, end):
    """The first and last day of a span, in the user's calendar."""
    return " – ".join(format_calendar_date(day, "%d %b %Y") for day in (start, end))


def _total(queryset, expression="amount"):
    return queryset.aggregate(total=Sum(expression))["total"] or Decimal("0")


class _Basis:
    """
    What the forecast cards measure and compare with, taken from one Forecast Type.

    Targets of different forecast types would count the same quota twice, so one
    type is followed: the first of ``KIND_ORDER`` that has a target in scope.
    Without any target the cards still work: deals are measured by amount, with
    every category included and no conditions.
    """

    def __init__(self, forecast_type=None, targets=None):
        self.forecast_type = forecast_type
        self.targets = targets if targets is not None else ForecastTarget.objects.none()
        self.kind = (
            forecast_type.forecast_type if forecast_type else "deal_revenue_amount"
        )

    @property
    def label(self):
        """Name of the measure, shown under a chart title."""
        return {
            "deal_revenue_expected_amount": _("Expected revenue"),
            "deal_quantity": _("Deals"),
        }.get(self.kind, _("Revenue"))

    @property
    def target(self):
        """Total target of the period for the owners the dashboard covers."""
        return _total(self.targets, "target_amount")

    def includes(self, category):
        """Whether the Forecast Type counts this forecast category."""
        if not self.forecast_type:
            return True
        return bool(getattr(self.forecast_type, CATEGORY_FLAGS[category]))

    def scope(self, queryset):
        """Narrow the deals by the Forecast Type's conditions."""
        if not self.forecast_type:
            return queryset
        conditions = ForecastCalculator().build_conditions_query(self.forecast_type)
        return queryset.filter(conditions) if conditions else queryset

    def expression(self):
        """Aggregate that measures a set of deals."""
        if self.kind == "deal_quantity":
            return Count("pk")
        if self.kind == "deal_revenue_expected_amount":
            return Sum(WEIGHTED_AMOUNT)
        return Sum("amount")

    def measure(self, queryset):
        """Value of a set of deals: their amount, expected amount or number."""
        return queryset.aggregate(total=self.expression())["total"] or Decimal("0")


def _basis(generator, period):
    """The ``_Basis`` for the targets of ``period`` the dashboard covers."""
    if not period:
        return _Basis()
    targets = ForecastTarget.objects.filter(period=period)
    # On My Dashboard only the user's own target counts; otherwise it follows what
    # the user's forecast permissions allow (everyone, or the user and their team).
    owner_ids = (
        {generator.user.pk}
        if generator.scope == "my"
        else get_forecast_owner_scope(generator.user)
    )
    if owner_ids is not None:
        targets = targets.filter(assigned_to__in=owner_ids)
    for kind in KIND_ORDER:
        first = (
            targets.filter(forcasts_type__forecast_type=kind)
            .select_related("forcasts_type")
            .order_by("forcasts_type_id")
            .first()
        )
        if first:
            return _Basis(
                first.forcasts_type,
                targets.filter(forcasts_type_id=first.forcasts_type_id),
            )
    return _Basis()


def _won_url(model_class, start, end, *extra):
    """The deal list narrowed to won deals closing from ``start`` to ``end``."""
    return filtered_list_url(
        model_class,
        [
            ("stage", "exact", stage_ids(model_class, "won")),
            ("close_date", "between", start.isoformat(), end.isoformat()),
            *extra,
        ],
    )


def forecast_kpi_cards(generator, model_info):
    """Number of deals forecast as Commit and Best Case this period."""
    model_class = model_info["model"]
    qs = generator.get_queryset(model_class)
    start, end, _label, _period = _forecast_window()
    in_window = qs.filter(close_date__gte=start, close_date__lte=end)
    section_info = get_section_info_for_model(model_class)

    def category_card(key, title, category, icon, color):
        return {
            "key": key,
            "title": title,
            # Commit and Best Case are only ever set on open deals, so the stage
            # needs no filter of its own
            "value": in_window.filter(forecast_category=category).count(),
            "type": "count",
            "icon": icon,
            "color": color,
            "url": generator.list_url(
                model_class,
                [
                    ("forecast_category", "exact", category),
                    ("close_date", "between", start.isoformat(), end.isoformat()),
                ],
            ),
            "section": section_info["section"],
        }

    cards = [
        category_card(
            "kpi.commit_deals",
            _("Commit Deals"),
            "commit",
            "fa-file-signature",
            "teal",
        ),
        category_card(
            "kpi.best_case_deals",
            _("Best Case Deals"),
            "best_case",
            "fa-arrow-trend-up",
            "indigo",
        ),
    ]

    return cards


def _buckets(start, end):
    """
    Split ``start``..``end`` into the steps a running total is drawn at, as
    ``[(first_day, last_day, label), ...]``: months of the user's calendar, or weeks
    when the span is shorter than three months. At most ``MAX_POINTS`` steps.
    """
    months = []
    formatter = get_datetime_formatter()
    cursor = start
    while cursor <= end:
        last_day = min(get_calendar_period("month", cursor)[1], end)
        months.append((cursor, last_day, formatter.format_period("month", cursor)))
        cursor = last_day + timedelta(days=1)
    if len(months) >= 3:
        step = -(-len(months) // MAX_POINTS)
        groups = [months[i : i + step] for i in range(0, len(months), step)]
        return [(group[0][0], group[-1][1], group[-1][2]) for group in groups]

    weeks = []
    cursor = start
    while cursor <= end:
        stop = min(cursor + timedelta(days=6), end)
        # Named by its last day: the running total is as of that day
        weeks.append((cursor, stop, format_calendar_date(stop, "%d %b")))
        cursor = stop + timedelta(days=1)
    return weeks


def create_target_vs_achieved_chart(self, queryset, model_info):
    """
    Target next to what was closed, one pair of bars for each owner with a target:
    everyone on the Admin Dashboard, the user's team on the Manager Dashboard, just
    the user on My Dashboard. The ten owners who closed the most are shown.

    Left out when the period has no target.
    """
    start, end, label, period = _forecast_window()
    basis = _basis(self, period)
    if basis.target <= 0:
        return None

    target_by_user = {
        row["assigned_to"]: row["total"]
        for row in basis.targets.values("assigned_to").annotate(
            total=Sum("target_amount")
        )
        if row["total"]
    }
    achieved_by_user = {
        row["owner"]: row["total"]
        for row in basis.scope(
            queryset.filter(
                stage__stage_type="won",
                close_date__gte=start,
                close_date__lte=end,
                owner__in=target_by_user,
            )
        )
        .values("owner")
        .annotate(total=basis.expression())
    }
    names = {
        user.pk: user.get_full_name() or str(user)
        for user in get_user_model().objects.filter(pk__in=target_by_user)
    }
    owners = sorted(
        target_by_user,
        key=lambda pk: (-(achieved_by_user.get(pk) or 0), names.get(pk, "")),
    )
    shown = owners[:MAX_OWNERS]

    description = f"{label} · {basis.label}"
    if len(owners) > len(shown):
        description += " · " + (
            _("Top %(shown)d of %(total)d")
            % {"shown": len(shown), "total": len(owners)}
        )

    achieved_urls = [
        _won_url(queryset.model, start, end, ("owner", "exact", str(pk)))
        for pk in shown
    ]
    return {
        "title": _("Target vs Achieved"),
        "type": "clustered_column",
        "description": description,
        "data": {
            "labels": [],
            "data": [],
            "urls": achieved_urls,
            "labelField": str(basis.label),
            "stackedData": {
                "categories": [names.get(pk, str(pk)) for pk in shown],
                "series": [
                    {
                        "name": str(_("Target")),
                        "color": COLOR_TARGET,
                        "data": [
                            {"value": float(target_by_user[pk]), "url": "#"}
                            for pk in shown
                        ],
                    },
                    {
                        "name": str(_("Achieved")),
                        "color": COLOR_ACHIEVED,
                        "data": [
                            {
                                "value": float(achieved_by_user.get(pk) or 0),
                                "url": url,
                            }
                            for pk, url in zip(shown, achieved_urls)
                        ],
                    },
                ],
            },
            "hasMultipleGroups": True,
        },
    }


def create_cumulative_vs_target_chart(self, queryset, model_info):
    """
    Closed value added up through the period against a target line that rises
    evenly to the full target by the last day: ahead of the line means on track.

    Left out when the period has no target.
    """
    start, end, label, period = _forecast_window()
    basis = _basis(self, period)
    target = basis.target
    if target <= 0:
        return None

    won = basis.scope(queryset).filter(stage__stage_type="won", close_date__gte=start)
    today = timezone.localdate()
    total_days = (end - start).days + 1

    categories, achieved, plan, urls = [], [], [], []
    for bucket_start, bucket_end, name in _buckets(start, end):
        categories.append(name)
        elapsed = (bucket_end - start).days + 1
        plan.append(
            {"value": round(float(target * elapsed / total_days), 2), "url": "#"}
        )
        if bucket_start > today:
            # Nothing to say about a step that has not begun
            achieved.append(None)
            continue
        url = _won_url(queryset.model, start, bucket_end)
        urls.append(url)
        achieved.append(
            {
                "value": float(basis.measure(won.filter(close_date__lte=bucket_end))),
                "url": url,
            }
        )

    return {
        "title": _("Cumulative Achievement vs Target"),
        "type": "multi_line",
        "description": f"{label} · {basis.label}",
        "data": {
            "labels": [],
            "data": [],
            "urls": urls,
            "labelField": str(basis.label),
            "stackedData": {
                "categories": categories,
                "series": [
                    {
                        "name": str(_("Achieved")),
                        "color": COLOR_ACHIEVED,
                        "data": achieved,
                    },
                    {
                        "name": str(_("Target (pro-rated)")),
                        "color": COLOR_PLAN,
                        "dashed": True,
                        "data": plan,
                    },
                ],
            },
            "hasMultipleGroups": True,
        },
    }


def create_forecast_coverage_chart(self, queryset, model_info):
    """
    Whether the deals in hand can reach the target: Closed Won, Commit, Best Case
    and Pipeline stacked in one column against a dashed target line.

    The Forecast Type decides which categories are stacked. Without a target the
    column is shown on its own.
    """
    start, end, label, period = _forecast_window()
    basis = _basis(self, period)
    model = queryset.model
    in_window = basis.scope(queryset).filter(close_date__gte=start, close_date__lte=end)
    open_deals = in_window.filter(stage__stage_type="open")
    window_filter = ("close_date", "between", start.isoformat(), end.isoformat())
    names = dict(Opportunity.FORECAST_CATEGORY_CHOICES)

    layers = [
        (
            "closed",
            _("Closed Won"),
            COLOR_CLOSED,
            in_window.filter(stage__stage_type="won"),
            [("stage", "exact", stage_ids(model, "won"))],
        )
    ] + [
        (
            key,
            names[key],
            color,
            open_deals.filter(forecast_category=key),
            [("forecast_category", "exact", key)],
        )
        for key, color in (
            ("commit", COLOR_COMMIT),
            ("best_case", COLOR_BEST_CASE),
            ("pipeline", COLOR_PIPELINE),
        )
    ]

    series, total, urls = [], Decimal("0"), []
    for key, name, color, deals, conditions in layers:
        if not basis.includes(key):
            continue
        value = basis.measure(deals)
        total += value
        url = filtered_list_url(model, [*conditions, window_filter])
        urls.append(url)
        series.append(
            {
                "name": str(name),
                "color": color,
                "data": [{"value": float(value), "url": url}],
            }
        )
    target = basis.target
    if not series or (not total and not target):
        return None

    description = f"{label} · {basis.label}"
    if target > 0:
        description += " · " + (
            _("Covers %(percent)d%% of target")
            % {"percent": round(total / target * 100)}
        )
    return {
        "title": _("Forecast Coverage"),
        "type": "stacked_target",
        "description": description,
        "data": {
            "labels": [],
            "data": [],
            "urls": urls,
            "labelField": str(basis.label),
            "stackedData": {
                "categories": [label],
                "series": series,
                "target": float(target),
                "targetLabel": str(_("Target")),
            },
            "hasMultipleGroups": True,
        },
    }


def create_target_progress_chart(self, queryset, model_info):
    """
    How far closed revenue is toward the period's target, as a gauge: the company
    on the Admin Dashboard, the team on the Manager Dashboard, the user on My
    Dashboard.

    When no target is set for the period the card says so (type ``no_target``),
    instead of leaving a hole in the layout.
    """
    start, end, label, period = _forecast_window()
    basis = _basis(self, period)
    target = basis.target
    if not target:
        return {
            "title": _("Target Progress"),
            "type": "no_target",
            "scopes": SHARED_SCOPES,
            # The label is already the dates for a period without a name of its own
            "description": " · ".join(
                dict.fromkeys((label, _window_label(start, end)))
            ),
            "data": {"labels": [], "data": []},
        }
    won = basis.measure(
        basis.scope(queryset).filter(
            stage__stage_type="won", close_date__gte=start, close_date__lte=end
        )
    )
    days_left = max((end - timezone.localdate()).days, 0)
    return {
        "title": _("Target Progress"),
        "type": "gauge",
        "scopes": SHARED_SCOPES,
        # Say what is measured and over which period, so the gauge reads on its own
        "description": (
            _("%(measure)s won vs target · %(period)s · ")
            % {"measure": basis.label, "period": label}
            + ngettext("%(days)d day left", "%(days)d days left", days_left)
            % {"days": days_left}
        ),
        "data": {
            # One value, the percent of the target closed; the label sits under it
            "labels": [
                (
                    _("%(won)s of %(target)s target · %(left)s to go")
                    % {
                        "won": format_compact_number(won),
                        "target": format_compact_number(target),
                        "left": format_compact_number(target - won),
                    }
                    if won < target
                    else _("%(won)s of %(target)s target · target reached")
                    % {
                        "won": format_compact_number(won),
                        "target": format_compact_number(target),
                    }
                )
            ],
            "data": [round(float(won / target * 100))],
            "urls": [
                filtered_list_url(
                    queryset.model,
                    [("stage", "exact", stage_ids(queryset.model, "won"))],
                )
            ],
            "labelField": _("Closed vs target"),
        },
    }


DefaultDashboardGenerator.extra_models.append(
    {
        "model": Opportunity,
        "name": _("Forecast"),
        "icon": "fa-chart-line",
        "color": "indigo",
        "order": 1.5,
        "kpi_func": forecast_kpi_cards,
        "always_chart": True,
        "chart_func": [
            create_target_progress_chart,
            create_target_vs_achieved_chart,
            create_cumulative_vs_target_chart,
            create_forecast_coverage_chart,
        ],
        "chart_keys": [
            "chart.target_progress",
            "chart.target_vs_achieved",
            "chart.cumulative_vs_target",
            "chart.forecast_coverage",
        ],
        "chart_titles": [
            _("Target Progress"),
            _("Target vs Achieved"),
            _("Cumulative Achievement vs Target"),
            _("Forecast Coverage"),
        ],
        "chart_descriptions": [
            _("How far closed revenue is toward the target"),
            _("The target next to what each owner has closed"),
            _(
                "Closed value added up against the target line: ahead of it means on track"
            ),
            _("Whether the deals in hand can reach the target"),
        ],
    }
)


def forecast_target(user):
    """
    The current period's target for the owners ``user`` may see, for a dashboard
    component drawn as a gauge, target vs achieved, cumulative or stacked chart.

    It is the same target the Forecast cards use: the first Forecast Type that has
    one, over the current forecast period.
    """
    start, end, label, period = _forecast_window()
    basis = _basis(SimpleNamespace(user=user, scope="admin"), period)
    totals = {
        row["assigned_to"]: row["total"]
        for row in basis.targets.values("assigned_to").annotate(
            total=Sum("target_amount")
        )
        if row["total"]
    }
    return Target(
        total=basis.target, start=start, end=end, label=label, by_owner=totals
    )


register_target_provider(Opportunity, forecast_target)
