"""
Abstract base for per-user view preference models (list columns, detail fields,
kanban/group-by). It holds the fields they all share.
"""

# Django imports
# Third-party imports (Django)
from django.conf import settings

# First party imports (Horilla)
from horilla.db import models
from horilla.utils.translation import gettext_lazy as _


class UserViewPreference(models.Model):
    """
    Shared identity of a per-user view preference: whose it is and which
    model/app it is for.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        verbose_name=_("User"),
        related_name="%(class)s_set",
    )
    model_name = models.CharField(max_length=100)
    app_label = models.CharField(max_length=100)
    all_objects = models.Manager()

    class Meta:
        """Abstract: no table of its own."""

        abstract = True
