"""Adjustments applied to the opportunity demo data while it is loaded."""

from horilla.apps import apps


def prepare_contact_roles(rows):
    """
    Replace each row's role name with the company's customer role of that name,
    creating the role when the company does not have it yet.
    """
    customer_role = apps.get_model("core", "CustomerRole")
    cache = {}
    for item in rows:
        fields = item.get("fields", {})
        ref = fields.get("role")
        if not isinstance(ref, dict) or "name" not in ref:
            continue
        key = (fields.get("company"), ref["name"])
        if key not in cache:
            cache[key], _ = customer_role.all_objects.get_or_create(
                company_id=key[0], customer_role_name=key[1]
            )
        fields["role"] = cache[key].pk


def prepare_splits(rows):
    """
    Replace each row's split type label with the company's split type of that
    name (the Revenue type that splits the amount and totals 100%), creating it
    when the company does not have it yet.
    """
    split_type = apps.get_model("opportunities", "OpportunitySplitType")
    cache = {}
    for item in rows:
        fields = item.get("fields", {})
        ref = fields.get("split_type")
        if not isinstance(ref, dict) or "label" not in ref:
            continue
        key = (fields.get("company"), ref["label"])
        if key not in cache:
            cache[key], _ = split_type.all_objects.get_or_create(
                company_id=key[0],
                split_label=key[1],
                defaults={"split_field": "amount", "totals_100_percent": True},
            )
        fields["split_type"] = cache[key].pk


def generate_opportunity_history(rows):
    """
    Fill the demo database's historical trend table with twelve months of
    opportunity history (the current month and eleven before it).

    The file this runs for is empty: real history only exists once the daily
    snapshot job has run for a while, so the demo rows are worked out from the
    opportunities already loaded. Going back in time an opportunity's amount
    drifts a little, an open deal sits in an earlier stage, a closed deal is
    still open before its close month, and a deal does not exist before it was
    created. Only the monthly setting is supported.
    """
    # Standard library imports
    import hashlib
    from datetime import date
    from decimal import Decimal

    # Third-party imports (Django)
    from django.contrib.contenttypes.models import ContentType

    # First party imports (Horilla)
    from horilla.contrib.reports.models import HistoricalSnapshot
    from horilla_crm.opportunities.models import OpportunityHistory

    period_start = HistoricalSnapshot.period_start

    opportunity = apps.get_model("opportunities", "Opportunity")
    stage_model = apps.get_model("opportunities", "OpportunityStage")
    if HistoricalSnapshot.granularity() != "month":
        return

    def shift(day, months):
        total = day.year * 12 + day.month - 1 + months
        return date(total // 12, total % 12 + 1, 1)

    months_back = 11
    current = period_start()
    content_type = ContentType.objects.get_for_model(opportunity)
    open_stages = {}

    def stages_of(company_id):
        if company_id not in open_stages:
            open_stages[company_id] = list(
                stage_model.all_objects.filter(
                    company_id=company_id, stage_type="open"
                ).order_by("order")
            )
        return open_stages[company_id]

    for deal in opportunity.all_objects.select_related("stage").iterator(
        chunk_size=500
    ):
        created = deal.created_at.date() if deal.created_at else None
        base = OpportunityHistory.snapshot_values(deal)
        seed = int(hashlib.md5(str(deal.pk).encode()).hexdigest()[:8], 16)
        pool = stages_of(deal.company_id)
        close_month = period_start(deal.close_date) if deal.close_date else None
        stage = deal.stage
        for ago in range(months_back, -1, -1):
            period = shift(current, -ago)
            if created and created > shift(period, 1):
                continue  # the deal did not exist yet
            values = dict(base)
            if ago:
                factor = Decimal(100 + (seed + ago * 7) % 21 - 10) / Decimal(100)
                for key in ("amount", "expected_revenue"):
                    if key in values:
                        values[key] = str(
                            (Decimal(values[key]) * factor).quantize(Decimal("0.01"))
                        )
                if stage is not None and pool:
                    if stage.stage_type == "open":
                        position = next(
                            (i for i, s in enumerate(pool) if s.pk == stage.pk), 0
                        )
                        step = (ago * (seed % 3 + 1)) // 2
                        past = pool[max(0, position - step)]
                    elif close_month and period < close_month:
                        gap = (close_month.year - period.year) * 12 + (
                            close_month.month - period.month
                        )
                        past = pool[max(0, len(pool) - 1 - gap)]
                    else:
                        past = stage
                    values["stage"] = past.pk
                    values["stage_label"] = str(past)
                    values["stage_stage_type"] = past.stage_type
            rows.append(
                {
                    "model": "reports.historicalsnapshot",
                    "fields": {
                        "content_type": content_type.pk,
                        "object_id": deal.pk,
                        "snapshot_date": period.isoformat(),
                        "values": values,
                        "company": deal.company_id,
                    },
                }
            )
