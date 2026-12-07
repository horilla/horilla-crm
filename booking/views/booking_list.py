"""
Booking list views — per-page booking list, My Bookings, inline status update, and detail modal.
"""

# Standard library imports
import logging
from functools import cached_property

from django.contrib import messages

from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.generics.views import (
    HorillaListView,
    HorillaModalDetailView,
    HorillaNavView,
    HorillaView,
)
from horilla.shortcuts import get_object_or_404, render
from horilla.urls import reverse_lazy
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required,
)
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import View

# First party imports (Horilla)
from horilla.web import HttpResponse, ScriptResponse

# Local imports
from ..filters import BookingFilter
from ..models import Booking, BookingPage

logger = logging.getLogger(__name__)


class BookingPageDetailView(LoginRequiredMixin, View):
    """Shell: renders nav + list into #settings-content (no full page reload)."""

    def get(self, request, pk):
        """Render the booking detail shell with nav and list fragment URLs."""
        page = get_object_or_404(BookingPage, pk=pk)
        nav_url = str(reverse_lazy("booking:booking_list_nav", kwargs={"pk": pk}))
        list_url = str(reverse_lazy("booking:booking_list", kwargs={"pk": pk}))
        return render(
            request,
            "settings/booking_detail.html",
            {"page": page, "nav_url": nav_url, "list_url": list_url},
        )


@method_decorator(htmx_required, name="dispatch")
@method_decorator(permission_required("booking.view_booking"), name="dispatch")
class BookingListNavView(LoginRequiredMixin, HorillaNavView):
    """Navbar for the per-BookingPage booking list."""

    model_name = "booking"
    model_app_label = "booking"
    nav_width = False
    all_view_types = False
    recently_viewed_option = False
    filter_option = False
    one_view_only = True
    reload_option = False
    border_enabled = False
    navbar_indication = True

    @property
    def navbar_indication_attrs(self):
        """Return HTMX attrs for the back-to-settings breadcrumb indicator."""
        return {
            "hx-get": str(reverse_lazy("booking:booking_settings")),
            "hx-target": "#settings-content",
            "hx-swap": "innerHTML",
            "hx-select": "#booking-settings-view",
            "hx-select-oob": "#settings-sidebar",
            "hx-push-url": "true",
        }

    @property
    def _nav_title(self):
        """Return the booking page title as the nav header."""
        page = get_object_or_404(BookingPage, pk=self.kwargs["pk"])
        return page.title

    @property
    def search_url(self):
        """Return the search/filter URL for the booking list."""
        return reverse_lazy("booking:booking_list", kwargs={"pk": self.kwargs["pk"]})

    @property
    def main_url(self):
        """Return the main URL for the booking page detail view."""
        return reverse_lazy(
            "booking:booking_page_detail", kwargs={"pk": self.kwargs["pk"]}
        )


@method_decorator(htmx_required, name="dispatch")
@method_decorator(permission_required("booking.view_booking"), name="dispatch")
class BookingListView(LoginRequiredMixin, HorillaListView):
    """List bookings made against a specific BookingPage."""

    model = Booking
    view_id = "booking-list"
    filterset_class = BookingFilter
    save_to_list_option = False
    bulk_select_option = False
    store_ordered_ids = True
    list_column_visibility = False
    exclude_columns_from_sorting = ["meeting_link_col", "status_col", "assigned_to_col"]

    columns = [
        "booker_name",
        "booker_email",
        "start_datetime",
        ("assigned_to", "assigned_to_col"),
        ("status", "status_col"),
        ("meeting_url", "meeting_link_col"),
    ]

    @cached_property
    def col_attrs(self):
        """Make booker_name clickable to open the detail modal."""
        query_string = self.request.session.get(self.ordered_ids_key, [])
        attrs = {}
        if self.request.user.has_perm("booking.view_booking"):
            attrs = {
                "hx-get": f"{{get_detail_url}}?instance_ids={query_string}",
                "hx-target": "#detailModalBox",
                "hx-swap": "innerHTML",
                "hx-push-url": "false",
                "hx-on:click": "openDetailModal();",
                "style": "cursor:pointer",
                "class": "hover:text-primary-600",
            }
        return [{"booker_name": {**attrs}}]

    def get_queryset(self):
        qs = super().get_queryset()
        return qs.filter(booking_page_id=self.kwargs["pk"]).select_related(
            "booking_page"
        )

    @property
    def search_url(self):
        """Return the search URL scoped to this booking page's listing."""
        return reverse_lazy("booking:booking_list", kwargs={"pk": self.kwargs["pk"]})

    @property
    def main_url(self):
        """Return the main URL for this booking page's detail view."""
        return reverse_lazy(
            "booking:booking_page_detail", kwargs={"pk": self.kwargs["pk"]}
        )


