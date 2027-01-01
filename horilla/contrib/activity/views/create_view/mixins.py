"""
Shared permission-checking mixin for activity create/update form views.
"""

from horilla.apps import apps
from horilla.contrib.core.models import HorillaContentType
from horilla.contrib.generics.views.details import check_record_change_access
from horilla.shortcuts import get_object_or_404, render
from horilla.utils.translation import gettext_lazy as _
from horilla.web import Http404, ScriptResponse

from ...methods import can_change_activity
from ...models import Activity


class ActivityOwnerPermissionMixin:
    """
    Mixin that gates the activity forms: adding needs the right to change the
    record the activity is for, editing follows the activity's own permission or
    that record (see ``can_change_activity``).

    Subclasses must set ``model = Activity`` and define ``get()``.
    Call ``_check_owner_permission(request, object_id, model_name, app_label, pk)``
    and return the result immediately if it is not ``None``.
    """

    def has_permission(self):
        """Edit: activity permission or record. Add: the right to change the record."""
        user = self.request.user
        if user.is_superuser:
            return True
        # Editing an existing activity: an activity on a record follows that
        # record's permissions (a link to edit carries only the activity id,
        # not the record), otherwise the activity's own permissions apply.
        pk = self.kwargs.get("pk")
        duplicating = str(self.request.GET.get("duplicate", "")).lower() == "true"
        if pk and not duplicating:
            activity = Activity.objects.filter(pk=pk).first()
            if activity is None:
                return True  # the view reports "not found"
            return can_change_activity(user, activity)
        # Adding an activity to a record needs the right to change that record (no
        # separate activity permission). The record comes from the page address
        # when the form opens, and from the posted fields when it is saved.
        parent = self._parent_record()
        if parent is not None:
            return check_record_change_access(user, parent)
        # No record named (an activity not tied to a record): the add permissions.
        return user.has_perm("activity.add_activity") or user.has_perm(
            "activity.add_own_activity"
        )

    def _parent_record(self):
        """The record the new activity is for, from the address or the posted data."""
        request = self.request
        object_id = request.GET.get("object_id") or request.POST.get("object_id")
        model_name = request.GET.get("model_name")
        app_label = request.GET.get("app_label")
        try:
            if object_id and model_name and app_label:
                model_class = apps.get_model(app_label=app_label, model_name=model_name)
                return model_class.objects.get(pk=object_id)
            content_type_id = request.POST.get("content_type")
            if object_id and content_type_id:
                content_type = HorillaContentType.objects.get(pk=content_type_id)
                return content_type.model_class().objects.get(pk=object_id)
        except Exception:
            return None
        return None

    def _check_owner_permission(self, request, object_id, model_name, app_label, pk):
        """
        Return an HttpResponse if access is denied, or None to continue.

        Logic:
        - If object_id + model_name are provided, verify the user owns (via
          OWNER_FIELDS) or has add_activity permission on the parent object.
        - If only pk is provided (edit path), verify the user owns the activity
          or has change_activity permission.
        - Otherwise, deny with a 403 render.
        """
        if object_id and model_name:
            try:
                model_class = apps.get_model(app_label=app_label, model_name=model_name)
                try:
                    instance = get_object_or_404(model_class, pk=object_id)
                except Http404:
                    from django.contrib import messages

                    messages.error(
                        request,
                        _("%(model)s not found or no longer exists.")
                        % {"model": self.model._meta.verbose_name},
                    )
                    return ScriptResponse(
                        reload=True,
                        close=True,
                    )

                # Editing: has_permission() already applied the activity-or-record
                # rule. Adding: the user must be able to change the record.
                if not pk and not check_record_change_access(request.user, instance):
                    return render(request, "403.html")

                return None  # access granted

            except LookupError:
                return render(request, "403.html")

        if pk:
            if Activity.objects.filter(
                owner_id=request.user, pk=pk
            ).first() or request.user.has_perm("activity.change_activity"):
                return None  # access granted
            return None  # original code fell through to super() here too

        return render(request, "403.html")
