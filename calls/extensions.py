"""Extends activity app with call-specific behaviour via _inherit_model/_inherit_mixin."""

from horilla.contrib.core.models import HorillaCoreModel
from horilla.extension.mixin import MixinExtension
from horilla.urls import reverse_lazy

from .models import CallIntegrationSetting

_CALL_NOW_ACTION = {
    "action": "Call Now",
    "icon": "fa-solid fa-phone",
    "attrs": """
                hx-get="{get_call_now_url}"
                hx-target="#modalBox"
                hx-swap="innerHTML"
                onclick="openModal()"
            """,
}


class CallListActionsExtension(MixinExtension):
    """Prepend the "Call Now" action to the call activity tab's action list."""

    _inherit_mixin = "horilla.contrib.activity.views.list_view.tab_views.CallListView"

    def get_context_data(self, original, *args, **kwargs):
        """Prepend Call Now to visible actions and refresh dropdown overflow."""
        context = original(*args, **kwargs)
        from horilla.contrib.generics.history import is_record_locked

        call_now = _CALL_NOW_ACTION
        if is_record_locked(self._get_parent_object()):
            call_now = {
                **_CALL_NOW_ACTION,
                "disabled_if": lambda row: True,
                "disabled_title": "Read-only",
            }
        # Calling from a record follows the record: anyone who may change it can
        # call from it (no call-log permission needed), as long as the admin has
        # enabled the call integration for them.
        parent = self._get_parent_object()
        from horilla.contrib.generics.views.details import check_record_change_access

        can_call = self.request.user.has_perm("calls.add_calllog") or (
            parent is not None and check_record_change_access(self.request.user, parent)
        )
        if not (can_call and CallIntegrationSetting.user_has_menu_access(self.request)):
            return context
        actions = [call_now, *context.get("visible_actions", [])]
        actions += context.get("dropdown_actions", [])
        if len(actions) > self.max_visible_actions:
            context["visible_actions"] = actions[: self.max_visible_actions]
            context["dropdown_actions"] = actions[self.max_visible_actions :]
            context["use_dropdown"] = True
        else:
            context["visible_actions"] = actions
            context["dropdown_actions"] = []
            context["use_dropdown"] = False
        return context


class ActivityCallExtension(HorillaCoreModel):
    """Injects get_call_now_url onto the Activity model."""

    _inherit_model = "activity.Activity"

    def get_call_now_url(self):
        """Return the click-to-call URL pre-filled with this activity's linked object."""
        model_name = self.content_type.model if self.content_type_id else ""
        object_id = self.object_id or ""
        base = reverse_lazy("calls:click_to_call")
        return f"{base}?model_name={model_name}&object_id={object_id}"
