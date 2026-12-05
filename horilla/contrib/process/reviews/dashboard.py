"""Home dashboard table for reviews: the review jobs assigned to the user."""

# First party imports (Horilla)
from horilla.contrib.dashboard.table_extras import register_table_extras
from horilla.contrib.dashboard.utils import DefaultDashboardGenerator
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .models import ReviewJob


def create_pending_reviews_table(generator, model_info):
    """
    Pending review jobs assigned to the user (My Jobs), with the same Review action
    as that list. ``None`` when there are none.
    """
    from .views.review_job import ReviewJobListView

    jobs = (
        ReviewJob.objects.filter(
            is_active=True,
            status=ReviewJob.STATUS_PENDING,
            assigned_to=generator.user,
        )
        .select_related("reviews", "content_type")
        .order_by("-created_at", "-id")
    )
    if not jobs.exists():
        return None
    return generator.build_table_from_queryset(
        ReviewJob,
        jobs,
        title=_("Pending Reviews"),
        description=_("Waiting for your review"),
        view_id="home-pending-reviews",
        no_record_msg="",
        table_fields=[
            {"name": "record", "verbose_name": _("Record")},
        ],
        actions=ReviewJobListView.actions,
        sortable=False,
    )


DefaultDashboardGenerator.extra_models.append(
    {
        "model": ReviewJob,
        "name": _("Pending Reviews"),
        "icon": "fa-clipboard-check",
        "color": "indigo",
        "order": 0.2,
        "scopes": ["my"],
        "own_data": True,
        "table_func": create_pending_reviews_table,
        "table_keys": ["table.pending_reviews"],
    }
)


def _review_actions():
    """The Review button of My Jobs (imported late: the views need the apps loaded)."""
    from .views.review_job import ReviewJobListView

    return ReviewJobListView.actions


# A table component of review jobs can show the record under review and the same
# Review button as the home page's Pending Reviews table.
register_table_extras(
    ReviewJob,
    columns=[("record", _("Record"))],
    actions=_review_actions,
)
