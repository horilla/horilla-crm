"""
API views for horilla_crm.opportunities models

This module mirrors core API patterns including search, filtering,
bulk update, bulk delete, permissions, and documentation.
"""

# Third-party imports (other)
from drf_yasg import openapi
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

# First party imports (Horilla)
from horilla.api.mixins import (
    BulkOperationsMixin,
    SearchFilterMixin,
    scope_queryset_to_permission,
)
from horilla.api.permissions import HorillaModelPermissions, IsCompanyMember

# Local imports
from horilla_crm.opportunities.api.serializers import (
    DefaultOpportunityMemberSerializer,
    OpportunitySerializer,
    OpportunityStageSerializer,
    OpportunityTeamMemberSerializer,
    OpportunityTeamSerializer,
)
from horilla_crm.opportunities.models import (
    DefaultOpportunityMember,
    Opportunity,
    OpportunitySettings,
    OpportunityStage,
    OpportunityTeam,
    OpportunityTeamMember,
)

# Define common Swagger parameters for documentation
search_param = openapi.Parameter(
    "search",
    openapi.IN_QUERY,
    description="Search term for filtering results",
    type=openapi.TYPE_STRING,
)


class OpportunityStageViewSet(
    SearchFilterMixin, BulkOperationsMixin, viewsets.ModelViewSet
):
    """ViewSet for OpportunityStage model"""

    queryset = OpportunityStage.objects.all()
    serializer_class = OpportunityStageSerializer
    permission_classes = [
        permissions.IsAuthenticated,
        IsCompanyMember,
        HorillaModelPermissions,
    ]
    scope_list_to_view_permission = True
    search_fields = ["name"]
    filterset_fields = ["stage_type", "company"]


class OpportunityViewSet(SearchFilterMixin, BulkOperationsMixin, viewsets.ModelViewSet):
    """ViewSet for Opportunity model"""

    queryset = Opportunity.objects.all()
    serializer_class = OpportunitySerializer
    permission_classes = [
        permissions.IsAuthenticated,
        IsCompanyMember,
        HorillaModelPermissions,
    ]
    scope_list_to_view_permission = True
    search_fields = ["name", "tracking_number", "order_number"]
    filterset_fields = [
        "stage",
        "owner",
        "opportunity_type",
        "lead_source",
        "forecast_category",
        "company",
    ]

    @action(detail=True, methods=["get"])
    def team_members(self, request, pk=None):
        """Get team members for an opportunity"""
        opportunity = self.get_object()
        team_members = scope_queryset_to_permission(
            OpportunityTeamMember.objects.filter(opportunity=opportunity),
            request.user,
            "view",
        )
        serializer = OpportunityTeamMemberSerializer(team_members, many=True)
        return Response(serializer.data)


class OpportunityTeamViewSet(
    SearchFilterMixin, BulkOperationsMixin, viewsets.ModelViewSet
):
    """ViewSet for OpportunityTeam model"""

    queryset = OpportunityTeam.objects.all()
    serializer_class = OpportunityTeamSerializer
    permission_classes = [
        permissions.IsAuthenticated,
        IsCompanyMember,
        HorillaModelPermissions,
    ]
    # Supporting model with no permissions of its own: see horilla.api.permissions.
    permission_model = OpportunitySettings
    scope_list_to_view_permission = True
    search_fields = ["team_name"]
    filterset_fields = ["owner", "company"]

    @action(detail=True, methods=["get"])
    def team_members(self, request, pk=None):
        """Get default team members for a team"""
        team = self.get_object()
        members = scope_queryset_to_permission(
            DefaultOpportunityMember.objects.filter(team=team), request.user, "view"
        )
        serializer = DefaultOpportunityMemberSerializer(members, many=True)
        return Response(serializer.data)


class OpportunityTeamMemberViewSet(
    SearchFilterMixin, BulkOperationsMixin, viewsets.ModelViewSet
):
    """ViewSet for OpportunityTeamMember model"""

    queryset = OpportunityTeamMember.objects.all()
    serializer_class = OpportunityTeamMemberSerializer
    permission_classes = [
        permissions.IsAuthenticated,
        IsCompanyMember,
        HorillaModelPermissions,
    ]
    # Supporting model with no permissions of its own: see horilla.api.permissions.
    permission_parent_field = "opportunity"
    scope_list_to_view_permission = True
    search_fields = ["user__first_name", "user__last_name", "team_role"]
    filterset_fields = [
        "opportunity",
        "user",
        "team_role",
        "opportunity_access",
        "company",
    ]


class DefaultOpportunityMemberViewSet(
    SearchFilterMixin, BulkOperationsMixin, viewsets.ModelViewSet
):
    """ViewSet for DefaultOpportunityMember model"""

    queryset = DefaultOpportunityMember.objects.all()
    serializer_class = DefaultOpportunityMemberSerializer
    permission_classes = [
        permissions.IsAuthenticated,
        IsCompanyMember,
        HorillaModelPermissions,
    ]
    # Supporting model with no permissions of its own: see horilla.api.permissions.
    permission_model = OpportunitySettings
    scope_list_to_view_permission = True
    search_fields = ["user__first_name", "user__last_name", "team_role"]
    filterset_fields = [
        "team",
        "user",
        "team_role",
        "opportunity_access_level",
        "company",
    ]
