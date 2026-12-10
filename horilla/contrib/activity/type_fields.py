"""
Activity is one model shared by tasks, meetings, calls and events. Each type's
views (list columns and kanban cards) keep the other types' exclusive fields out
of their "Available Fields" pickers, using the lists below.
"""

# Every type's own views are tabs, so the type itself is never worth showing.
_ALWAYS_EXCLUDED = ["activity_type"]

_TYPE_EXCLUDED_FIELDS = {
    "task": [
        "participants",
        "start_datetime",
        "end_datetime",
        "location",
        "is_online",
        "meeting_provider",
        "meeting_url",
        "is_all_day",
        "meeting_host",
        "mail_template",
        "google_event_id",
        "call_duration_display",
        "call_duration_seconds",
        "call_type",
        "call_purpose",
        "recipient_email",
        "external_participants",
    ],
    "meeting": [
        "task_priority",
        "due_datetime",
        "call_duration_display",
        "call_duration_seconds",
        "call_type",
        "call_purpose",
        "recipient_email",
        "external_participants",
    ],
    "log_call": [
        "task_priority",
        "due_datetime",
        "start_datetime",
        "end_datetime",
        "location",
        "is_online",
        "meeting_provider",
        "meeting_url",
        "is_all_day",
        "meeting_host",
        "mail_template",
        "google_event_id",
    ],
    "event": [
        "task_priority",
        "due_datetime",
        "call_duration_display",
        "call_duration_seconds",
        "call_type",
        "call_purpose",
        "recipient_email",
        "external_participants",
        "is_online",
        "meeting_provider",
        "meeting_url",
        "meeting_host",
        "mail_template",
        "google_event_id",
    ],
}

ACTIVITY_TYPE_EXCLUDED_FIELDS = {
    activity_type: _ALWAYS_EXCLUDED + fields
    for activity_type, fields in _TYPE_EXCLUDED_FIELDS.items()
}
