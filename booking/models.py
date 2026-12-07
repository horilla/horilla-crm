"""
Models for the horilla_booking app
"""

# Standard library imports
import uuid

# Third-party imports (Django)
from django.conf import settings

from horilla.contrib.core.models import HorillaCoreModel
from horilla.contrib.utils.methods import render_template

# First party imports (Horilla)
from horilla.db import models
from horilla.urls import reverse
from horilla.utils.translation import gettext_lazy as _
from horilla.utils.urls import build_absolute_url as build_public_booking_url

MEETING_PROVIDER_CHOICES = [
    ("zoom", _("Zoom")),
    ("google_meet", _("Google Meet")),
    ("ms_teams", _("Microsoft Teams")),
]

BOOKING_STATUS_CHOICES = [
    ("pending", _("Pending")),
    ("confirmed", _("Confirmed")),
    ("cancelled", _("Cancelled")),
    ("completed", _("Completed")),
    ("no_show", _("No Show")),
]

BOOKING_MODE_CHOICES = [
    ("single", _("Group")),
    ("round_robin", _("One-to-One")),
]

ASSIGNMENT_MODE_CHOICES = [
    ("automatic", _("Automatic")),
    ("manual", _("Manual")),
]

ASSIGNMENT_RULE_CHOICES = [
    ("least_booked", _("Least Booked")),
    ("rotate", _("Rotate")),
]

CONFIRMED_BY_CHOICES = [
    ("assigned_member", _("Assigned Member")),
    ("admin", _("Page Host")),
]