def _own_bookings_q(user):
    """
    Bookings the user hosts, is assigned, or whose meeting activity is theirs.

    On Group pages every participant joins every meeting, so they see all of
    that page's bookings. On One-to-One pages a participant sees only the
    bookings assigned to them.
    """
    from horilla.db.models import Q

    return (
        Q(booking_page__host=user)
        | (
            Q(booking_page__participants=user)
            & ~Q(booking_page__booking_mode="round_robin")
        )
        | Q(assigned_to=user)
        | Q(activity__owner=user)
        | Q(activity__assigned_to=user)
        | Q(activity__participants=user)
    )


def _editable_bookings(user):
    """
    Bookings the user may change: all of them with change_booking, their own
    with change_own_booking, and always the ones assigned to them.
    """
    from horilla.db.models import Q

    if user.has_perm("booking.change_booking"):
        return Booking.objects.all()
    allowed = Q(assigned_to=user)
    if user.has_perm("booking.change_own_booking"):
        allowed |= _own_bookings_q(user)
    return Booking.objects.filter(allowed).distinct()


class MyBookingsView(LoginRequiredMixin, HorillaView):
    """Shell page for My Bookings under My Jobs."""

    nav_url = reverse_lazy("booking:my_bookings_nav")
    list_url = reverse_lazy("booking:my_bookings_list")


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required(["booking.view_booking", "booking.view_own_booking"]),
    name="dispatch",
)
class MyBookingsNavView(LoginRequiredMixin, HorillaNavView):
    """Navbar partial for My Bookings."""

    _nav_title = _("My Bookings")
    search_url = reverse_lazy("booking:my_bookings_list")
    filterset_class = BookingFilter
    main_url = reverse_lazy("booking:my_bookings")
    model_name = "booking"
    model_app_label = "booking"
    all_view_types = False
    recently_viewed_option = False
    filter_option = False
    one_view_only = True
    reload_option = False
    search_push_url = False


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required(["booking.view_booking", "booking.view_own_booking"]),
    name="dispatch",
)
class MyBookingsListView(LoginRequiredMixin, HorillaListView):
    """HTMX list partial — bookings the user hosts, participates in, or owns via the meeting."""

    model = Booking
    view_id = "my-bookings-list"
    filterset_class = BookingFilter
    save_to_list_option = False
    bulk_select_option = False
    list_column_visibility = False
    store_ordered_ids = True
    search_url = reverse_lazy("booking:my_bookings_list")
    main_url = reverse_lazy("booking:my_bookings")
    exclude_columns_from_sorting = ["meeting_link_col", "status_col", "assigned_to_col"]
    # Rows are already scoped to host/participant in get_queryset; Booking has
    # no OWNER_FIELDS, so the generic view_own filter would hide every row.
    owner_filtration = False

    columns = [
        "booking_page",
        "booker_name",
        "booker_email",
        "start_datetime",
        ("assigned_to", "assigned_to_col"),
        ("status", "status_col"),
        ("meeting_url", "meeting_link_col"),
    ]

    @cached_property
    def col_attrs(self):
        """Make booker_name clickable to open the detail modal."""
        query_string = self.request.session.get(self.ordered_ids_key, [])
        attrs = {}
        user = self.request.user
        if user.has_perm("booking.view_booking") or user.has_perm(
            "booking.view_own_booking"
        ):
            attrs = {
                "hx-get": f"{{get_detail_url}}?instance_ids={query_string}",
                "hx-target": "#detailModalBox",
                "hx-swap": "innerHTML",
                "hx-push-url": "false",
                "hx-on:click": "openDetailModal();",
                "style": "cursor:pointer",
                "class": "hover:text-primary-600",
            }
        return [{"booker_name": {**attrs}}]

    def get_queryset(self):
        qs = super().get_queryset()
        return (
            qs.filter(_own_bookings_q(self.request.user))
            .distinct()
            .select_related("booking_page")
        )


