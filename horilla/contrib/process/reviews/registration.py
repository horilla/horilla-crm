"""Feature registration for Review Process."""

# First party imports (Horilla)
from horilla.contrib.process.integration import (
    register_pre_approval_sync,
    register_suppress_approval_if,
)
from horilla.registry.feature import register_feature, register_model_for_feature

# Local imports
from .utils import record_has_pending_review_jobs, refresh_review_jobs_for_record

register_feature(
    "reviews",
    "reviews_models",
    auto_register_all=False,
)


# A review job (who it is assigned to, its status) can be counted and listed on a
# dashboard component, like Pending Reviews on the home page.
register_model_for_feature(
    app_label="reviews",
    model_name="ReviewJob",
    features=["dashboard_component"],
)

register_pre_approval_sync(refresh_review_jobs_for_record)
register_suppress_approval_if(record_has_pending_review_jobs)
