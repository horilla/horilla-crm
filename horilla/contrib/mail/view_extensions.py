"""
Scheduled exports: extend Core's Export page through ViewExtension
(_inherit_view) so Core does not need to know about ExportSchedule.
"""

# First party imports (Horilla)
from horilla.extension.view import ViewExtension

# Local imports
from .models import ExportSchedule


class ExportViewExtension(ViewExtension):
    """Add the signed-in user's scheduled exports to the Export page context."""

    _inherit_view = "horilla.contrib.core.views.export_data.ExportView"

    def get_context_data(self, **kwargs):
        """Add ``scheduled_exports`` to the Export page context."""
        context = super().get_context_data(**kwargs)
        context["scheduled_exports"] = ExportSchedule.objects.filter(
            user=self.request.user
        ).order_by("-created_at")
        return context
