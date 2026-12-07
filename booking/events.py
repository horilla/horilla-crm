"""
Events the booking app sends, and how it uses the replies.

The booking app does not know who listens. Other modules react by name through
``horilla.contrib.core.events``, and this app imports none of them.

meeting.scheduled
-----------------
Sent once, right after a customer's booking is saved.

Payload (plain values only):
    source           "booking"
    reference_id     id of the booking
    status           "pending" or "confirmed"
    title            name of the booking page, up to 100 characters
    name             the customer's name
    email            the customer's email
    start, end       aware datetimes of the meeting
    is_online        True for an online meeting
    meeting_provider "zoom", "google_meet", "ms_teams" or ""
    meeting_url      the meeting link, "" when there is none yet
    location         where it takes place, "" when online
    owner_id         id of the user the meeting is with
    participant_ids  ids of other users who join
    company_id       id of the company, or None

A listener may reply with a dict. This app uses these keys when present:
    meeting_id       id of the meeting record the listener created
Every reply is also kept on the booking, so nothing a listener returns is lost.
"""

# Standard library imports
import json

# Third-party imports (Django)
from django.core.serializers.json import DjangoJSONEncoder

MEETING_SCHEDULED = "meeting.scheduled"


def meeting_payload(booking):
    """The ``meeting.scheduled`` payload for `booking`."""
    page = booking.booking_page
    owner_id = booking.assigned_to_id or page.host_id
    participants = (
        []
        if page.booking_mode == "round_robin"
        else list(page.participants.values_list("id", flat=True))
    )
    return {
        "source": "booking",
        "reference_id": booking.pk,
        "status": booking.status,
        "title": f"{page.title}"[:100],
        "name": booking.booker_name,
        "email": booking.booker_email,
        "start": booking.start_datetime,
        "end": booking.end_datetime,
        "is_online": bool(page.is_online),
        "meeting_provider": page.meeting_provider if page.is_online else "",
        "meeting_url": booking.meeting_url or "",
        "location": page.location or "",
        "owner_id": owner_id,
        "participant_ids": participants,
        "company_id": booking.company_id or page.company_id,
    }


def apply_replies(booking, replies):
    """Keep what listeners returned: link the meeting record, store the replies."""
    if not replies:
        return
    update_fields = []
    for reply in replies:
        meeting_id = reply.get("meeting_id")
        if meeting_id and not booking.activity_id:
            booking.activity_id = meeting_id
            update_fields.append("activity")
    info = booking.additional_info or {}
    info["event_replies"] = json.loads(json.dumps(replies, cls=DjangoJSONEncoder))
    booking.additional_info = info
    update_fields.append("additional_info")
    booking.save(update_fields=update_fields)
