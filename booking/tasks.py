"""
Celery tasks for horilla_booking — booking reminder emails.
"""

# Standard library imports
import logging
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from celery import shared_task

# Third-party imports (Django)
from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection

from horilla.contrib.mail.models import HorillaMailConfiguration
from horilla.contrib.utils.middlewares import _thread_local

# First party imports (Horilla)
from horilla.db.models import Q
from horilla.urls import reverse_lazy
from horilla.utils import timezone
from horilla.utils.branding import load_branding
from horilla.utils.html import escape


def _format_for_booker(booking):
    """Return formatted start/end strings in the booker's own timezone."""
    try:
        tz = (
            ZoneInfo(booking.booker_timezone)
            if booking.booker_timezone
            else timezone.get_current_timezone()
        )
    except (ZoneInfoNotFoundError, KeyError):
        tz = timezone.get_current_timezone()
    local_start = booking.start_datetime.astimezone(tz)
    local_end = booking.end_datetime.astimezone(tz)
    tz_label = str(tz)
    start_str = local_start.strftime("%A, %B %d, %Y at %I:%M %p")
    end_str = local_end.strftime("%I:%M %p")
    return f"{start_str} – {end_str} ({tz_label})"


def _format_for_host(booking):
    """Return formatted start/end strings in the server/host timezone."""
    local_start = timezone.localtime(booking.start_datetime)
    local_end = timezone.localtime(booking.end_datetime)
    tz_label = str(timezone.get_current_timezone())
    start_str = local_start.strftime("%A, %B %d, %Y at %I:%M %p")
    end_str = local_end.strftime("%I:%M %p")
    return f"{start_str} – {end_str} ({tz_label})"


logger = logging.getLogger(__name__)


@shared_task
def send_booking_reminders():
    """
    Runs every 15 minutes via Celery Beat.
    Sends reminder emails for bookings whose reminder_at falls within
    the current 15-minute window.
    """
    from .models import Booking  # lazy — Celery imports tasks before apps are ready

    now = timezone.now()
    window_end = now + timedelta(minutes=15)

    # A booking still waiting for confirmation has no meeting link yet, so it
    # gets no reminder on pages that require confirmation
    bookings = (
        Booking.all_objects.filter(
            Q(status="confirmed")
            | Q(status="pending", booking_page__requires_confirmation=False),
            booking_page__reminder_hours__isnull=False,
            start_datetime__gt=now,
        )
        .exclude(
            # An online booking with no meeting link yet has nothing to join
            status="pending",
            booking_page__is_online=True,
            meeting_url="",
        )
        .select_related("booking_page", "booking_page__host", "assigned_to")
    )

    sent = 0
    for booking in bookings:
        remind_at = booking.start_datetime - timedelta(
            hours=booking.booking_page.reminder_hours
        )
        if now <= remind_at < window_end:
            try:
                _send_reminder_email(booking)
                sent += 1
            except Exception:
                logger.exception(
                    "Failed to send reminder for booking pk=%s", booking.pk
                )

    logger.info("send_booking_reminders: sent %d reminder(s)", sent)
    return sent


@shared_task
def auto_cancel_pending_bookings():
    """
    Runs every 15 minutes via Celery Beat.
    Cancels bookings that waited longer than the page's "auto-cancel after"
    hours for confirmation, releases their slot and tells the booker.
    """
    from .models import Booking  # lazy — Celery imports tasks before apps are ready

    now = timezone.now()
    pending = Booking.all_objects.filter(
        status="pending",
        booking_page__requires_confirmation=True,
        booking_page__auto_cancel_hours__gt=0,
    ).select_related("booking_page", "booking_page__host", "assigned_to")

    cancelled = 0
    for booking in pending:
        waiting_since = booking.confirmation_requested_at or booking.created_at
        deadline = waiting_since + timedelta(
            hours=booking.booking_page.auto_cancel_hours
        )
        if deadline > now:
            continue
        try:
            booking.status = "cancelled"
            booking.cancellation_reason = "Not confirmed in time"
            booking.save(update_fields=["status", "cancellation_reason"])
            send_status_change_email(booking, "cancelled")
            cancelled += 1
        except Exception:
            logger.exception("Failed to auto-cancel booking pk=%s", booking.pk)

    logger.info("auto_cancel_pending_bookings: cancelled %d booking(s)", cancelled)
    return cancelled


