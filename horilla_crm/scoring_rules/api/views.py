"""API views for the scoring_rules app."""

from rest_framework import permissions, viewsets

from horilla.api.mixins import (
    BulkOperationsMixin,
    SearchFilterMixin,
    scope_queryset_to_permission,
)
from horilla.api.permissions import HorillaModelPermissions, IsCompanyMember
from horilla_crm.scoring_rules.api.serializers import (
    ScoringCriterionSerializer,
    ScoringRuleSerializer,
)
from horilla_crm.scoring_rules.models import ScoringCriterion, ScoringRule


class ScoringRuleViewSet(SearchFilterMixin, BulkOperationsMixin, viewsets.ModelViewSet):
    """ViewSet for ScoringRule model."""

    queryset = ScoringRule.objects.all()
    serializer_class = ScoringRuleSerializer
    permission_classes = [
        permissions.IsAuthenticated,
        IsCompanyMember,
        HorillaModelPermissions,
    ]
    scope_list_to_view_permission = True
    search_fields = ["name", "description"]
    filterset_fields = ["module", "is_active"]


class ScoringRulePermissions(HorillaModelPermissions):
    """
    ScoringCriterion is permission-exempt, so criteria follow the permissions of
    the scoring rule they belong to instead of criterion permissions that don't exist.
    """

    def has_permission(self, request, view):
        """Check the scoring rule's permissions for list/create/bulk actions."""

        class _RuleView:
            """Present the view as a ScoringRule view to the base permission check."""

            def __init__(self, wrapped):
                self._wrapped = wrapped

            def get_queryset(self):
                return ScoringRule.objects.all()

            def __getattr__(self, name):
                return getattr(self._wrapped, name)

        return super().has_permission(request, _RuleView(view))

    def has_object_permission(self, request, view, obj):
        """Check the parent scoring rule's record access for a single criterion."""
        return super().has_object_permission(request, view, obj.rule)


class ScoringCriterionViewSet(
    SearchFilterMixin, BulkOperationsMixin, viewsets.ModelViewSet
):
    """ViewSet for ScoringCriterion model."""

    queryset = ScoringCriterion.objects.all()
    serializer_class = ScoringCriterionSerializer
    permission_classes = [
        permissions.IsAuthenticated,
        IsCompanyMember,
        ScoringRulePermissions,
    ]
    # Criteria have no view permission of their own; list is scoped to the criteria
    # of the scoring rules the user can view (see get_queryset).
    scope_list_to_view_permission = False
    search_fields = ["name"]
    filterset_fields = ["rule"]

    def get_queryset(self):
        """Limit list results to criteria of scoring rules the user may view."""
        queryset = super().get_queryset()
        if getattr(self, "action", None) == "list":
            viewable_rules = scope_queryset_to_permission(
                ScoringRule.objects.all(), self.request.user, "view"
            )
            queryset = queryset.filter(rule__in=viewable_rules)
        return queryset
