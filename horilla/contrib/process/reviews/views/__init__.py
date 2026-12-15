"""Aggregate view modules for the `reviews.views` package."""

from horilla.contrib.process.reviews.views.core import (
    ReviewProcessView,
    ReviewProcessNavbar,
    ReviewProcessDetailNavbar,
    ReviewProcessListView,
    ReviewProcessFormView,
    ReviewProcessModelDependentFieldsView,
    ReviewProcessDeleteView,
    ReviewRuleDeleteView,
    ReviewProcessDetailView,
    ReviewRuleFormView,
    ReviewProcessApproverFieldsToggleView,
    ReviewProcessToggleActiveView,
)

from horilla.contrib.process.reviews.views.review_job import (
    ReviewJobView,
    ReviewJobNavbar,
    ReviewJobsTabView,
    ReviewJobListView,
    ReviewHistoryListView,
    ReviewHistoryDeleteView,
    ReviewJobDetailView,
    ReviewJobFieldReviewView,
)

from horilla.contrib.process.reviews.views.review_job_detail import (
    ReviewJobPageView,
    ReviewJobDetailTabView,
    ReviewJobDetailDetailsTabView,
    ReviewJobDetailTimelineTabView,
    ReviewJobEditFieldView,
)

from horilla.contrib.process.reviews.views.helper import (
    _is_record_owned_by_user,
    _get_record_owner_users,
    _get_sibling_jobs,
    _aggregate_field_status,
    _aggregate_field_comment,
    _check_and_complete_all_jobs,
)

__all__ = [
    # Review Processs
    "ReviewProcessView",
    "ReviewProcessNavbar",
    "ReviewProcessDetailNavbar",
    "ReviewProcessListView",
    "ReviewProcessFormView",
    "ReviewProcessModelDependentFieldsView",
    "ReviewProcessDeleteView",
    "ReviewRuleDeleteView",
    "ReviewProcessDetailView",
    "ReviewRuleFormView",
    "ReviewProcessApproverFieldsToggleView",
    "ReviewProcessToggleActiveView",
    # Review Job
    "ReviewJobView",
    "ReviewJobNavbar",
    "ReviewJobsTabView",
    "ReviewJobListView",
    "ReviewHistoryListView",
    "ReviewHistoryDeleteView",
    "ReviewJobDetailView",
    "ReviewJobFieldReviewView",
    "ReviewJobPageView",
    "ReviewJobDetailTabView",
    "ReviewJobDetailDetailsTabView",
    "ReviewJobDetailTimelineTabView",
    "ReviewJobEditFieldView",
    # Review Job Helpers
    "_is_record_owned_by_user",
    "_get_record_owner_users",
    "_get_sibling_jobs",
    "_aggregate_field_status",
    "_aggregate_field_comment",
    "_check_and_complete_all_jobs",
]