def _get_mail_config(company, page=None):
    """
    The outgoing mail server to use: the one chosen on the booking page, else
    (older pages) the company's primary outgoing server.
    """
    chosen = getattr(page, "mail_configuration", None)
    if chosen is not None:
        return chosen
    return (
        HorillaMailConfiguration.objects.filter(
            company=company, mail_channel="outgoing", is_primary=True
        ).first()
        or HorillaMailConfiguration.objects.filter(
            company=company, mail_channel="outgoing"
        ).first()
    )


def _get_connection(mail_config):
    """Open a connection that sends through `mail_config`."""
    if not mail_config:
        return get_connection()
    # The mail backend picks its server from this thread-local when it opens
    previous = getattr(_thread_local, "from_mail_id", None)
    _thread_local.from_mail_id = mail_config.pk
    try:
        return get_connection("horilla.contrib.mail.backends.HorillaDefaultMailBackend")
    finally:
        _thread_local.from_mail_id = previous


def _send_reminder_email(booking):
    """Send an HTML reminder email to the booker."""
    from .models import build_public_booking_url  # lazy — see send_booking_reminders

    page = booking.booking_page
    company = booking.company
    mail_config = _get_mail_config(company, page)

    start_str = _format_for_booker(booking)
    host_label = _user_label(_booking_member(booking))

    if page.is_online and booking.meeting_url:
        location_line = (
            f"<p>&#128279; <strong>Join:</strong> "
            f'<a href="{booking.meeting_url}">{booking.meeting_url}</a></p>'
        )
    elif page.location:
        location_line = f"<p>&#128205; <strong>Location:</strong> {page.location}</p>"
    else:
        location_line = ""

    cancel_url = build_public_booking_url(
        reverse_lazy(
            "booking:booking_cancel", kwargs={"token": booking.cancellation_token}
        )
    )
    reschedule_url = build_public_booking_url(
        reverse_lazy(
            "booking:booking_reschedule", kwargs={"token": booking.cancellation_token}
        )
    )

    html_body = f"""
<div style="max-width:600px;margin:auto;background:white;border-radius:12px;padding:32px;font-family:sans-serif">
  <h2 style="color:#111;margin-bottom:6px">&#128337; Meeting Reminder</h2>
  <p style="color:#555;margin-bottom:20px">This is a reminder for your upcoming meeting.</p>
  <div style="background:#f9fafb;border-left:4px solid #e54f38;border-radius:6px;padding:16px;margin-bottom:20px">
    <p style="margin:4px 0"><strong>{page.title}</strong></p>
    <p style="margin:4px 0;color:#555">&#128197; {start_str}</p>
    <p style="margin:4px 0;color:#555">&#128100; Host: {host_label}</p>
    {location_line}
  </div>
  <p style="font-size:12px;color:#999">
    <a href="{reschedule_url}" style="color:#e54f38">Reschedule</a> &nbsp;|&nbsp;
    <a href="{cancel_url}" style="color:#999">Cancel</a>
  </p>
</div>"""

    plain_body = (
        f"Reminder: {page.title}\n" f"When: {start_str}\n" f"Host: {host_label}\n"
    )

    from_email = getattr(mail_config, "from_email", None) or getattr(
        settings, "DEFAULT_FROM_EMAIL", "noreply@example.com"
    )

    try:
        msg = EmailMultiAlternatives(
            subject=f"Reminder: {page.title}",
            body=plain_body,
            from_email=from_email,
            to=[booking.booker_email],
            connection=_get_connection(mail_config),
        )
        msg.attach_alternative(html_body, "text/html")
        msg.send()
        logger.info(
            "Sent reminder to %s for booking pk=%s", booking.booker_email, booking.pk
        )
    except Exception:
        logger.exception("Email send error for booking pk=%s", booking.pk)


