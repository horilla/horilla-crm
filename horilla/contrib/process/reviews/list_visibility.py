"""List view visibility hooks for review-controlled records."""

# First party imports (Horilla)
# First party imports (Horilla)
from horilla.contrib.core.models import HorillaContentType
from horilla.db.models import Exists, OuterRef
from horilla.extension.mixin import MixinExtension
from horilla.registry.feature import FEATURE_CONFIG, FEATURE_REGISTRY

# Local imports
from .models import ReviewJob


def exclude_pending_review_records(queryset):
    """
    Hide records from module list views while they are under pending review.

    Shared with the home dashboard so its counts match what the lists show.
    """
    model = getattr(queryset, "model", None)
    if model is None:
        return queryset

    registry_key = FEATURE_CONFIG.get("reviews", "reviews_models")
    review_models = FEATURE_REGISTRY.get(registry_key, [])
    if model not in review_models:
        return queryset

    content_type = HorillaContentType.objects.get_for_model(model)
    pending_jobs = ReviewJob.all_objects.filter(
        content_type=content_type,
        object_id=OuterRef("pk"),
        status=ReviewJob.STATUS_PENDING,
        is_active=True,
    )
    return queryset.filter(~Exists(pending_jobs))


_exclude_pending_review_records = exclude_pending_review_records


class ReviewListVisibilityExtension(MixinExtension):
    """Exclude records under pending review from module list views."""

    _inherit_mixin = "horilla.contrib.generics.views.list.HorillaListView"

    def get_queryset(self, original, *args, **kwargs):
        """Return the list queryset with pending-review records excluded."""
        queryset = original(*args, **kwargs)
        return _exclude_pending_review_records(queryset)