class BookingPage(HorillaCoreModel):
    """
    Represents a public-facing booking calendar page.
    Visitors can book a meeting via the page's public URL.
    A company BusinessHour must exist before a page can be created.
    """

    business_hour = models.ForeignKey(
        "core.BusinessHour",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="booking_pages",
        verbose_name=_("Business Hour"),
        help_text=_("Company business hours that govern available booking slots."),
    )
    shift_hour = models.ForeignKey(
        "core.ShiftHour",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_pages",
        verbose_name=_("Shift Hours"),
        help_text=_(
            "Use shift hours schedule for slot availability instead of business hours."
        ),
    )
    slug = models.SlugField(
        max_length=100,
        unique=True,
        verbose_name=_("Slug"),
        help_text=_("Unique URL identifier for the booking page."),
    )
    title = models.CharField(max_length=200, verbose_name=_("Title"))
    description = models.TextField(blank=True, verbose_name=_("Description"))
    duration = models.PositiveIntegerField(
        default=30,
        verbose_name=_("Duration (minutes)"),
    )
    is_online = models.BooleanField(
        default=True,
        verbose_name=_("Online Meeting"),
    )
    meeting_provider = models.CharField(
        max_length=20,
        choices=MEETING_PROVIDER_CHOICES,
        blank=True,
        verbose_name=_("Meeting Provider"),
        help_text=_("Required when Online Meeting is enabled."),
    )
    location = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("Location"),
        help_text=_("Physical address for in-person meetings."),
    )
    buffer_before = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Buffer Before (minutes)"),
    )
    buffer_after = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Buffer After (minutes)"),
    )
    max_per_day = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Max Bookings Per Day"),
        help_text=_(
            "Leave blank for unlimited. Group: the most bookings the page takes "
            "in a day. One-to-One: the most bookings each person takes in a day, "
            "and a day closes when everyone has reached it."
        ),
    )
    advance_notice = models.PositiveIntegerField(
        default=60,
        verbose_name=_("Advance Notice (minutes)"),
        help_text=_("Minimum notice required before a booking can be made."),
    )
    booking_window = models.PositiveIntegerField(
        default=30,
        verbose_name=_("Booking Window (days)"),
        help_text=_("How many days into the future visitors can book."),
    )
    questions = models.JSONField(
        default=list,
        blank=True,
        verbose_name=_("Custom Questions"),
        help_text=_("List of questions to ask the booker."),
    )
    reminder_hours = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Reminder (hours before)"),
        help_text=_(
            "Send reminder email X hours before the meeting. Leave blank to disable."
        ),
    )
    allow_reschedule = models.BooleanField(
        default=True,
        verbose_name=_("Allow Rescheduling"),
    )
    reschedule_cutoff_days = models.PositiveIntegerField(
        default=1,
        verbose_name=_("Reschedule Cutoff (days)"),
        help_text=_("Prevent rescheduling if less than X days before the meeting."),
    )
    allow_cancel = models.BooleanField(
        default=True,
        verbose_name=_("Allow Cancellation"),
    )
    cancel_cutoff_days = models.PositiveIntegerField(
        default=1,
        verbose_name=_("Cancel Cutoff (days)"),
        help_text=_("Prevent cancellation if less than X days before the meeting."),
    )
    primary_color = models.CharField(
        max_length=7,
        default="#e54f38",
        verbose_name=_("Brand Color"),
        help_text=_("Hex color used on the public booking page (e.g. #e54f38)."),
    )
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="booking_pages",
        verbose_name=_("Host"),
    )
    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="participant_booking_pages",
        verbose_name=_("Participants"),
        help_text=_(
            "People who join the meeting. Group: all of them join every meeting. One-to-One: one of them is picked for each booking. At least one participant is required. On a One-to-One page, a person with pending or confirmed bookings cannot be removed."
        ),
    )

    confirmation_mail_template = models.ForeignKey(
        "mail.HorillaMailTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_confirmation_pages",
        verbose_name=_("Confirmation Email Template"),
        help_text=_("Optional. Overrides the default confirmation email design."),
    )
    cancellation_mail_template = models.ForeignKey(
        "mail.HorillaMailTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_cancellation_pages",
        verbose_name=_("Cancellation Email Template"),
        help_text=_("Optional. Overrides the default cancellation email design."),
    )
    reschedule_mail_template = models.ForeignKey(
        "mail.HorillaMailTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_reschedule_pages",
        verbose_name=_("Reschedule Email Template"),
        help_text=_("Optional. Overrides the default reschedule email design."),
    )
    mail_configuration = models.ForeignKey(
        "mail.HorillaMailConfiguration",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_pages",
        limit_choices_to={"mail_channel": "outgoing"},
        verbose_name=_("Outgoing Mail Server"),
        help_text=_(
            "Booking emails for this page are sent from this server. Pages "
            "created before this option existed keep using the company's primary "
            "outgoing mail server until one is chosen here."
        ),
    )

    booking_mode = models.CharField(
        max_length=20,
        choices=BOOKING_MODE_CHOICES,
        default="single",
        verbose_name=_("Meeting Type"),
        help_text=_(
            "Group: the host and all participants join every meeting, and a time is shown only when all of them are free. One-to-One: one free participant is picked for each booking, and a time stays open while at least one participant is free."
        ),
    )
    assignment_mode = models.CharField(
        max_length=20,
        choices=ASSIGNMENT_MODE_CHOICES,
        default="automatic",
        verbose_name=_("Assignment Mode"),
        help_text=_(
            "One-to-One only. Customers do not choose the person. Automatic: the "
            "system picks one. Manual: a user with permission picks one after the "
            "booking is made."
        ),
    )
    assignment_rule = models.CharField(
        max_length=20,
        choices=ASSIGNMENT_RULE_CHOICES,
        default="least_booked",
        verbose_name=_("Assignment Rule"),
        help_text=_(
            "Used when the assignment mode is automatic. Least Booked: the person "
            "with the fewest bookings in the last 30 days gets the next one, so "
            "bookings are shared evenly. Rotate: bookings go to each person in "
            "turn, starting with whoever was assigned longest ago."
        ),
    )
    requires_confirmation = models.BooleanField(
        default=False,
        verbose_name=_("Require Confirmation"),
        help_text=_(
            "Bookings stay pending until they are confirmed. The meeting link and "
            "confirmation email are sent only after confirmation."
        ),
    )
    confirmed_by = models.CharField(
        max_length=20,
        choices=CONFIRMED_BY_CHOICES,
        default="assigned_member",
        verbose_name=_("Confirmed By"),
        help_text=_(
            "Who confirms or rejects a pending booking. Assigned Member: the "
            "person the booking is assigned to. Page Host: the person who owns "
            "this booking page. Superusers can always confirm."
        ),
    )
    auto_cancel_hours = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Auto Cancel After Hours"),
        help_text=_(
            "Number of hours a pending booking waits for confirmation. After that "
            "it is cancelled and the slot is released. 0 means never auto cancel."
        ),
    )
    pending_blocks_slot = models.BooleanField(
        default=True,
        verbose_name=_("Pending Bookings Block the Slot"),
        help_text=_(
            "When on, a pending booking uses up its slot until it is confirmed or "
            "cancelled."
        ),
    )

    OWNER_FIELDS = ["host"]

    class Meta:
        """Meta options for BookingPage."""

        verbose_name = _("Booking Page")
        verbose_name_plural = _("Booking Pages")
        ordering = ["-created_at"]

    def __str__(self):
        return str(self.title)

    def get_public_url(self, request=None):
        """Return the absolute public booking URL."""

        path = reverse("booking:public_booking", kwargs={"slug": self.slug})
        return build_public_booking_url(path, request=request)

    def get_edit_url(self):
        """Return the URL for editing this booking page."""

        return reverse("booking:booking_page_edit", kwargs={"pk": self.pk})

    def get_delete_url(self):
        """Return the URL for deleting this booking page."""

        return reverse("booking:booking_page_delete", kwargs={"pk": self.pk})

    def get_availability_url(self):
        """Return the URL for managing availability of this booking page."""

        return reverse("booking:booking_availability", kwargs={"pk": self.pk})

    def get_embed_url(self):
        """Return the embed URL for this booking page."""

        return reverse("booking:booking_embed", kwargs={"pk": self.pk})

    def get_detail_url(self):
        """Return the detail URL for this booking page."""

        return reverse("booking:booking_page_detail", kwargs={"pk": self.pk})