def _booking_member(booking):
    """The person taking a booking: the assigned team member, else the page host."""
    return booking.assigned_to or booking.booking_page.host


def _user_label(user):
    return user.get_full_name() or user.username


def build_booking_links(booking, request=None):
    """Return (cancel_url, reschedule_url) public links for a booking."""
    from .models import build_public_booking_url  # lazy — avoids a circular import

    token = booking.cancellation_token
    cancel_url = build_public_booking_url(
        reverse_lazy("booking:booking_cancel", kwargs={"token": token}),
        request=request,
    )
    reschedule_url = build_public_booking_url(
        reverse_lazy("booking:booking_reschedule", kwargs={"token": token}),
        request=request,
    )
    return cancel_url, reschedule_url


def _send_mail(subject, plain_body, html_body, to, company, log_label, page=None):
    """Send one HTML email through the company's mail configuration."""
    if not to:
        return
    mail_config = _get_mail_config(company, page)
    from_email = getattr(mail_config, "from_email", None) or getattr(
        settings, "DEFAULT_FROM_EMAIL", "noreply@example.com"
    )
    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=plain_body,
            from_email=from_email,
            to=to,
            connection=_get_connection(mail_config),
        )
        msg.attach_alternative(html_body, "text/html")
        msg.send()
    except Exception:
        logger.exception("%s failed", log_label)


def send_booking_pending_email(booking, cancel_url=""):
    """Tell the booker the request was received and is waiting for confirmation."""
    page = booking.booking_page
    company = booking.company
    time_line = _format_for_booker(booking)
    member_name = _user_label(_booking_member(booking))
    company_name = str(company) if company else str(load_branding()["TITLE"])

    cancel_row = (
        f'<p style="text-align:center;font-size:12px;color:#888;margin-top:16px">'
        f'<a href="{escape(cancel_url)}" style="color:#888;text-decoration:none;">'
        f"Cancel request</a></p>"
        if cancel_url
        else ""
    )
    html_body = f"""
<div style="max-width:650px;margin:auto;background:white;border-radius:12px;padding:35px;box-shadow:0 4px 12px rgba(0,0,0,0.08)">
  <h2 style="color:#000000;text-align:center;font-size:24px;margin-bottom:25px">
    Booking Request Received
  </h2>
  <p style="font-size:14px;color:#333;line-height:1.6">
    Thank you, {escape(booking.booker_name)}. We received your request and it is
    waiting for confirmation. You will get another email with the meeting
    details as soon as it is confirmed.
  </p>
  <div style="margin:20px 0;padding:15px;background:#fdf2f1;border-left:4px solid #e54f38;border-radius:6px">
    <p style="margin:6px 0;font-size:14px;color:#333">
      &#128197; <strong>Title:</strong> {escape(page.title)}
    </p>
    <p style="margin:6px 0;font-size:14px;color:#333">
      &#128336; <strong>Requested time:</strong> {escape(time_line)}
    </p>
    <p style="margin:6px 0;font-size:14px;color:#333">
      &#128100; <strong>With:</strong> {escape(member_name)}
    </p>
  </div>
  {cancel_row}
  <hr style="margin:30px 0;border:none;border-top:1px solid #eee">
  <p style="font-size:12px;color:#888;text-align:center;line-height:1.5">
    This message was sent via <strong>{escape(company_name)}</strong>.<br>
    If you were not expecting this, please ignore this email.
  </p>
</div>"""
    plain_body = (
        f"We received your booking request and it is waiting for confirmation. "
        f"You will get another email with the meeting details once it is "
        f"confirmed.\n\nTitle: {page.title}\nRequested time: {time_line}\n"
        f"With: {member_name}\n" + (f"Cancel: {cancel_url}\n" if cancel_url else "")
    )
    _send_mail(
        f"Booking Request Received: {page.title}",
        plain_body,
        html_body,
        [booking.booker_email],
        company,
        f"Pending email for booking pk={booking.pk}",
        page=page,
    )


