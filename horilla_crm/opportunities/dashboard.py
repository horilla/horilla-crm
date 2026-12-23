"""Dashboard utilities for opportunities module."""

# Standard library imports
import logging
from datetime import timedelta

# First party imports (Horilla)
from horilla.contrib.dashboard.funnel import stage_reach_counts
from horilla.contrib.dashboard.utils import (
    SHARED_SCOPES,
    DefaultDashboardGenerator,
    date_bucket_series,
    format_compact_number,
    stage_ids,
)
from horilla.contrib.utils.methods import get_section_info_for_model
from horilla.db.models import Count, Sum
from horilla.utils import timezone
from horilla.utils.choices import TABLE_FALLBACK_FIELD_TYPES
from horilla.utils.date_ranges import get_calendar_period
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .models import Opportunity

# Third-party imports (Django)


logger = logging.getLogger(__name__)


def create_opportunity_charts(self, queryset, model_info):
    """Create opportunity-specific charts"""
    try:
        if hasattr(queryset.model, "lead_source") or hasattr(queryset.model, "source"):
            source_field = (
                "lead_source" if hasattr(queryset.model, "lead_source") else "source"
            )
            source_data = (
                queryset.values(source_field)
                .annotate(count=Count("id"))
                .order_by("-count")
            )

            if source_data.exists():
                labels = [item[source_field] or _("Unknown") for item in source_data]
                data = [item["count"] for item in source_data]

                urls = [
                    self.list_url(
                        queryset.model,
                        [(source_field, "exact", item[source_field] or "Unknown")],
                    )
                    for item in source_data
                ]

                return {
                    "title": _("Opportunities by Lead Source"),
                    "type": "column",
                    "data": {
                        "labels": labels,
                        "urls": urls,
                        "data": data,
                        "labelField": _("Lead Source"),
                    },
                }

        stage_field = None
        if hasattr(queryset.model, "stage"):
            stage_field = "stage"
        elif hasattr(queryset.model, "status"):
            stage_field = "status"
        elif hasattr(queryset.model, "opportunity_stage"):
            stage_field = "opportunity_stage"

        if stage_field:
            stage_data = (
                queryset.values(stage_field)
                .annotate(count=Count("id"))
                .order_by("-count")
            )

            if stage_data.exists():
                labels = [item[stage_field] or _("Unknown") for item in stage_data]
                data = [item["count"] for item in stage_data]

                return {
                    "title": _("Opportunities by Stage"),
                    "type": "funnel",
                    "data": {"labels": labels, "data": data, "labelField": _("Stage")},
                }

        if hasattr(queryset.model, "is_won"):
            won_data = queryset.values("is_won").annotate(count=Count("id"))

            if won_data.exists():
                labels = []
                data = []
                for item in won_data:
                    status = _("Won") if item["is_won"] else _("In Progress/Lost")
                    labels.append(status)
                    data.append(item["count"])

                return {
                    "title": _("Opportunity Win Rate"),
                    "type": "pie",
                    "data": {
                        "labels": labels,
                        "data": data,
                        "labelField": _("Status"),
                    },
                }

        if hasattr(queryset.model, "amount") or hasattr(queryset.model, "value"):
            amount_field = "amount" if hasattr(queryset.model, "amount") else "value"

            opportunities = list(
                queryset.values("id", amount_field).exclude(
                    **{f"{amount_field}__isnull": True}
                )
            )
            if opportunities:
                ranges = [_("<10K"), _("10K-50K"), _("50K-100K"), _("100K+")]
                range_counts = [0, 0, 0, 0]

                for opp in opportunities:
                    amount = float(opp[amount_field] or 0)
                    if amount < 10000:
                        range_counts[0] += 1
                    elif amount < 50000:
                        range_counts[1] += 1
                    elif amount < 100000:
                        range_counts[2] += 1
                    else:
                        range_counts[3] += 1

                return {
                    "title": _("Opportunities by Value Range"),
                    "type": "column",
                    "data": {
                        "labels": ranges,
                        "data": range_counts,
                        "labelField": _("Value Range"),
                    },
                }

    except Exception as e:
        logger.warning("Error creating opportunity chart: %s", e)

    return None


def opportuntiy_table_fields(model_class):
    """Return list of {name, verbose_name} for opportuntiy table columns."""

    priority = ["name", "title", "account", "amount", "stage"]
    fields = []
    for name in priority:
        try:
            f = model_class._meta.get_field(name)
            fields.append(
                {
                    "name": name,
                    "verbose_name": f.verbose_name or name.replace("_", " ").title(),
                }
            )
        except Exception:
            continue
    if len(fields) < 4:
        for f in model_class._meta.fields:
            if len(fields) >= 4:
                break
            if (
                f.name not in [x["name"] for x in fields]
                and f.get_internal_type() in TABLE_FALLBACK_FIELD_TYPES
            ):
                fields.append(
                    {
                        "name": f.name,
                        "verbose_name": f.verbose_name
                        or f.name.replace("_", " ").title(),
                    }
                )
    return fields


def create_pipeline_by_stage_chart(self, queryset, model_info):
    """Deals that reached each stage, in stage order, ending with closed won and lost."""
    rows = [r for r in stage_reach_counts(queryset, "stage") if r["count"]]
    if not rows:
        return None
    return {
        "title": _("Deals by Stage"),
        "type": "funnel",
        "data": {
            "labels": [row["name"] for row in rows],
            "data": [row["count"] for row in rows],
            "urls": [
                self.list_url(
                    queryset.model, [("stage", "exact", sorted(row["ids"])[0])]
                )
                for row in rows
            ],
            "labelField": _("Stage"),
        },
    }


