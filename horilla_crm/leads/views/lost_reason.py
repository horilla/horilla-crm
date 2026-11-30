"""Lost reason settings views: the list of reasons offered when a lead is lost."""

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.generics.views import (
    HorillaListView,
    HorillaNavView,
    HorillaSingleDeleteView,
    HorillaSingleFormView,
    HorillaView,
)
from horilla.urls import reverse_lazy
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required,
    permission_required_or_denied,
)
from horilla.utils.functional import cached_property
from horilla.utils.translation import gettext_lazy as _
from horilla.web import HxTriggerResponse

# Local imports
from horilla_crm.leads.filters import LostReasonFilter
from horilla_crm.leads.forms import LostReasonForm
from horilla_crm.leads.models import LostReason


class LostReasonView(LoginRequiredMixin, HorillaView):
    """Settings page shell for lost reasons."""

    template_name = "settings/settings_list_shell.html"
    view_id = "lost-reason-view"
    nav_url = reverse_lazy("leads:lost_reason_nav_view")
    list_url = reverse_lazy("leads:lost_reason_list_view")


@method_decorator(htmx_required, name="dispatch")
@method_decorator(permission_required("leads.view_lostreason"), name="dispatch")
class LostReasonNavbar(LoginRequiredMixin, HorillaNavView):
    """Navbar for lost reasons."""

    nav_description = _("Define the reasons offered when a lead is marked as lost.")
    search_url = reverse_lazy("leads:lost_reason_list_view")
    main_url = reverse_lazy("leads:lost_reason_view")
    filterset_class = LostReasonFilter
    model_name = "LostReason"
    model_app_label = "leads"
    nav_width = False
    all_view_types = False
    recently_viewed_option = False
    filter_option = False
    one_view_only = True
    reload_option = False
    border_enabled = False

    @cached_property
    def new_button(self):
        """New button configuration"""
        if self.request.user.has_perm("leads.add_lostreason"):
            return {
                "url": f"""{reverse_lazy("leads:create_lost_reason")}?new=true""",
                "attrs": {"id": "lost-reason-create"},
            }
        return None


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied("leads.view_lostreason"), name="dispatch"
)
class LostReasonListView(LoginRequiredMixin, HorillaListView):
    """List of lost reasons."""

    model = LostReason
    view_id = "lost-reason-list"
    filterset_class = LostReasonFilter
    search_url = reverse_lazy("leads:lost_reason_list_view")
    main_url = reverse_lazy("leads:lost_reason_view")
    save_to_list_option = False
    bulk_select_option = False
    enable_sorting = False
    list_column_visibility = False
    columns = ["name", "is_active"]

    def get_queryset(self):
        return super().get_queryset().order_by("name")

    def no_record_add_button(self):
        """Button to show when no records exist"""
        if self.request.user.has_perm("leads.add_lostreason"):
            return {
                "url": f"""{reverse_lazy("leads:create_lost_reason")}?new=true""",
                "attrs": 'id="lost-reason-create"',
            }
        return None

    actions = [
        {
            "action": "Edit",
            "src": "assets/icons/edit.svg",
            "img_class": "w-4 h-4",
            "permission": "leads.change_lostreason",
            "attrs": """
                        hx-get="{get_edit_url}?new=true"
                        hx-target="#modalBox"
                        hx-swap="innerHTML"
                        onclick="openModal()"
                        """,
        },
        {
            "action": "Delete",
            "src": "assets/icons/a4.svg",
            "img_class": "w-4 h-4",
            "permission": "leads.delete_lostreason",
            "attrs": """
                    hx-post="{get_delete_url}"
                    hx-target="#deleteModeBox"
                    hx-swap="innerHTML"
                    hx-trigger="click"
                    hx-vals='{{"check_dependencies": "true"}}'
                    onclick="openDeleteModeModal()"
                """,
        },
    ]


@method_decorator(htmx_required, name="dispatch")
class CreateLostReason(LoginRequiredMixin, HorillaSingleFormView):
    """Create or edit a lost reason."""

    model = LostReason
    modal_height = False
    form_class = LostReasonForm
    full_width_fields = ["name"]

    @cached_property
    def form_url(self):
        """URL to load the form"""
        pk = self.kwargs.get("pk") or self.request.GET.get("id")
        if pk:
            return reverse_lazy("leads:edit_lost_reason", kwargs={"pk": pk})
        return reverse_lazy("leads:create_lost_reason")


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied("leads.delete_lostreason", modal=True),
    name="dispatch",
)
class LostReasonDeleteView(LoginRequiredMixin, HorillaSingleDeleteView):
    """Delete a lost reason (leads that used it keep their record, reason cleared)."""

    model = LostReason

    def get_post_delete_response(self):
        return HxTriggerResponse()