def get_confirmation_recipients(booking):
    """
    Users who should be asked to confirm a pending booking.

    The assigned member when the page lets the assigned member confirm,
    otherwise (or when nobody is assigned yet) the page host.
    """
    page = booking.booking_page
    if page.confirmed_by == "assigned_member" and booking.assigned_to_id:
        return [booking.assigned_to]
    return [page.host]


def send_approval_request_email(booking, review_url=""):
    """Ask whoever can confirm a pending booking to review it."""
    page = booking.booking_page
    recipients = [u.email for u in get_confirmation_recipients(booking) if u.email]
    if not recipients:
        return
    time_line = _format_for_host(booking)
    unassigned_note = (
        "<p style='font-size:14px;color:#333'>This booking has no team member "
        "assigned yet.</p>"
        if page.booking_mode == "round_robin" and not booking.assigned_to_id
        else ""
    )
    button = (
        f'<div style="text-align:center;margin-top:25px"><a href="{escape(review_url)}" '
        f'style="display:inline-block;padding:10px 20px;background-color:#e54f38;'
        f'color:white;text-decoration:none;border-radius:6px;font-weight:500">'
        f"Review Booking</a></div>"
        if review_url
        else ""
    )
    html_body = f"""
<div style="max-width:650px;margin:auto;background:white;border-radius:12px;padding:35px;box-shadow:0 4px 12px rgba(0,0,0,0.08)">
  <h2 style="color:#000000;text-align:center;font-size:24px;margin-bottom:25px">
    Booking Needs Your Confirmation
  </h2>
  <div style="margin:20px 0;padding:15px;background:#fdf2f1;border-left:4px solid #e54f38;border-radius:6px">
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>Page:</strong> {escape(page.title)}</p>
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>When:</strong> {escape(time_line)}</p>
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>Booker:</strong> {escape(booking.booker_name)} ({escape(booking.booker_email)})</p>
  </div>
  {unassigned_note}
  {button}
</div>"""
    plain_body = (
        f"A booking needs your confirmation.\n\nPage: {page.title}\n"
        f"When: {time_line}\nBooker: {booking.booker_name} ({booking.booker_email})\n"
        + (f"Review: {review_url}\n" if review_url else "")
    )
    _send_mail(
        f"Booking needs confirmation: {page.title}",
        plain_body,
        html_body,
        recipients,
        booking.company,
        f"Approval request for booking pk={booking.pk}",
        page=page,
    )


def send_assignment_email(booking, review_url=""):
    """Tell a team member a booking was assigned to them."""
    member = booking.assigned_to
    if member is None or not member.email:
        return
    page = booking.booking_page
    time_line = _format_for_host(booking)
    button = (
        f'<div style="text-align:center;margin-top:25px"><a href="{escape(review_url)}" '
        f'style="display:inline-block;padding:10px 20px;background-color:#e54f38;'
        f'color:white;text-decoration:none;border-radius:6px;font-weight:500">'
        f"View Booking</a></div>"
        if review_url
        else ""
    )
    html_body = f"""
<div style="max-width:650px;margin:auto;background:white;border-radius:12px;padding:35px;box-shadow:0 4px 12px rgba(0,0,0,0.08)">
  <h2 style="color:#000000;text-align:center;font-size:24px;margin-bottom:25px">
    A Booking Was Assigned to You
  </h2>
  <div style="margin:20px 0;padding:15px;background:#fdf2f1;border-left:4px solid #e54f38;border-radius:6px">
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>Page:</strong> {escape(page.title)}</p>
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>When:</strong> {escape(time_line)}</p>
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>Booker:</strong> {escape(booking.booker_name)} ({escape(booking.booker_email)})</p>
  </div>
  {button}
</div>"""
    plain_body = (
        f"A booking was assigned to you.\n\nPage: {page.title}\nWhen: {time_line}\n"
        f"Booker: {booking.booker_name} ({booking.booker_email})\n"
        + (f"View: {review_url}\n" if review_url else "")
    )
    _send_mail(
        f"Booking assigned to you: {page.title}",
        plain_body,
        html_body,
        [member.email],
        booking.company,
        f"Assignment email for booking pk={booking.pk}",
        page=page,
    )


