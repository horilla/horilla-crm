"""
Card (tile) view for displaying list data in a grid of cards.
Uses the same data and context as HorillaListView with a card layout.
"""

# Standard library imports
import logging

# Django
# Third-party imports (Django)
from django.template.loader import render_to_string

from horilla.shortcuts import render

# First party imports (Horilla)
from horilla.web import HttpResponse

# Local imports
from .list import HorillaListView

logger = logging.getLogger(__name__)


class HorillaCardView(HorillaListView):
    """
    View for displaying data in a card (tile) grid layout.
    Reuses HorillaListView queryset, filters, and context with a card template.
    """

    template_name = "card_view.html"
    supports_quick_filters = False
    bulk_select_option = False
    table_class = False
    table_width = False
    paginate_by = 24
    show_subtitle = True  # False: only the title, details start at the 2nd column
    show_avatar = False  # set True to show the initials circle on cards

    def get_context_data(self, **kwargs):
        """Add the avatar option to the list context."""
        context = super().get_context_data(**kwargs)
        context["show_avatar"] = self.show_avatar
        context["show_subtitle"] = self.show_subtitle
        return context

    def render_to_response(self, context, **response_kwargs):
        """Override to use card template for HTMX and normal requests."""
        is_htmx = self.request.headers.get("HX-Request") == "true"
        context["request_params"] = self.request.GET.copy()

        if is_htmx:
            page_kwarg = getattr(self, "page_kwarg", "page")
            if self.request.GET.get(page_kwarg):
                html = render_to_string(
                    "partials/card_view_load_more.html",
                    context,
                    request=self.request,
                )
                return HttpResponse(html)
            return render(self.request, "card_view.html", context)

        return super(HorillaListView, self).render_to_response(
            context, **response_kwargs
        )
