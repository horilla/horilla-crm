"""
Emails the booking app sends when a booking is made.
"""

import logging
import threading

logger = logging.getLogger(__name__)


def send_booking_submitted_mail(booking):
    """
    Email the booker (and the approver, for a pending booking) after a booking.

    Runs in a background thread so the visitor is not kept waiting. The links
    are built here, while the request is still available.
    """
    from horilla.contrib.utils.middlewares import get_current_request
    from horilla.urls import reverse_lazy

    from .models import build_public_booking_url
    from .tasks import send_booking_submitted_emails

    booking_pk = booking.pk
    token = booking.cancellation_token
    request = get_current_request()
    cancel_url = build_public_booking_url(
        reverse_lazy("booking:booking_cancel", kwargs={"token": token}),
        request=request,
    )
    reschedule_url = build_public_booking_url(
        reverse_lazy("booking:booking_reschedule", kwargs={"token": token}),
        request=request,
    )
    review_url = build_public_booking_url(
        reverse_lazy("booking:my_bookings"), request=request
    )

    def _send():
        try:
            from .models import Booking

            booking = Booking.all_objects.select_related(
                "booking_page__host", "booking_page", "assigned_to"
            ).get(pk=booking_pk)
            send_booking_submitted_emails(
                booking,
                cancel_url=cancel_url,
                reschedule_url=reschedule_url,
                review_url=review_url,
            )
        except Exception:
            logger.exception("Booking emails failed for booking pk=%s", booking_pk)

    threading.Thread(target=_send, daemon=True).start()