def send_assigned_meeting_email(booking):
    """Send the confirmed meeting, with its link, to the person it is assigned to."""
    member = booking.assigned_to
    if member is None or not member.email:
        return
    page = booking.booking_page
    time_line = _format_for_host(booking)
    where = ""
    if booking.meeting_url:
        link = escape(booking.meeting_url)
        where = (
            '<p style="margin:6px 0;font-size:14px;color:#333"><strong>Join Link:</strong> '
            f'<a href="{link}" style="color:#e54f38;">{link}</a></p>'
        )
    elif page.location:
        where = (
            '<p style="margin:6px 0;font-size:14px;color:#333">'
            f"<strong>Location:</strong> {escape(page.location)}</p>"
        )
    html_body = f"""
<div style="max-width:650px;margin:auto;background:white;border-radius:12px;padding:35px;box-shadow:0 4px 12px rgba(0,0,0,0.08)">
  <h2 style="color:#000000;text-align:center;font-size:24px;margin-bottom:25px">
    Your Meeting Is Confirmed
  </h2>
  <div style="margin:20px 0;padding:15px;background:#fdf2f1;border-left:4px solid #e54f38;border-radius:6px">
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>Page:</strong> {escape(page.title)}</p>
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>When:</strong> {escape(time_line)}</p>
    <p style="margin:6px 0;font-size:14px;color:#333"><strong>Booker:</strong> {escape(booking.booker_name)} ({escape(booking.booker_email)})</p>
    {where}
  </div>
</div>"""
    plain_body = (
        f"Your meeting is confirmed.\n\nPage: {page.title}\nWhen: {time_line}\n"
        f"Booker: {booking.booker_name} ({booking.booker_email})\n"
        + (f"Join: {booking.meeting_url}\n" if booking.meeting_url else "")
    )
    _send_mail(
        f"Meeting confirmed: {page.title}",
        plain_body,
        html_body,
        [member.email],
        booking.company,
        f"Assigned meeting email for booking pk={booking.pk}",
        page=page,
    )


def send_booking_confirmed_emails(
    booking, cancel_url="", reschedule_url="", confirmed_by_id=None
):
    """
    Mail sent when a pending booking is confirmed.

    The booker gets the full confirmation with the meeting link. The assigned
    person gets the meeting too, unless they confirmed it themselves.
    """
    send_booking_confirmation_email(
        booking, cancel_url=cancel_url, reschedule_url=reschedule_url
    )
    if booking.assigned_to_id and booking.assigned_to_id != confirmed_by_id:
        send_assigned_meeting_email(booking)


def send_booking_submitted_emails(
    booking, cancel_url="", reschedule_url="", review_url=""
):
    """
    Mail sent right after a public booking is made.

    A pending booking gets the "request received" email (no meeting link) and
    its approver is asked to confirm. A confirmed booking gets the full
    confirmation with the meeting link.
    """
    if booking.status == "pending":
        send_booking_pending_email(booking, cancel_url=cancel_url)
        send_approval_request_email(booking, review_url=review_url)
    else:
        send_booking_confirmation_email(
            booking, cancel_url=cancel_url, reschedule_url=reschedule_url
        )


