"""Home dashboard table for bookings: the upcoming bookings of the user."""

# First party imports (Horilla)
from horilla.contrib.dashboard.utils import DefaultDashboardGenerator
from horilla.utils import timezone
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .models import Booking


def create_upcoming_bookings_table(generator, model_info):
    """
    Upcoming bookings the user hosts or takes part in (My Bookings), soonest first.

    ``None`` when there are none, so the table only shows when there is something.
    """
    from .views.booking_list import _own_bookings_q

    bookings = (
        Booking.objects.filter(
            _own_bookings_q(generator.user),
            start_datetime__gte=timezone.now(),
            status__in=["pending", "confirmed"],
        )
        .distinct()
        .select_related("booking_page")
        .order_by("start_datetime")
    )
    if not bookings.exists():
        return None
    return generator.build_table_from_queryset(
        Booking,
        bookings,
        title=_("Upcoming Bookings"),
        description=_("Meetings booked with you"),
        view_id="home-upcoming-bookings",
        no_record_msg="",
        table_fields=[
            {"name": "booker_name", "verbose_name": _("Booker")},
            {"name": "start_datetime", "verbose_name": _("Starts")},
            {"name": "meeting_link_col", "verbose_name": _("Meeting")},
        ],
        sortable=False,
    )


DefaultDashboardGenerator.extra_models.append(
    {
        "model": Booking,
        "name": _("Bookings"),
        "icon": "fa-calendar-check",
        "color": "green",
        "order": 0.3,
        "scopes": ["my"],
        "own_data": True,
        "table_func": create_upcoming_bookings_table,
        "table_keys": ["table.upcoming_bookings"],
    }
)
