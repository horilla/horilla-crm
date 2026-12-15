"""
This module defines the models for import and export functionalities in the Horilla platform.
"""

# Standard library imports
import logging

from horilla.apps import apps
from horilla.contrib.utils.methods import render_template

# First party imports (Horilla)
from horilla.db import models
from horilla.registry.permission_registry import permission_exempt_model
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .base import HorillaCoreModel

logger = logging.getLogger(__name__)


class HorillaImport(models.Model):
    """
    Horilla Import model for permission management
    """

    class Meta:
        """
        Meta options for the HorillaImport model.
        """

        managed = False
        default_permissions = ()
        permissions = (("can_view_horilla_import", _("Can View Global Import")),)
        verbose_name = _("Global Import")


@permission_exempt_model
class ImportHistory(HorillaCoreModel):
    """
    Model to track the history of data imports.
    """

    STATUS_CHOICES = [
        ("processing", _("Processing")),
        ("success", _("Success")),
        ("partial", _("Partial Success")),
        ("failed", _("Failed")),
    ]

    import_name = models.CharField(max_length=255, verbose_name=_("Import Name"))
    module_name = models.CharField(max_length=100, verbose_name=_("Module Name"))
    app_label = models.CharField(max_length=100, verbose_name=_("App Label"))
    original_filename = models.CharField(max_length=255, verbose_name=_("Filename"))
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="processing",
        verbose_name=_("Status"),
    )
    total_rows = models.IntegerField(default=0, verbose_name=_("Total Counts"))
    created_count = models.IntegerField(default=0)
    updated_count = models.IntegerField(default=0)
    error_count = models.IntegerField(default=0)
    success_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, verbose_name=_("Success Rate (%)")
    )
    imported_file_path = models.CharField(
        max_length=500, blank=True, null=True, verbose_name=_("Imported File")
    )
    error_file_path = models.CharField(
        max_length=500, blank=True, null=True, verbose_name=_("Error File")
    )
    import_option = models.CharField(
        max_length=10, help_text=_("1=create, 2=update, 3=both")
    )
    match_fields = models.JSONField(default=list, blank=True)
    field_mappings = models.JSONField(default=dict, blank=True)
    error_summary = models.JSONField(default=list, blank=True)
    duration_seconds = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
        verbose_name=_("Duration (seconds)"),
    )

    class Meta:
        """
        Meta options for the ImportHistory model.
        """

        ordering = ["-created_at"]
        verbose_name = _("Import History")
        verbose_name_plural = _("Import Histories")

    def __str__(self):
        return f"{self.import_name} - {self.module_name} ({self.status})"

    @property
    def successful_rows(self):
        """Returns the count of successful rows."""
        return self.created_count + self.updated_count

    def error_list(self):
        """Returns the HTML for the is_default column in the list view."""
        html = render_template(
            path="import/error_list_col.html",
            context={"instance": self},
        )
        return html

    def imported_file(self):
        """Returns the HTML for the is_default column in the list view."""
        html = render_template(
            path="import/import_file_col.html",
            context={"instance": self},
        )
        return html

    @property
    def has_errors(self):
        """Returns True if there are any errors."""
        return self.error_count > 0

    @property
    def is_complete(self):
        """Returns True if the import process is complete."""
        return self.status in ["success", "partial", "failed"]

    @property
    def status_color_class(self):
        """Returns the CSS class for the status badge."""
        colors = {
            "processing": "bg-blue-100 text-blue-800",
            "success": "bg-green-100 text-green-800",
            "partial": "bg-yellow-100 text-yellow-800",
            "failed": "bg-red-100 text-red-800",
        }
        return colors.get(self.status, "bg-gray-100 text-gray-800")

    @property
    def formatted_duration(self):
        """Returns the duration in a human-readable format."""
        if self.duration_seconds is None:
            return "N/A"

        seconds = float(self.duration_seconds)
        if seconds < 60:
            return f"{seconds:.1f}s"
        if seconds < 3600:
            return f"{seconds / 60:.1f}m"

        return f"{seconds / 3600:.1f}h"

    @property
    def module_verbose_name(self):
        """Returns the verbose name of the model based on module_name and app_label."""
        if not self.module_name or not self.app_label:
            return self.module_name or ""

        try:
            model = apps.get_model(self.app_label, self.module_name)
            return model._meta.verbose_name
        except (LookupError, AttributeError):
            # If model not found, return the module_name as fallback
            return self.module_name


class HorillaExport(models.Model):
    """
    Horilla Export model for permission management
    """

    class Meta:
        """
        Meta options for the HorillaExport model.
        """

        managed = False
        default_permissions = ()
        permissions = (("can_view_horilla_export", _("Can View Global Export")),)
        verbose_name = _("Global Export")