def send_booking_confirmation_email(booking, cancel_url="", reschedule_url=""):
    """Send a meeting-invitation-style confirmation email to the booker."""
    page = booking.booking_page
    company = booking.company
    mail_config = _get_mail_config(company, page)

    time_line = _format_for_booker(booking)

    host_name = _user_label(_booking_member(booking))
    meeting_url = booking.meeting_url or ""
    company_name = str(company) if company else str(load_branding()["TITLE"])

    template_context = {
        "booking": booking,
        "page": page,
        "host_name": host_name,
        "time_line": time_line,
        "meeting_url": meeting_url,
        "company_name": company_name,
        "cancel_url": cancel_url,
        "reschedule_url": reschedule_url,
    }

    subject_line = f"Booking Confirmed: {page.title}"
    mail_template = getattr(page, "confirmation_mail_template", None)
    if mail_template:
        try:
            rendered = mail_template.render_subject(context=template_context)
            if rendered:
                subject_line = rendered
        except Exception:
            pass

    if meeting_url:
        join_link_row = (
            f'<p style="margin:6px 0;font-size:14px;color:#333">'
            f"&#128279; <strong>Join Link:</strong> "
            f'<a href="{meeting_url}" style="color:#e54f38;">{meeting_url}</a></p>'
        )
        join_button = (
            f'<div style="text-align:center;margin-top:25px">'
            f'<a href="{meeting_url}" style="display:inline-block;padding:10px 20px;'
            f"background-color:#e54f38;color:white;text-decoration:none;border-radius:6px;"
            f'font-weight:500;margin:5px">Join Meeting</a></div>'
        )
    elif page.location:
        join_link_row = (
            f'<p style="margin:6px 0;font-size:14px;color:#333">'
            f"&#128205; <strong>Location:</strong> {page.location}</p>"
        )
        join_button = ""
    else:
        join_link_row = ""
        join_button = ""

    reschedule_cancel_row = ""
    if reschedule_url or cancel_url:
        links = []
        if reschedule_url:
            links.append(
                f'<a href="{reschedule_url}" '
                f'style="color:#e54f38;text-decoration:none;">Reschedule</a>'
            )
        if cancel_url:
            links.append(
                f'<a href="{cancel_url}" style="color:#888;text-decoration:none;">Cancel</a>'
            )
        reschedule_cancel_row = (
            '<p style="text-align:center;font-size:12px;color:#888;margin-top:16px">'
            + " &nbsp;|&nbsp; ".join(links)
            + "</p>"
        )

    html_body = f"""
<div style="max-width:650px;margin:auto;background:white;border-radius:12px;padding:35px;box-shadow:0 4px 12px rgba(0,0,0,0.08)">
  <h2 style="color:#000000;text-align:center;font-size:24px;margin-bottom:25px">
    Meeting Invitation
  </h2>
  <p style="font-size:14px;color:#333;line-height:1.6">
    Your booking with <strong>{host_name}</strong> has been confirmed.
  </p>
  <div style="margin:20px 0;padding:15px;background:#fdf2f1;border-left:4px solid #e54f38;border-radius:6px">
    <p style="margin:6px 0;font-size:14px;color:#333">
      &#128197; <strong>Title:</strong> {page.title}
    </p>
    <p style="margin:6px 0;font-size:14px;color:#333">
      &#128336; <strong>When:</strong> {time_line}
    </p>
    <p style="margin:6px 0;font-size:14px;color:#333">
      &#128100; <strong>Host:</strong> {host_name}
    </p>
    {join_link_row}
  </div>
  {join_button}
  {reschedule_cancel_row}
  <hr style="margin:30px 0;border:none;border-top:1px solid #eee">
  <p style="font-size:12px;color:#888;text-align:center;line-height:1.5">
    This confirmation was sent via <strong>{company_name}</strong>.<br>
    If you were not expecting this, please ignore this email.
  </p>
</div>"""

    plain_body = (
        f"Your booking with {host_name} has been confirmed.\n\n"
        f"Title: {page.title}\nWhen: {time_line}\nHost: {host_name}\n"
        + (f"Join: {meeting_url}\n" if meeting_url else "")
        + (f"Reschedule: {reschedule_url}\n" if reschedule_url else "")
        + (f"Cancel: {cancel_url}\n" if cancel_url else "")
    )

    from_email = getattr(mail_config, "from_email", None) or getattr(
        settings, "DEFAULT_FROM_EMAIL", "noreply@example.com"
    )

    try:
        msg = EmailMultiAlternatives(
            subject=subject_line,
            body=plain_body,
            from_email=from_email,
            to=[booking.booker_email],
            connection=_get_connection(mail_config),
        )
        msg.attach_alternative(html_body, "text/html")
        msg.send()
        logger.info(
            "Sent confirmation to %s for booking pk=%s",
            booking.booker_email,
            booking.pk,
        )
    except Exception:
        logger.exception("Confirmation email failed for booking pk=%s", booking.pk)


