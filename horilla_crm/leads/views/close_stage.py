"""Close a lead from its pipeline: convert it, or mark it lost with a reason."""

# Third-party imports (Django)
from django.contrib import messages

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.shortcuts import get_object_or_404, render
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required_or_denied,
)
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import View
from horilla.web import ScriptResponse

# Local imports
from horilla_crm.leads.models import Lead, LeadStatus, LostReason
from horilla_crm.leads.views.core import _convert_action_hidden_if


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(["leads.change_lead", "leads.change_own_lead"]),
    name="dispatch",
)
class LeadCloseStageView(LoginRequiredMixin, View):
    """Dialog behind the pipeline's "Closed" pill: Convert or Lost (+ reason)."""

    template_name = "lead_close_stage.html"

    def _lost_stage(self, lead):
        return LeadStatus.objects.filter(
            company=lead.company, stage_type="lost"
        ).first()

    def _won_stage(self, lead):
        return LeadStatus.objects.filter(company=lead.company, stage_type="won").first()

    def _reasons(self, lead):
        LostReason.ensure_defaults(lead.company)
        return LostReason.all_objects.filter(company=lead.company, is_active=True)

    def get(self, request, *args, **kwargs):
        """Render the Convert / Lost dialog."""
        lead = get_object_or_404(Lead, pk=kwargs.get("pk"))
        lost_stage = self._lost_stage(lead)
        return render(
            request,
            self.template_name,
            {
                "lead": lead,
                "lost_stage": lost_stage,
                "won_stage": self._won_stage(lead),
                "is_lost": bool(
                    lead.lead_status_id
                    and lost_stage
                    and lead.lead_status_id == lost_stage.pk
                ),
                "lost_reasons": self._reasons(lead),
                "current_reason_id": lead.lost_reason_id,
                "can_convert": not _convert_action_hidden_if(lead),
            },
        )

    def post(self, request, *args, **kwargs):
        """Mark the lead lost and store why."""
        lead = get_object_or_404(Lead, pk=kwargs.get("pk"))
        if lead.is_convert:
            messages.error(request, _("A converted lead cannot be marked as lost."))
            return ScriptResponse(msgs=True, reload=True, status=400)

        if request.POST.get("outcome", "lost") != "lost":
            messages.error(request, _("Please select Converted or Lost."))
            return ScriptResponse(msgs=True, reload=False, status=400)

        reason = (
            self._reasons(lead).filter(pk=request.POST.get("lost_reason") or 0).first()
        )
        if reason is None:
            messages.error(request, _("Please select a lost reason."))
            return ScriptResponse(msgs=True, reload=False, status=400)

        lost_stage = self._lost_stage(lead)
        if lost_stage is None:
            messages.error(request, _("No Lost stage is configured for this company."))
            return ScriptResponse(msgs=True, reload=True, status=400)

        lead.lead_status = lost_stage
        lead.lost_reason = reason
        lead.save()
        return ScriptResponse(reload=True, close=True)
