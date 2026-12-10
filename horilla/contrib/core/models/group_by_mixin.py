"""
Shared behaviour of the per-user "group by this field" preference models
(``KanbanPreference`` and ``GroupByPreference``).
"""

# Standard library imports
import logging

# First party imports (Horilla)
from horilla.apps import apps
from horilla.contrib.utils.middlewares import _thread_local
from horilla.core.exceptions import ValidationError
from horilla.db import models

logger = logging.getLogger(__name__)


class GroupByFieldsMixin:
    """
    Decides which fields of a model can be grouped by and validates and saves the
    choice. Not a model: the using model defines ``field_name`` itself.
    """

    def get_model_groupby_fields(
        self, exclude_fields=None, include_fields=None, user=None
    ):
        """
        Retrieve valid fields for grouping in the selected model.
        When user is provided, excludes fields with 'hidden' (don't show) permission.
        """
        if exclude_fields is None:
            exclude_fields = []
        # Always exclude country from kanban/group_by choices across all models
        exclude_fields = list(exclude_fields) + ["country"]
        # The company field is only offered when "all companies" is enabled.
        request = getattr(_thread_local, "request", None)
        session = getattr(request, "session", None)
        if session is not None and not session.get("show_all_companies", False):
            exclude_fields.append("company")

        try:
            model = apps.get_model(app_label=self.app_label, model_name=self.model_name)
            choices = []

            for field in model._meta.get_fields():
                if field.name in exclude_fields:
                    continue

                if include_fields is not None and field.name not in include_fields:
                    continue

                # Fields that cannot be edited (editable=False) are not offered
                # for grouping.
                if not getattr(field, "editable", True):
                    continue

                if isinstance(field, models.CharField) and field.choices:
                    choices.append((field.name, field.verbose_name or field.name))
                elif isinstance(field, models.ForeignKey):
                    choices.append((field.name, field.verbose_name or field.name))

            if user and choices:
                # Local imports
                from ..utils import filter_hidden_fields

                field_names = [c[0] for c in choices]
                allowed = filter_hidden_fields(user, model, field_names)
                choices = [c for c in choices if c[0] in allowed]

            return choices
        except (LookupError, ValueError) as e:
            logger.error(
                "Error retrieving model groupby fields for %s.%s: %s",
                self.app_label,
                self.model_name,
                e,
            )
            return []

    def clean(self):
        """
        Validate that the field_name is a valid ChoiceField or ForeignKey in the selected model.
        Respects field-level permissions when user is available from request.
        """
        request = getattr(_thread_local, "request", None)
        user = getattr(request, "user", None) if request else None
        choices = self.get_model_groupby_fields(user=user)
        if not self.field_name:
            return

        valid = {choice[0] for choice in choices}
        # Group By stores several fields (group, then sub-groups) comma-separated.
        for name in self.field_name.split(","):
            if name not in valid:
                raise ValidationError(
                    f"'{name}' is not a valid ChoiceField or ForeignKey in model '{self.model_name}'."
                )

    def save(self, *args, **kwargs):
        """
        Run validation before saving.
        Override the unique constraint by deleting existing entries.
        """
        self.clean()
        request = getattr(_thread_local, "request")
        existing = type(self).all_objects.filter(
            model_name=self.model_name,
            app_label=self.app_label,
            user=request.user,
        )

        # Delete them before saving this one
        if existing.exists():
            existing.delete()

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.model_name} by {self.field_name}"