def create_won_revenue_trend_chart(self, queryset, model_info):
    """Won revenue per month over the last 6 months, in the user's calendar."""
    today = timezone.localdate()
    start = get_calendar_period("month", today, shift=-5)[0]
    end = get_calendar_period("month", today)[1]
    months = date_bucket_series(
        queryset.filter(
            stage__stage_type="won", close_date__gte=start, close_date__lte=end
        ),
        "close_date",
        "month",
        Sum("amount"),
        since=start,
        until=end,
    )
    if not any(month["value"] for month in months):
        return None
    model = queryset.model
    won = stage_ids(model, "won")
    return {
        "title": _("Won Revenue by Month"),
        "type": "line",
        "data": {
            "labels": [month["label"] for month in months],
            "data": [month["value"] for month in months],
            "urls": [
                self.list_url(
                    model,
                    [
                        ("stage", "exact", won),
                        (
                            "close_date",
                            "between",
                            month["start"].isoformat(),
                            month["end"].isoformat(),
                        ),
                    ],
                )
                for month in months
            ],
            "labelField": _("Won Revenue"),
        },
    }


def create_my_win_loss_chart(self, queryset, model_info):
    """The deals the user closed: won against lost."""
    model = queryset.model
    counts = {
        row["stage__stage_type"]: row["total"]
        for row in queryset.filter(stage__stage_type__in=["won", "lost"])
        .values("stage__stage_type")
        .annotate(total=Count("id"))
    }
    won, lost = counts.get("won", 0), counts.get("lost", 0)
    if not won + lost:
        return None
    return {
        "title": _("My Win / Loss"),
        "type": "donut",
        "description": _("Closed deals: %(rate)d%% won")
        % {"rate": round(won / (won + lost) * 100)},
        "data": {
            "labels": [_("Won"), _("Lost")],
            "data": [won, lost],
            "urls": [
                self.list_url(model, [("stage", "exact", stage_ids(model, kind))])
                for kind in ("won", "lost")
            ],
            "labelField": _("Closed deals"),
        },
    }


def opportunity_kpi_cards(generator, model_info):
    """Number of open deals and of won deals."""
    model_class = model_info["model"]
    qs = generator.get_queryset(model_class)
    section_info = get_section_info_for_model(model_class)
    open_qs = qs.filter(stage__stage_type="open")
    base = {"url": section_info["url"], "section": section_info["section"]}
    return [
        {
            "key": "kpi.open_deals",
            "scopes": SHARED_SCOPES,
            "title": _("Open Deals"),
            "value": format_compact_number(open_qs.count()),
            "type": "text",
            "icon": "fa-filter-circle-dollar",
            "color": "purple",
            **base,
            "url": generator.list_url(
                model_class, [("stage", "exact", stage_ids(model_class, "open"))]
            ),
        },
        {
            "key": "kpi.won_deals",
            "scopes": SHARED_SCOPES,
            "title": _("Won Deals"),
            "value": format_compact_number(qs.filter(stage__stage_type="won").count()),
            "type": "text",
            "icon": "fa-trophy",
            "color": "green",
            **base,
            "url": generator.list_url(
                model_class, [("stage", "exact", stage_ids(model_class, "won"))]
            ),
        },
    ]


def opportunity_table_func(generator, model_info):
    """Open deals expected to close within the next 30 days, soonest first."""
    today = timezone.localdate()
    return generator.build_table_context(
        model_info=model_info,
        title=_("Deals Closing in the Next 30 Days"),
        description=_("Open deals expected to close soon, earliest first"),
        filter_kwargs={
            "stage__stage_type": "open",
            "close_date__gte": today,
            "close_date__lte": today + timedelta(days=30),
        },
        no_found_img="assets/img/not-found-list.svg",
        no_record_msg=_("No deals closing in the next 30 days."),
        view_id="opportunities_dashboard_list",
        order_by=["close_date", "-amount"],
        scopes=SHARED_SCOPES,
        table_fields=[
            {"name": "name", "verbose_name": _("Opportunity")},
            {"name": "account", "verbose_name": _("Account")},
            {"name": "amount", "verbose_name": _("Amount")},
            {"name": "stage", "verbose_name": _("Stage")},
            {"name": "close_date", "verbose_name": _("Close Date")},
            # On a team's dashboard it matters whose deal it is.
            *(
                []
                if generator.scope == "my"
                else [{"name": "owner", "verbose_name": _("Owner")}]
            ),
        ],
    )


DefaultDashboardGenerator.extra_models.append(
    {
        "model": Opportunity,
        "name": _("Opportunities"),
        "icon": "fa-handshake",
        "color": "purple",
        "order": 1,
        "chart_titles": [_("Deals by Stage"), _("Won Revenue by Month")],
        "chart_keys": ["chart.deals_by_stage", "chart.won_revenue_by_month"],
        "table_keys": ["table.deals_closing"],
        "kpi_func": opportunity_kpi_cards,
        "chart_descriptions": [
            _("Value of deals at each stage, including closed won and lost"),
            _("Closed-won revenue over the last 6 months"),
        ],
        "chart_func": [create_pipeline_by_stage_chart, create_won_revenue_trend_chart],
        "table_func": opportunity_table_func,
        "table_fields_func": opportuntiy_table_fields,
    }
)


# Personal charts: registered for My Dashboard only, so Admin and Manager are unchanged.
DefaultDashboardGenerator.extra_models.append(
    {
        "model": Opportunity,
        "name": _("Opportunities"),
        "order": 1.6,
        "scopes": ["my"],
        "chart_func": create_my_win_loss_chart,
        "chart_keys": ["chart.my_win_loss"],
        "chart_titles": [_("My Win / Loss")],
        "chart_descriptions": [_("Closed deals: won against lost")],
    }
)