@method_decorator(htmx_required, name="dispatch")
class BookingStatusUpdateView(LoginRequiredMixin, View):
    """Inline status update from the booking list status dropdown (POST)."""

    def post(self, request, pk):
        """Update the booking status and send a notification email if needed."""
        from ..tasks import (
            build_booking_links,
            send_booking_confirmed_emails,
            send_status_change_email,
        )
        from ..utils import (
            can_confirm_booking_slot,
            ensure_meeting_url,
            meeting_account_problem,
            user_can_confirm_booking,
        )

        booking = get_object_or_404(Booking, pk=pk)
        new_status = request.POST.get("status")
        valid = [s for s, _label in booking._meta.get_field("status").choices]
        if new_status not in valid:
            messages.error(request, _("Invalid status."))
            return ScriptResponse(msgs=True, reload=True)

        # Allowed with the change permissions, or, for a pending booking that
        # needs confirmation, to the people the page lets confirm it
        if not (
            _editable_bookings(request.user).filter(pk=booking.pk).exists()
            or (
                new_status in ("confirmed", "cancelled")
                and booking.can_be_decided_by(request.user)
            )
        ):
            messages.error(
                request, _("You are not allowed to change this booking's status.")
            )
            return ScriptResponse(msgs=True, reload=True)

        old_status = booking.status
        is_reason_form = "reason" in request.POST

        # Once a booking has been confirmed it cannot go back to Pending: the
        # customer already has the confirmation and the meeting link
        if new_status == "pending" and old_status in (
            "confirmed",
            "completed",
            "no_show",
        ):
            messages.error(
                request,
                _(
                    "A confirmed booking cannot be set back to Pending. Cancel it instead."
                ),
            )
            return ScriptResponse(msgs=True, reload=True)

        # Confirming or rejecting a pending booking on a page that needs
        # confirmation is limited to the people allowed to confirm it
        needs_confirmation = (
            old_status == "pending"
            and new_status in ("confirmed", "cancelled")
            and booking.booking_page.requires_confirmation
        )
        if needs_confirmation and not user_can_confirm_booking(request.user, booking):
            messages.error(
                request, _("You are not allowed to confirm or reject this booking.")
            )
            return ScriptResponse(msgs=True, reload=True)
        # A booking on an online page cannot be confirmed until the person it
        # is with has connected the page's meeting account
        if new_status == "confirmed" and old_status != "confirmed":
            problem = meeting_account_problem(booking)
            if problem:
                messages.error(
                    request,
                    _("%(problem)s Connect it before confirming this booking.")
                    % {"problem": problem},
                )
                return ScriptResponse(msgs=True, reload=True)

        active = ("pending", "confirmed")
        # Confirming a pending booking, or bringing a cancelled one back, must
        # not double-book a time that was taken in the meantime
        if (
            (old_status == "pending" and new_status == "confirmed")
            or (old_status not in active and new_status in active)
        ) and not can_confirm_booking_slot(
            booking, reactivating=old_status not in active
        ):
            messages.error(
                request,
                _("This time is no longer free, so the booking cannot be confirmed."),
            )
            return ScriptResponse(msgs=True, reload=True)
        if (
            new_status == "cancelled"
            and old_status != "cancelled"
            and not is_reason_form
        ):
            # Ask for a cancellation reason first; show it in the modal.
            response = render(
                request,
                "partials/booking_cancel_reason_form.html",
                {"booking": booking},
            )
            response["HX-Retarget"] = "#modalBox"
            response["HX-Reswap"] = "innerHTML"
            response.content += b"<script>openModal();</script>"
            return response

        booking.status = new_status
        update_fields = ["status"]
        if is_reason_form:
            booking.cancellation_reason = request.POST.get("reason", "").strip()
            update_fields.append("cancellation_reason")
        booking.save(update_fields=update_fields)
        links = {}
        if old_status != new_status and new_status == "confirmed":
            # The meeting link is created on confirmation, then mailed with the
            # cancel and reschedule links
            ensure_meeting_url(booking, request)
            if booking.activity_id and booking.meeting_url:
                booking.activity.meeting_url = booking.meeting_url
                booking.activity.save(update_fields=["meeting_url"])
            cancel_url, reschedule_url = build_booking_links(booking, request)
            links = {"cancel_url": cancel_url, "reschedule_url": reschedule_url}
        if old_status != new_status and new_status in ("confirmed", "cancelled"):
            import threading

            if new_status == "confirmed":
                # The assigned person is mailed too when someone else confirms
                target, kwargs = send_booking_confirmed_emails, {
                    **links,
                    "confirmed_by_id": request.user.pk,
                }
            else:
                # The cancellation window lets the team keep the reason private
                target, kwargs = send_status_change_email, {
                    **links,
                    "include_reason": request.POST.get("send_reason") == "on",
                }
            threading.Thread(
                target=target,
                args=(booking, new_status) if new_status != "confirmed" else (booking,),
                kwargs=kwargs,
                daemon=True,
            ).start()
        labels = dict(booking._meta.get_field("status").choices)
        messages.success(
            request,
            _("Status changed from %(old)s to %(new)s.")
            % {
                "old": labels.get(old_status, old_status),
                "new": labels.get(new_status, new_status),
            },
        )
        if is_reason_form:
            detail_url = booking.get_detail_url()
            return ScriptResponse(
                close=True,
                msgs=True,
                reload=True,
                extra=(
                    "var d=document.getElementById('detailModalBox');"
                    "if(d && d.innerHTML.trim()!==''){"
                    f"htmx.ajax('GET','{detail_url}',"
                    "{target:'#detailModalBox',swap:'innerHTML'});}"
                ),
            )
        # Reload the list only when changed from the detail modal, so the row behind it stays in sync.
        script = ScriptResponse(
            msgs=True, reload=request.POST.get("in_detail") == "1"
        ).content.decode()
        return HttpResponse(f"{booking.status_col()}{script}")


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required(["booking.view_booking", "booking.view_own_booking"]),
    name="dispatch",
)
class BookingDetailModalView(LoginRequiredMixin, HorillaModalDetailView):
    """Modal detail view for a single Booking."""

    model = Booking
    title = _("Booking Detail")

    def get_queryset(self):
        """Users with only view_own_booking see just their own bookings."""
        qs = super().get_queryset()
        user = self.request.user
        if not user.has_perm("booking.view_booking"):
            qs = qs.filter(_own_bookings_q(user)).distinct()
        return qs

    header = {
        "title": "booker_name",
        "subtitle": "booker_email",
        "avatar": "",
    }
    body = [
        "booking_page",
        "start_datetime",
        "end_datetime",
        (_("Status"), "status_col"),
        (_("Assigned To"), "assigned_to_col"),
        (_("Meeting URL"), "meeting_link_col"),
        "booker_timezone",
        "cancellation_reason",
    ]


