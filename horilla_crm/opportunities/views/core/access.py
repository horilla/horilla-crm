"""Access rule for the opportunity detail page and its tabs."""

from functools import wraps

from horilla.shortcuts import render
from horilla_crm.opportunities.models import Opportunity


def opportunity_view_required(view_func):
    """
    ``dispatch`` decorator: allow the opportunity's pages to a user holding
    ``view_opportunity`` or ``view_own_opportunity``, and also to a member of the
    opportunity's team whose access level lets them view it. A team role is a
    permission of its own on that one record, so it needs neither of the two.
    """

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        user = request.user
        # Anonymous users are sent to login by LoginRequiredMixin.
        if not user.is_authenticated or user.is_superuser:
            return view_func(request, *args, **kwargs)
        if user.has_perm("opportunities.view_opportunity") or user.has_perm(
            "opportunities.view_own_opportunity"
        ):
            return view_func(request, *args, **kwargs)
        pk = kwargs.get("pk") or request.GET.get("object_id")
        opportunity = (
            Opportunity.objects.filter(pk=pk).first() if str(pk).isdigit() else None
        )
        if opportunity is not None and opportunity.has_granted_access(user, "view"):
            return view_func(request, *args, **kwargs)
        return render(request, "403.html", status=403)

    return wrapper
