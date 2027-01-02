"""
Signals for the booking app.

This app announces a new booking as the ``meeting.scheduled`` event (see
events.py) and never imports the modules that listen to it.
"""

from django.dispatch import receiver

from horilla.db.models.signals import post_save, pre_save


@receiver(pre_save, sender="booking.Booking")
def remember_previous_status(sender, instance, update_fields=None, **kwargs):
    """Note the status a booking had before this save, for the sync below."""
    instance._previous_status = None
    if not instance.pk:
        return
    if update_fields is not None and "status" not in update_fields:
        return
    instance._previous_status = (
        sender.all_objects.filter(pk=instance.pk)
        .values_list("status", flat=True)
        .first()
    )


@receiver(post_save, sender="booking.Booking")
def sync_meeting_status(sender, instance, update_fields=None, **kwargs):
    """
    Keep the booking's meeting record in step with the booking.

    - Cancelled booking: the meeting is cancelled. Bringing it back to Pending
      or Confirmed puts the meeting back to scheduled.
    - Completed booking: the meeting is completed. If the booking is corrected
      from Completed back to Pending or Confirmed, the meeting is scheduled
      again.
    - No Show has no matching meeting status, so the meeting is left alone.

    A meeting completed or changed by hand is never reopened, because only a
    change this sync made is undone.
    """
    if not instance.activity_id:
        return
    if update_fields is not None and "status" not in update_fields:
        return
    activity = instance.activity
    previous = getattr(instance, "_previous_status", None)
    status = instance.status

    if status == "cancelled" and activity.status != "cancelled":
        new = "cancelled"
    elif status == "completed" and activity.status != "completed":
        new = "completed"
    elif status in ("pending", "confirmed") and (
        activity.status == "cancelled"
        or (activity.status == "completed" and previous == "completed")
    ):
        new = "scheduled"
    else:
        return
    activity.status = new
    activity.save(update_fields=["status"])
