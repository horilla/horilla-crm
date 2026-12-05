"""Home dashboard table for approvals: what is waiting for the user's decision."""

# First party imports (Horilla)
from horilla.contrib.dashboard.table_extras import register_table_extras
from horilla.contrib.dashboard.utils import DefaultDashboardGenerator
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .models import ApprovalInstance
from .utils import get_pending_user_steps, user_matches_approver_step


def pending_approvals_of(user, queryset):
    """
    The approvals in ``queryset`` that wait for ``user``'s decision: pending ones where
    the user is an approver of a step still open (a named user, the role, the record's
    owner, or the delegate). Only the user's own count, even for an admin who may see
    every pending approval in the My Jobs list.
    """
    pending = queryset.filter(status="pending", is_active=True).select_related(
        "rule", "content_type"
    )
    mine = [
        instance.pk
        for instance in pending
        if any(
            user_matches_approver_step(user, step, instance=instance)
            for step in get_pending_user_steps(instance)
        )
    ]
    return queryset.filter(pk__in=mine)


def create_pending_approvals_table(generator, model_info):
    """
    Approvals the user is an approver of and has not decided yet (My Jobs), with the
    same Respond action as that list. ``None`` when there is nothing pending.
    """
    from .views.jobs import ApprovalJobListView

    mine = pending_approvals_of(generator.user, ApprovalInstance.objects.all())
    if not mine.exists():
        return None
    return generator.build_table_from_queryset(
        ApprovalInstance,
        mine.select_related("rule", "content_type").order_by("-created_at"),
        title=_("Pending Approvals"),
        description=_("Waiting for your decision"),
        view_id="home-pending-approvals",
        no_record_msg="",
        table_fields=[
            {"name": "content_object", "verbose_name": _("Record")},
        ],
        # The detail page only renders its sidebar on a full page load (an HTMX request
        # gets just the body), so open it in My Jobs with a normal navigation. hx-get is
        # kept so the whole row stays clickable, but it never fires.
        col_attrs={
            "content_object": {
                "hx-get": "{get_review_url}?section=my_jobs",
                "hx-trigger": "none",
                "onclick": "window.location.href='{get_review_url}?section=my_jobs'",
                "style": "cursor:pointer",
                "class": "hover:text-primary-600",
            }
        },
        actions=ApprovalJobListView.actions,
        sortable=False,
    )


DefaultDashboardGenerator.extra_models.append(
    {
        "model": ApprovalInstance,
        "name": _("Pending Approvals"),
        "icon": "fa-circle-check",
        "color": "orange",
        "order": 0.1,
        "scopes": ["my"],
        "own_data": True,
        "table_func": create_pending_approvals_table,
        "table_keys": ["table.pending_approvals"],
    }
)


def _respond_actions():
    """The Respond button of My Jobs (imported late: the views need the apps loaded)."""
    from .views.jobs import ApprovalJobListView

    return ApprovalJobListView.actions


# A table component of approvals lists the ones waiting for whoever opens the dashboard
# (a user need not be allowed to view every approval), with the record under approval
# and the same Respond button as the home page's Pending Approvals table.
register_table_extras(
    ApprovalInstance,
    columns=[("content_object", _("Record"))],
    actions=_respond_actions,
    own_records=pending_approvals_of,
)