@method_decorator(htmx_required, name="dispatch")
@method_decorator(permission_required("booking.change_booking"), name="dispatch")
class BookingAssignView(LoginRequiredMixin, View):
    """Assign a free team member to a booking on a manually assigned team page."""

    def post(self, request, pk):
        """Save the chosen team member, ignoring members who are not free."""
        import threading

        from django.db import transaction

        from ..models import build_public_booking_url
        from ..tasks import send_approval_request_email, send_assignment_email
        from ..utils import get_free_members

        booking = get_object_or_404(Booking, pk=pk)
        page = booking.booking_page
        # Reload the list only when assigned from the detail window, so the
        # row behind it stays in sync. In the list the dropdown updates itself.
        script = ScriptResponse(
            msgs=True, reload=request.POST.get("in_detail") == "1"
        ).content.decode()

        if (
            page.booking_mode != "round_robin"
            or page.assignment_mode != "manual"
            or booking.status not in ("pending", "confirmed")
        ):
            messages.error(request, _("This booking cannot be assigned."))
            return HttpResponse(f"{booking.assigned_to_col()}{script}")

        raw = request.POST.get("assigned_to", "")
        new_id = int(raw) if raw.isdigit() else None
        if new_id == booking.assigned_to_id:
            return HttpResponse(booking.assigned_to_col())
        if new_id is None:
            # Once a person is chosen the booking can only move to someone else
            messages.error(
                request,
                _("A booking cannot be left unassigned. Choose another person."),
            )
            return HttpResponse(f"{booking.assigned_to_col()}{script}")

        with transaction.atomic():
            BookingPage.all_objects.select_for_update().get(pk=page.pk)
            if new_id is not None:
                free_ids = get_free_members(
                    page,
                    booking.start_datetime,
                    booking.end_datetime,
                    exclude_booking=booking,
                )
                if new_id not in free_ids:
                    messages.error(
                        request, _("That team member is not free at this time.")
                    )
                    return HttpResponse(f"{booking.assigned_to_col()}{script}")
            booking.assigned_to_id = new_id
            booking.save(update_fields=["assigned_to"])

        if booking.activity_id:
            owner = booking.assigned_to or page.host
            booking.activity.owner = owner
            booking.activity.meeting_host = owner
            booking.activity.save(update_fields=["owner", "meeting_host"])

        if booking.assigned_to_id:
            review_url = build_public_booking_url(
                reverse_lazy("booking:my_bookings"), request=request
            )
            needs_confirmation = (
                booking.status == "pending"
                and page.requires_confirmation
                and page.confirmed_by == "assigned_member"
            )
            threading.Thread(
                target=(
                    send_approval_request_email
                    if needs_confirmation
                    else send_assignment_email
                ),
                args=(booking, review_url),
                daemon=True,
            ).start()

        messages.success(request, _("Booking assigned."))
        return HttpResponse(f"{booking.assigned_to_col()}{script}")
