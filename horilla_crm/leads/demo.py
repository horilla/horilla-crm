"""Adjustments applied to the lead demo data while it is loaded."""

from horilla.apps import apps


def prepare_demo_rows(rows):
    """Fix converted leads, then give lost leads a reason."""
    _reopen_unlinked_conversions(rows)
    assign_lost_reasons(rows)


def _reopen_unlinked_conversions(rows):
    """
    Load a converted lead as an ordinary open lead when its contact or
    opportunity was not loaded.

    A converted lead points at the contact and the opportunity created from it.
    Their record counts are chosen separately from the leads', so one of them
    may be missing; the loader then clears the link, and the lead must not keep
    showing as converted without it.
    """
    lead_status = apps.get_model("leads", "LeadStatus")
    first_status = {}
    for item in rows:
        if item.get("model") != "leads.lead":
            continue
        fields = item["fields"]
        if not fields.get("is_convert"):
            continue
        if fields.get("converted_contact") and fields.get("converted_opportunity"):
            continue
        company = fields.get("company")
        if company not in first_status:
            status = (
                lead_status.objects.filter(company_id=company)
                .exclude(stage_type="won")
                .order_by("order")
                .first()
            )
            first_status[company] = status.pk if status else fields.get("lead_status")
        fields.update(
            is_convert=False,
            converted_contact=None,
            converted_opportunity=None,
            converted_at=None,
            lead_status=first_status[company],
        )


def assign_lost_reasons(rows):
    """
    Give every lead that sits in a lost stage a reason, spread over the
    company's lost reasons (created when the company has none yet), so the lost
    lead reports show why leads were lost.
    """
    lead_status = apps.get_model("leads", "LeadStatus")
    lost_reason = apps.get_model("leads", "LostReason")
    lost_ids = set(
        lead_status.all_objects.filter(stage_type="lost").values_list("pk", flat=True)
    )
    reasons = {}
    counter = {}
    for item in rows:
        if item.get("model") != "leads.lead":
            continue
        fields = item["fields"]
        if fields.get("lead_status") not in lost_ids or fields.get("lost_reason"):
            continue
        company = fields.get("company")
        if company not in reasons:
            company_obj = (
                apps.get_model("core", "Company").objects.filter(pk=company).first()
            )
            if company_obj is None:
                reasons[company] = []
                continue
            lost_reason.ensure_defaults(company_obj)
            reasons[company] = list(
                lost_reason.all_objects.filter(company_id=company)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
        pool = reasons[company]
        if not pool:
            continue
        counter[company] = counter.get(company, -1) + 1
        fields["lost_reason"] = pool[counter[company] % len(pool)]