class Booking(HorillaCoreModel):
    """
    Represents an individual booking made via a BookingPage.
    Linked to a Lead or Contact and a Meeting Activity upon creation.
    """

    booking_page = models.ForeignKey(
        BookingPage,
        on_delete=models.CASCADE,
        related_name="bookings",
        verbose_name=_("Booking Page"),
    )
    booker_name = models.CharField(max_length=200, verbose_name=_("Booker Name"))
    booker_email = models.EmailField(verbose_name=_("Booker Email"))
    start_datetime = models.DateTimeField(verbose_name=_("Start Date & Time"))
    end_datetime = models.DateTimeField(verbose_name=_("End Date & Time"))
    status = models.CharField(
        max_length=20,
        choices=BOOKING_STATUS_CHOICES,
        default="pending",
        verbose_name=_("Status"),
    )
    answers = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Question Answers"),
    )
    meeting_url = models.URLField(
        blank=True,
        verbose_name=_("Meeting URL"),
    )
    cancellation_token = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
        verbose_name=_("Cancellation Token"),
    )
    cancellation_reason = models.TextField(
        blank=True,
        verbose_name=_("Cancellation Reason"),
    )
    booker_timezone = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name=_("Booker Timezone"),
    )
    confirmation_requested_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Confirmation Requested At"),
        help_text=_(
            "When the booking started waiting for confirmation. Used by the "
            "auto-cancel timer."
        ),
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_bookings",
        verbose_name=_("Assigned To"),
        help_text=_("Team member taking this booking. Empty on older bookings."),
    )
    activity = models.OneToOneField(
        "activity.Activity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking",
        verbose_name=_("Meeting Activity"),
    )

    class Meta:
        """Meta options for Booking."""

        verbose_name = _("Booking")
        verbose_name_plural = _("Bookings")
        ordering = ["-start_datetime"]
        indexes = [
            models.Index(fields=["booking_page", "start_datetime"]),
            models.Index(fields=["booker_email"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self):
        return f"{self.booker_name} — {self.start_datetime:%Y-%m-%d %H:%M}"

    def get_detail_url(self):
        """Return the URL for viewing this booking's detail modal."""

        return reverse("booking:booking_detail_modal", kwargs={"pk": self.pk})

    @staticmethod
    def _current_user():
        """The user of the request being rendered, if any."""
        from horilla.contrib.utils.middlewares import get_current_request

        request = get_current_request()
        return getattr(request, "user", None) if request else None

    def can_be_decided_by(self, user) -> bool:
        """
        Whether `user` may confirm or reject this booking because the page
        lets them: it is pending and the user is one of the people allowed to
        confirm it. This does not depend on the user's role permissions.
        """
        from .utils import user_can_confirm_booking

        return self.status == "pending" and user_can_confirm_booking(user, self)

    def status_col(self):
        """
        Return the status dropdown for the booking list views. Users who can
        change the booking, and the person it is assigned to, see every status.
        The page host and superusers who may only confirm or reject a pending
        booking see just Pending, Confirmed and Cancelled. Everyone else sees
        it read only. A confirmed booking is never offered Pending again.
        """
        user = self._current_user()
        choices = BOOKING_STATUS_CHOICES
        if user is None:
            editable = True
        elif not user.is_authenticated:
            editable = False
        elif (
            user.has_perm("booking.change_booking")
            or user.has_perm("booking.change_own_booking")
            or self.assigned_to_id == user.pk
        ):
            editable = True
        elif self.can_be_decided_by(user):
            editable = True
            choices = [
                c for c in choices if c[0] in ("pending", "confirmed", "cancelled")
            ]
        else:
            editable = False
        if self.status in ("confirmed", "completed", "no_show"):
            # Once confirmed, a booking cannot go back to waiting for confirmation
            choices = [c for c in choices if c[0] != "pending"]
        return render_template(
            path="partials/booking_status_col.html",
            context={
                "instance": self,
                "status_choices": choices,
                "read_only": not editable,
            },
        )

    def assigned_to_col(self):
        """
        Show who takes this booking. On a manually assigned team page, also a
        dropdown of the free team members to assign one.
        """
        page = self.booking_page
        current = self.assigned_to
        user = self._current_user()
        can_assign = user is None or (
            user.is_authenticated and user.has_perm("booking.change_booking")
        )
        if (
            not can_assign
            or page.booking_mode != "round_robin"
            or page.assignment_mode != "manual"
            or self.status not in ("pending", "confirmed")
        ):
            return str(current) if current else "—"

        from .utils import get_free_members

        free_ids = set(
            get_free_members(
                page, self.start_datetime, self.end_datetime, exclude_booking=self
            )
        )
        if current:
            free_ids.add(current.pk)
        # The person it is assigned to is always in the list, even if they have
        # since left the page's participants
        from django.contrib.auth import get_user_model

        candidates = (
            get_user_model()
            .objects.filter(pk__in=free_ids)
            .order_by("first_name", "last_name", "username")
        )
        return render_template(
            path="partials/booking_assign_col.html",
            context={"instance": self, "candidates": candidates, "current": current},
        )

    def meeting_link_col(self):
        """Return a clickable Join link when this booking has a meeting URL."""
        if self.meeting_url:
            return render_template(
                path="partials/meeting_join_link.html",
                context={"meeting_url": self.meeting_url},
            )
        return "—"