def send_status_change_email(
    booking, new_status, cancel_url="", reschedule_url="", include_reason=True
):
    """
    Send email to booker when host changes booking status.

    A cancellation says why when a reason was given. Pass `include_reason=False`
    when the customer cancelled themselves, so their own words are not repeated.
    """
    if new_status == "confirmed":
        # A confirmed booking gets the full invitation with the meeting link
        send_booking_confirmation_email(
            booking, cancel_url=cancel_url, reschedule_url=reschedule_url
        )
        return

    page = booking.booking_page
    company = booking.company
    mail_config = _get_mail_config(company, page)

    status_labels = {
        "confirmed": "Confirmed ✓",
        "cancelled": "Cancelled",
        "completed": "Completed",
        "no_show": "Marked as No-Show",
        "pending": "Rescheduled",
    }
    label = status_labels.get(new_status, new_status.title())
    start_str = _format_for_booker(booking)
    company_name = str(company) if company else str(load_branding()["TITLE"])

    # Pick the right template based on status
    if new_status == "cancelled":
        mail_template = getattr(page, "cancellation_mail_template", None)
    elif new_status == "pending":
        mail_template = getattr(page, "reschedule_mail_template", None)
    else:
        mail_template = None

    template_context = {
        "booking": booking,
        "page": page,
        "label": label,
        "start_str": start_str,
        "company_name": company_name,
        "new_status": new_status,
    }

    subject_line = f"Your booking has been {label.lower()} — {page.title}"
    if mail_template:
        try:
            rendered = mail_template.render_subject(context=template_context)
            if rendered:
                subject_line = rendered
        except Exception:
            pass

    # A cancelled booking tells the customer why, when a reason was given
    reason = (
        (booking.cancellation_reason or "").strip()
        if new_status == "cancelled" and include_reason
        else ""
    )
    reason_html = (
        f'<p style="color:#555"><strong>Reason:</strong> {escape(reason)}</p>'
        if reason
        else ""
    )

    html_body = f"""
<div style="max-width:600px;margin:auto;background:white;border-radius:12px;padding:32px;font-family:sans-serif">
  <h2 style="color:#111">Booking {label}</h2>
  <p style="color:#555">
    Your booking for <strong>{page.title}</strong> on {start_str} has been
    <strong>{label.lower()}</strong>.
  </p>
  {reason_html}
</div>"""
    plain_body = (
        f"Your booking for {page.title} on {start_str} has been {label.lower()}."
        + (f"\n\nReason: {reason}" if reason else "")
    )

    from_email = getattr(mail_config, "from_email", None) or getattr(
        settings, "DEFAULT_FROM_EMAIL", "noreply@example.com"
    )

    try:
        msg = EmailMultiAlternatives(
            subject=subject_line,
            body=plain_body,
            from_email=from_email,
            to=[booking.booker_email],
            connection=_get_connection(mail_config),
        )
        msg.attach_alternative(html_body, "text/html")
        msg.send()
    except Exception:
        logger.exception("Status change email failed for booking pk=%s", booking.pk)
