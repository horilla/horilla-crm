"""
Forms module for Activity-related operations including Meetings,
Calls, Events, and general Activity creation.
"""

# Standard library imports
from collections import OrderedDict

# Third-party imports (Django)
from django import forms
from django.utils.dateparse import parse_datetime

# First party imports (Horilla)
from horilla.auth.models import User
from horilla.contrib.core.mixins import OwnerQuerysetMixin
from horilla.contrib.core.models import HorillaContentType
from horilla.contrib.generics.forms import HorillaModelForm, HorillaSelect
from horilla.core.exceptions import ValidationError
from horilla.db.models import Q
from horilla.urls import reverse_lazy
from horilla.utils import timezone
from horilla.utils.translation import gettext_lazy as _

# Local imports
from .models import Activity

_ALL_DAY_FIELDS = ("start_datetime", "end_datetime")


def _show_all_day_dates(form):
    """
    Turn the start/end inputs of an all-day activity into date-only inputs.

    The dates stay visible (a day, or a run of days); only the time is
    dropped. The times are filled in on save by `_apply_all_day_times`.
    """
    for name in _ALL_DAY_FIELDS:
        field = form.fields.get(name)
        if field is None:
            continue
        attrs = dict(field.widget.attrs)
        attrs["type"] = "date"
        for key in ("min", "max"):
            if attrs.get(key):
                attrs[key] = str(attrs[key])[:10]
        field.widget = forms.DateInput(attrs=attrs, format="%Y-%m-%d")
        field.input_formats = ["%Y-%m-%d", *field.input_formats]
        value = form.initial.get(name)
        if isinstance(value, str):
            value = parse_datetime(value.strip().replace(" ", "T"))
        if value is not None and timezone.is_aware(value):
            value = timezone.localtime(value)
        form.initial[name] = value.strftime("%Y-%m-%d") if value else None
    start_field = form.fields.get("start_datetime")
    if start_field is not None:
        start_field.help_text = _(
            "All day: select the date(s) this covers. Time is not needed."
        )


def _restore_datetime_values(form):
    """Back from All Day: date-only values need a time to fill a date-time input."""
    data = None
    for name, time in (("start_datetime", "09:00"), ("end_datetime", "09:30")):
        value = form.initial.get(name)
        if isinstance(value, str) and len(value.strip()) == 10:
            form.initial[name] = f"{value.strip()}T{time}"
        # A bound form (e.g. re-rendered by the Online toggle) shows the posted
        # value, so a date-only value from All Day would otherwise show blank.
        if form.is_bound:
            posted = form.data.get(name)
            if isinstance(posted, str) and len(posted.strip()) == 10:
                if data is None:
                    data = form.data.copy()
                data[name] = f"{posted.strip()}T{time}"
    if data is not None:
        form.data = data


def _apply_all_day_times(form, cleaned_data):
    """
    Fix the times of an all-day activity: it starts at 00:00 of the start date
    and ends at 23:59 of the end date (the start date when no end is given).
    """
    start = cleaned_data.get("start_datetime")
    if start is None:
        return
    start = timezone.localtime(start).replace(hour=0, minute=0, second=0, microsecond=0)
    end = timezone.localtime(cleaned_data.get("end_datetime") or start)
    end = end.replace(hour=23, minute=59, second=0, microsecond=0)
    cleaned_data["start_datetime"] = start
    cleaned_data["end_datetime"] = end


class MeetingsForm(OwnerQuerysetMixin, HorillaModelForm):
    """Form for filtering meetings"""

    meeting_provider = forms.ChoiceField(
        choices=[],
        required=False,
        label=_("Meeting Provider"),
        widget=HorillaSelect(
            attrs={
                "class": "w-full border border-gray-300 rounded-md px-3 py-1.5 text-sm focus:outline-none focus:border-primary-500",
                "data-online-field": "true",
                "id": "id_meeting_provider",
            }
        ),
    )

    field_order = [
        "object_id",
        "content_type",
        "title",
        "subject",
        "status",
        "owner",
        "participants",
        "meeting_host",
        "start_datetime",
        "end_datetime",
        "is_all_day",
        "is_online",
        "location",
        "meeting_provider",
        "reminder",
        "mail_template",
        "activity_type",
    ]

    class Meta:
        """
        Meta class for MeetingsForm
        """

        model = Activity
        fields = "__all__"
        exclude = [
            "description",
            "assigned_to",
            "task_priority",
            "due_datetime",
            "recipient_email",
            "call_duration_display",
            "call_duration_seconds",
            "call_type",
            "call_purpose",
            "notes",
            "google_event_id",
            "meeting_url",
            "external_participants",
        ]

        widgets = {
            "is_all_day": forms.CheckboxInput(
                attrs={
                    "class": "form-check-input",
                    "hx-trigger": "click",
                    "hx-swap": "outerHTML",
                    "hx-select": "#activity-form-view",
                    "hx-include": "#activity-form-view",
                    "hx-target": "#activity-form-view",
                }
            ),
            "is_online": forms.CheckboxInput(
                attrs={
                    "onchange": "toggleMeetingUrlField(this)",
                    "hx-trigger": "change",
                    "hx-swap": "outerHTML",
                    "hx-select": "#activity-form-view",
                    "hx-include": "#activity-form-view",
                    "hx-target": "#activity-form-view",
                    "hx-vals": '{"_toggle_field": "is_online"}',
                }
            ),
            "reminder": HorillaSelect(
                attrs={
                    "class": "w-full border border-gray-300 rounded-md px-3 py-1.5 text-sm focus:outline-none focus:border-primary-500",
                }
            ),
            "object_id": forms.HiddenInput(),
            "content_type": forms.HiddenInput(),
            "activity_type": forms.HiddenInput(),
        }

    def __init__(self, *args, **kwargs):
        self._request = kwargs.pop("request", None)
        super().__init__(*args, **kwargs)

        # Determine is_online before all-day handling (online meetings need start/end times)
        is_online = self.data.get("is_online") if self.data else None
        if is_online is None:
            if self.instance.pk:
                is_online = self.instance.is_online
            else:
                is_online = self.initial.get("is_online", False)
        is_online = is_online in ("on", True, "true", "True")

        if self.instance.pk:
            online_hx = f"/activity/meeting-update-form/{self.instance.pk}/"
            self.fields["is_all_day"].widget.attrs.update(
                {
                    "hx-get": (
                        f"/activity/meeting-update-form/{self.instance.pk}/"
                        "?toggle_is_all_day=true"
                    )
                }
            )
        else:
            online_hx = "/activity/meeting-create-form/"
            self.fields["is_all_day"].widget.attrs.update(
                {"hx-get": "/activity/meeting-create-form/"}
            )
        self.fields["is_online"].widget.attrs.update({"hx-post": online_hx})

        if is_online:
            self.fields["is_all_day"].widget = forms.HiddenInput()
            self.fields["is_all_day"].required = False
            self.initial["is_all_day"] = False
            self.fields["location"].widget = forms.HiddenInput()
            self.fields["location"].required = False
            _restore_datetime_values(self)
        else:
            self.fields["location"].required = False
            is_all_day = (
                self.data.get("is_all_day", False)
                if self.data
                else self.initial.get("is_all_day")
            )
            if is_all_day == "on":
                is_all_day = True
            elif is_all_day in ("off", False):
                is_all_day = False

            if is_all_day:
                _show_all_day_dates(self)
            else:
                _restore_datetime_values(self)

        # Build provider choices from connected accounts
        user = getattr(self._request, "user", None) if self._request else None
        provider_choices = self._get_provider_choices(user)
        self.fields["meeting_provider"].choices = provider_choices
        self.fields["meeting_provider"].required = False

        # Show/hide provider dropdown with is_online toggle
        self.fields["meeting_provider"].widget.attrs.update(
            {"data-online-field": "true"}
        )
        if not is_online:
            self.fields.pop("meeting_provider", None)

        # Limit mail_template choices to templates linked to Activity or with no content type
        try:
            from horilla.contrib.mail.models import HorillaMailTemplate

            activity_ct = HorillaContentType.objects.filter(
                app_label="activity", model="activity"
            ).first()
            if activity_ct:
                self.fields["mail_template"].queryset = (
                    HorillaMailTemplate.objects.filter(
                        Q(content_type=activity_ct) | Q(content_type__isnull=True)
                    )
                )
            else:
                self.fields["mail_template"].queryset = (
                    HorillaMailTemplate.objects.filter(content_type__isnull=True)
                )
        except Exception:
            pass
        self.fields["mail_template"].help_text = (
            "Optional. Select a template to override the default invitation email design."
        )

    def _get_provider_choices(self, user):
        choices = [("", "— Select Provider —")]
        if not user:
            return choices
        try:
            from horilla.contrib.calendar.models import GoogleCalendarConfig
            from horilla.contrib.meeting.models import (
                MeetingIntegrationSetting,
                MicrosoftTeamsOAuthConfig,
                ZoomOAuthConfig,
            )

            company = getattr(user, "company", None)
            if not company or not MeetingIntegrationSetting.user_can_access(
                user, company
            ):
                return choices
            if ZoomOAuthConfig.objects.filter(
                user=user, token__has_key="access_token"
            ).exists():
                choices.append(("zoom", "Zoom"))
            gcal = GoogleCalendarConfig.objects.filter(user=user).first()
            from horilla.contrib.meeting.models import UserMeetingConfig

            meet_enabled = UserMeetingConfig.objects.filter(
                user=user, provider="google_meet"
            ).exists()
            if gcal and gcal.is_connected() and meet_enabled:
                choices.append(("google_meet", "Google Meet"))
            if MicrosoftTeamsOAuthConfig.objects.filter(
                user=user, token__has_key="access_token"
            ).exists():
                choices.append(("ms_teams", "Microsoft Teams"))
        except Exception:
            pass
        return choices

    def clean(self):
        cleaned_data = super().clean()
        is_all_day = cleaned_data.get("is_all_day")
        if cleaned_data.get("is_online"):
            cleaned_data["is_all_day"] = False
            is_all_day = False
            cleaned_data["location"] = ""
        else:
            cleaned_data["location"] = (cleaned_data.get("location") or "").strip()

        # Read the hidden email list posted by the pills widget
        raw = ""
        if self.data:
            raw = self.data.get("external_participants_email", "") or ""
        emails = [e.strip().lower() for e in raw.split(",") if e.strip()]
        cleaned_data["external_participants"] = emails

        # The dates are checked by Activity.clean().
        if is_all_day:
            _apply_all_day_times(self, cleaned_data)
        return cleaned_data


class LogCallForm(OwnerQuerysetMixin, HorillaModelForm):
    """Form for filtering log calls"""

    field_order = [
        "object_id",
        "content_type",
        "subject",
        "owner",
        "call_purpose",
        "call_type",
        "status",
        "notes",
        "activity_type",
    ]

    class Meta:
        """
        Meta class for LogCallForm
        """

        model = Activity
        fields = "__all__"
        exclude = [
            "description",
            "title",
            "start_datetime",
            "end_datetime",
            "location",
            "is_online",
            "meeting_provider",
            "meeting_url",
            "is_all_day",
            "assigned_to",
            "participants",
            "meeting_host",
            "task_priority",
            "due_datetime",
            "recipient_email",
            "call_duration_display",
            "call_duration_seconds",
            "google_event_id",
            "external_participants",
            "reminder",
            "mail_template",
        ]
        widgets = {
            "object_id": forms.HiddenInput(),
            "content_type": forms.HiddenInput(),
            "activity_type": forms.HiddenInput(),
        }


class TaskForm(OwnerQuerysetMixin, HorillaModelForm):
    """Form for creating and updating task activities"""

    field_order = [
        "object_id",
        "content_type",
        "title",
        "subject",
        "owner",
        "task_priority",
        "assigned_to",
        "due_datetime",
        "status",
        "description",
        "activity_type",
    ]

    class Meta:
        """
        Meta class for TaskForm
        """

        model = Activity
        fields = "__all__"
        exclude = [
            "start_datetime",
            "end_datetime",
            "location",
            "is_online",
            "is_all_day",
            "meeting_provider",
            "meeting_url",
            "meeting_host",
            "participants",
            "call_type",
            "call_purpose",
            "recipient_email",
            "call_duration_display",
            "call_duration_seconds",
            "google_event_id",
            "external_participants",
            "reminder",
            "mail_template",
            "notes",
        ]
        widgets = {
            "object_id": forms.HiddenInput(),
            "content_type": forms.HiddenInput(),
            "activity_type": forms.HiddenInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The model leaves the title blank for other activity types; a task needs one.
        self.fields["title"].required = True


class EventForm(OwnerQuerysetMixin, HorillaModelForm):
    """Form for filtering meetings"""

    field_order = [
        "object_id",
        "content_type",
        "title",
        "subject",
        "owner",
        "start_datetime",
        "end_datetime",
        "location",
        "assigned_to",
        "status",
        "is_all_day",
        "activity_type",
    ]

    class Meta:
        """
        Meta class for EventForm
        """

        model = Activity
        fields = "__all__"
        exclude = [
            "description",
            "call_purpose",
            "call_type",
            "call_duration_display",
            "call_duration_seconds",
            "notes",
            "task_priority",
            "due_datetime",
            "recipient_email",
            "is_online",
            "meeting_provider",
            "meeting_url",
            "participants",
            "meeting_host",
            "google_event_id",
            "external_participants",
            "reminder",
            "mail_template",
        ]

        widgets = {
            "is_all_day": forms.CheckboxInput(
                attrs={
                    "class": "form-check-input",
                    "hx-trigger": "click",
                    "hx-swap": "outerHTML",
                    "hx-select": "#activity-form-view",
                    "hx-include": "#activity-form-view",
                    "hx-target": "#activity-form-view",
                }
            ),
            "object_id": forms.HiddenInput(),
            "content_type": forms.HiddenInput(),
            "activity_type": forms.HiddenInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["is_all_day"].widget.attrs.update(
                {
                    "hx-get": (
                        f"/activity/event-update-form/{self.instance.pk}/"
                        "?toggle_is_all_day=true"
                    )
                }
            )
        else:
            self.fields["is_all_day"].widget.attrs.update(
                {"hx-get": "/activity/event-create-form/"}
            )

        is_all_day = (
            self.data.get("is_all_day", False)
            if self.data
            else self.initial.get("is_all_day")
        )
        if is_all_day == "on":  # Checkbox returns 'on' when checked
            is_all_day = True
        elif is_all_day in ("off", False):
            is_all_day = False

        # Update widget visibility based on current is_all_day value
        if is_all_day:
            _show_all_day_dates(self)
        else:
            _restore_datetime_values(self)

    def clean(self):
        cleaned_data = super().clean()
        is_all_day = cleaned_data.get("is_all_day")

        # The dates are checked by Activity.clean().
        if is_all_day:
            _apply_all_day_times(self, cleaned_data)
        return cleaned_data


class ActivityCreateForm(OwnerQuerysetMixin, HorillaModelForm):
    """
    Activity creation and update form
    """

    field_order = [
        "activity_type",
        "subject",
        "title",
        "content_type",
        "object_id",
        "owner",
        "status",
        "start_datetime",
        "end_datetime",
        "is_all_day",
        "is_online",
        "location",
        "meeting_provider",
        "meeting_host",
        "assigned_to",
        "participants",
        "task_priority",
        "due_datetime",
        "call_type",
        "call_purpose",
        "reminder",
        "mail_template",
        "description",
        "notes",
    ]

    class Meta:
        """
        meta class for ActivityCreateForm
        """

        model = Activity
        fields = "__all__"
        exclude = [
            "meeting_url",
            "external_participants",
            "call_duration_display",
            "call_duration_seconds",
            "google_event_id",
        ]
        widgets = {
            "activity_type": HorillaSelect(
                attrs={
                    "hx-target": "#activity-form-view-container",
                    "hx-swap": "outerHTML",
                    "data-placeholder": _("Select Activity Type"),
                    # Preserve already-entered values (e.g. start/end datetime from calendar click)
                    # when re-rendering fields after activity type changes.
                    "hx-include": "#activity-form-view",
                    "id": "id_activity_type",
                }
            ),
            "is_all_day": forms.CheckboxInput(
                attrs={
                    "hx-target": "#activity-form-view-container",
                    "hx-swap": "outerHTML",
                    "hx-include": "#activity-form-view",
                    "id": "id_is_all_day",
                }
            ),
            "content_type": HorillaSelect(
                attrs={
                    "hx-target": "#activity-form-view-container",
                    "hx-swap": "outerHTML",
                    "hx-include": "#activity-form-view",
                    "id": "id_content_type",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        # Optional list of fields that should remain visible;
        # other fields will be hidden by this form.
        visible_fields = kwargs.pop("visible_fields", None)
        self._visible_fields = visible_fields
        super().__init__(*args, **kwargs)

        self._restrict_content_types()

        excluded_activity_types = []
        if self.request and self.request.GET.get("view") == "calendar":
            excluded_activity_types.extend(["log_call", "email"])
        if excluded_activity_types:
            self.fields["activity_type"].choices = [
                (value, label)
                for value, label in self.fields["activity_type"].choices
                if value not in excluded_activity_types
            ]

        # Get activity_type from initial, submitted data, or instance
        activity_type = (
            self.data.get("activity_type")
            if self.data
            else self.initial.get("activity_type")
            or (self.instance.activity_type if self.instance.pk else None)
        )

        # Base URL for hx-get
        base_url = (
            f"/activity/activity-edit-form/{self.instance.pk}/?toggle_is_all_day=true"
            if self.instance.pk
            else "/activity/activity-create-form/"
        )
        if self.request and self.request.GET.get("view") == "calendar":
            separator = "&" if "?" in base_url else "?"
            base_url = f"{base_url}{separator}view=calendar"

        current_content_type_id = (
            self.data.get("content_type")
            if self.data
            else self.initial.get("content_type")
        )
        if not current_content_type_id and self.instance.pk:
            current_content_type_id = self.instance.content_type_id

        if current_content_type_id and "content_type" in self.fields:
            resolved_content_type_id = (
                current_content_type_id.id
                if hasattr(current_content_type_id, "id")
                else current_content_type_id
            )
            self.initial["content_type"] = resolved_content_type_id
            self.fields["content_type"].initial = resolved_content_type_id
            self.fields["content_type"].widget.attrs["data-initial"] = str(
                resolved_content_type_id
            )

        # Update widget attributes for fields that are always present
        self.fields["activity_type"].widget.attrs.update({"hx-get": base_url})
        self.fields["content_type"].widget.attrs.update({"hx-get": base_url})

        # Handle is_all_day for event and meeting only
        if activity_type in ["event", "meeting"]:
            if "is_all_day" in self.fields:
                self.fields["is_all_day"].widget.attrs.update({"hx-get": base_url})

                is_all_day = (
                    self.data.get("is_all_day", False)
                    if self.data
                    else self.initial.get("is_all_day", False)
                )
                if isinstance(is_all_day, str):
                    is_all_day = is_all_day.strip().lower() in {
                        "on",
                        "true",
                        "1",
                        "yes",
                    }
                else:
                    is_all_day = bool(is_all_day)

                if activity_type == "meeting":
                    ion = self.data.get("is_online") if self.data else None
                    if ion is None:
                        if self.instance.pk:
                            ion = self.instance.is_online
                        else:
                            ion = self.initial.get("is_online", False)
                    if ion in ("on", True, "true", "True"):
                        is_all_day = False

                if is_all_day:
                    _show_all_day_dates(self)
                else:
                    _restore_datetime_values(self)
        else:
            # Explicitly hide start_datetime and end_datetime for other activity types
            for field_name in ["start_datetime", "end_datetime", "is_all_day"]:
                if field_name in self.fields:
                    self.fields[field_name].widget = forms.HiddenInput()
                    self.fields[field_name].required = False

        if hasattr(self, "initial") and "activity_type" in self.initial:
            self.fields["activity_type"].initial = self.initial["activity_type"]

        content_type_id = current_content_type_id
        rendered_choices = []
        field_name = "object_id"
        submitted_values = self.data.getlist(field_name) if self.data else None
        initial_value = self.initial.get(field_name, None)

        object_id_attrs = {
            "id": f"id_{field_name}",
            "data-placeholder": _("Select Related Object"),
            "class": "select2-pagination w-full text-sm",
            "data-field-name": field_name,
            "data-form-class": f"{__name__}.ActivityCreateForm",
        }

        if content_type_id:
            try:
                content_type = HorillaContentType.objects.get(id=content_type_id)
                app_label = content_type.app_label
                model_name = content_type.model
                object_id_attrs["data-url"] = reverse_lazy(
                    "generics:model_select2",
                    kwargs={"app_label": app_label, "model_name": model_name},
                )
                if submitted_values or initial_value:
                    object_id_attrs["data-initial"] = ",".join(
                        map(str, submitted_values or [initial_value])
                    )
                model_class = content_type.model_class()
                if model_class:
                    objects = self.get_related_objects_queryset(
                        self.request.user if self.request else None, model_class
                    )[:100]
                    choices = [(obj.id, str(obj)) for obj in objects]
                    # The record this activity is already saved against stays
                    # selectable, even without view access to its type, so editing
                    # never blanks it (and a save never drops the link).
                    saved_pk = self._saved_related_pk(self.instance, content_type)
                    if saved_pk and saved_pk not in {pk for pk, _label in choices}:
                        saved_obj = model_class.objects.filter(pk=saved_pk).first()
                        if saved_obj is not None:
                            choices.insert(0, (saved_obj.pk, str(saved_obj)))
                    if saved_pk:
                        # Rendered into the field itself, so the saved record shows
                        # at once instead of waiting for a lookup request, which
                        # a user without access to the record's type cannot make.
                        saved_choice = next(
                            ((pk, label) for pk, label in choices if pk == saved_pk),
                            None,
                        )
                        if saved_choice is not None:
                            rendered_choices = [saved_choice]
                    self.fields["object_id"].choices = choices
            except (HorillaContentType.DoesNotExist, ValueError, TypeError):
                # Missing or non-numeric content type: the form's own validation
                # reports it, so just leave the related object choices empty.
                object_id_attrs["data-url"] = ""
                self.fields["object_id"].choices = []
        else:
            object_id_attrs["data-url"] = ""
            self.fields["object_id"].choices = []

        object_id_attrs["data-placeholder"] = _("Select Related Object")
        self.fields["object_id"].widget = HorillaSelect(
            attrs=object_id_attrs, choices=rendered_choices
        )

        if activity_type == "meeting":
            self._configure_activity_meeting_fields(base_url)

        if visible_fields is not None:
            ordered_fields = OrderedDict()
            # Add visible fields in requested order
            for name in visible_fields:
                if name in self.fields:
                    ordered_fields[name] = self.fields[name]
            # Append any remaining fields (typically hidden/meta fields)
            for name, field in self.fields.items():
                if name not in ordered_fields:
                    ordered_fields[name] = field
            self.fields = ordered_fields

            # Hide non-visible fields
            for name, field in self.fields.items():
                if name not in visible_fields:
                    field.required = False
                    if isinstance(field, forms.ModelMultipleChoiceField):
                        # A single HiddenInput is invalid for M2M (POST is not a list of PKs),
                        # which surfaces as "Enter a list of values" on save.
                        field.widget = forms.MultipleHiddenInput()
                        if self.instance.pk:
                            related = getattr(self.instance, name)
                            field.initial = list(related.values_list("pk", flat=True))
                        else:
                            # A hidden multi-value field needs a list. New
                            # activities can carry a single pre-filled value here
                            # (the current user's id), which this widget cannot
                            # render, and the field is not shown for this type.
                            field.initial = []
                            self.initial[name] = []
                    else:
                        field.widget = forms.HiddenInput()
                        # Drop any stale initial value (e.g. a due_datetime computed
                        # from an earlier calendar click) so it can't be silently
                        # re-POSTed as a hidden input and fail validation for an
                        # activity type that never showed this field to the user.
                        if not self.instance.pk:
                            field.initial = None
                            self.initial[name] = None

    def clean(self):
        cleaned_data = super().clean()
        is_all_day = cleaned_data.get("is_all_day")
        content_type = cleaned_data.get("content_type")
        object_id = cleaned_data.get("object_id")

        # Validate object_id against content_type with owner filtration. The link
        # the activity is already saved with is kept as it is: it was valid when it
        # was made, and the user may not be able to see that record any more.
        unchanged_link = bool(
            content_type
            and object_id
            and self._saved_related_pk(self.instance, content_type) == int(object_id)
        )
        if content_type and object_id and not unchanged_link:
            try:
                model_class = content_type.model_class()

                # Apply owner filtration validation
                if self.request and self.request.user:
                    user = self.request.user

                    queryset = self.get_related_objects_queryset(user, model_class)

                    # Check if the selected object exists in the filtered queryset
                    if not queryset.filter(id=object_id).exists():
                        raise ValidationError(
                            {
                                "object_id": (
                                    "Select a valid choice. That choice is not "
                                    "one of the available choices."
                                )
                            }
                        )

            except ValidationError:
                raise
            except Exception as exc:
                raise ValidationError(
                    {"object_id": "Invalid object selection."}
                ) from exc

        # The dates are checked by Activity.clean().
        day_only = bool(is_all_day) and not cleaned_data.get("is_online")
        if day_only:
            _apply_all_day_times(self, cleaned_data)

        activity_type = cleaned_data.get("activity_type")
        if activity_type == "meeting":
            raw = self.data.get("external_participants_email", "") if self.data else ""
            emails = [e.strip().lower() for e in raw.split(",") if e.strip()]
            cleaned_data["external_participants"] = emails
            if cleaned_data.get("is_online"):
                cleaned_data["is_all_day"] = False
                is_all_day = False
                cleaned_data["location"] = ""
            else:
                cleaned_data["location"] = (cleaned_data.get("location") or "").strip()
            is_all_day = cleaned_data.get("is_all_day")

        return cleaned_data

    def _meeting_provider_choices(self, user):
        choices = [("", "— Select Provider —")]
        if not user:
            return choices
        try:
            from horilla.contrib.calendar.models import GoogleCalendarConfig
            from horilla.contrib.meeting.models import (
                MeetingIntegrationSetting,
                MicrosoftTeamsOAuthConfig,
                ZoomOAuthConfig,
            )

            company = getattr(user, "company", None)
            if not company or not MeetingIntegrationSetting.user_can_access(
                user, company
            ):
                return choices
            if ZoomOAuthConfig.objects.filter(
                user=user, token__has_key="access_token"
            ).exists():
                choices.append(("zoom", "Zoom"))
            gcal = GoogleCalendarConfig.objects.filter(user=user).first()
            from horilla.contrib.meeting.models import UserMeetingConfig

            meet_enabled = UserMeetingConfig.objects.filter(
                user=user, provider="google_meet"
            ).exists()
            if gcal and gcal.is_connected() and meet_enabled:
                choices.append(("google_meet", "Google Meet"))
            if MicrosoftTeamsOAuthConfig.objects.filter(
                user=user, token__has_key="access_token"
            ).exists():
                choices.append(("ms_teams", "Microsoft Teams"))
        except Exception:
            pass
        return choices

    def _configure_activity_meeting_fields(self, base_url):
        """Apply MeetingsForm-style widgets and rules while keeping HTMX on activity URLs."""
        if "is_online" in self.fields:
            self.fields["is_online"].widget.attrs.update(
                {
                    "hx-post": base_url,
                    "hx-trigger": "change",
                    "hx-swap": "outerHTML",
                    "hx-select": "#activity-form-view",
                    "hx-include": "#activity-form-view",
                    "hx-target": "#activity-form-view",
                    "hx-vals": '{"_toggle_field": "is_online"}',
                    "onchange": "toggleMeetingUrlField(this)",
                }
            )
            # HorillaModelForm sets sr-only peer so single_form_view shows one toggle, not a second checkbox.
            self.fields["is_online"].widget.attrs["class"] = "sr-only peer"
        user = self.request.user if self.request else None
        provider_choices = self._meeting_provider_choices(user)
        prev_label = (
            self.fields["meeting_provider"].label
            if "meeting_provider" in self.fields
            else "Meeting Provider"
        )
        self.fields["meeting_provider"] = forms.ChoiceField(
            choices=provider_choices,
            required=False,
            label=prev_label,
            widget=HorillaSelect(
                attrs={
                    "class": (
                        "js-example-basic-single headselect w-full border border-gray-300 "
                        "rounded-md px-3 py-1.5 text-sm focus:outline-none focus:border-primary-500"
                    ),
                    "data-online-field": "true",
                    "data-placeholder": _("Select Provider"),
                    "id": "id_meeting_provider",
                }
            ),
        )

        is_online = self.data.get("is_online") if self.data else None
        if is_online is None:
            if self.instance.pk:
                is_online = self.instance.is_online
            else:
                is_online = self.initial.get("is_online", False)
        is_online = is_online in ("on", True, "true", "True")

        if is_online:
            if "is_all_day" in self.fields:
                self.fields["is_all_day"].widget = forms.HiddenInput()
                self.fields["is_all_day"].required = False
                self.initial["is_all_day"] = False
            if "location" in self.fields:
                self.fields["location"].widget = forms.HiddenInput()
                self.fields["location"].required = False
        elif "location" in self.fields:
            self.fields["location"].required = False

        self.fields["meeting_provider"].widget.attrs.update(
            {"data-online-field": "true"}
        )
        if not is_online:
            self.fields.pop("meeting_provider", None)

    def _restrict_content_types(self):
        """
        Offer only the models whose records the user may change (``change`` or
        ``change_own``): an activity can be added only to a record they can change.
        """
        user = self.request.user if self.request else None
        field = self.fields.get("content_type")
        if field is None or not user or user.is_superuser:
            return
        allowed_ids = []
        for ct in field.queryset:
            model_class = ct.model_class()
            if model_class is None:
                continue
            meta = model_class._meta
            if user.has_perm(f"{meta.app_label}.change_{meta.model_name}") or (
                user.has_perm(f"{meta.app_label}.change_own_{meta.model_name}")
            ):
                allowed_ids.append(ct.pk)
        if self.instance.pk and self.instance.content_type_id:
            allowed_ids.append(self.instance.content_type_id)
        field.queryset = field.queryset.filter(pk__in=allowed_ids)

    @staticmethod
    def _saved_related_pk(activity, content_type):
        """
        The pk of the record ``activity`` is saved against, when that record is of
        ``content_type`` (the type being shown); otherwise None.
        """
        if (
            activity is None
            or not getattr(activity, "pk", None)
            or not activity.object_id
            or activity.content_type_id != getattr(content_type, "pk", None)
        ):
            return None
        return int(activity.object_id)

    @classmethod
    def get_select2_queryset(cls, request, model, field_name):
        """Queryset the select2 endpoint should use for the given field."""
        if field_name == "object_id":
            queryset = cls.get_related_objects_queryset(request.user, model)
            saved_pk = cls._saved_related_pk_for_request(request, model)
            if saved_pk:
                # Keep the record the activity being edited is saved against.
                queryset = model._default_manager.filter(
                    Q(pk__in=queryset.values("pk")) | Q(pk=saved_pk)
                )
            return queryset
        return None

    @classmethod
    def user_can_use(cls, user):
        """
        The record pickers also open for a user who may change the activity being
        edited only through the record it is listed on (no activity permission).
        The edited activity's id comes in the request as ``object_id``.
        """
        from horilla.contrib.utils.middlewares import _thread_local

        from .methods import can_change_activity

        request = getattr(_thread_local, "request", None)
        activity_id = request.GET.get("object_id") if request else None
        if not str(activity_id).isdigit():
            return False
        activity = Activity.objects.filter(pk=activity_id).first()
        return activity is not None and can_change_activity(user, activity)

    @classmethod
    def _saved_related_pk_for_request(cls, request, model):
        """
        The record the activity being edited is saved against, when ``model`` is its
        type and the user may edit that activity; the edited activity's id comes in
        the request as ``object_id``.
        """
        activity_id = request.GET.get("object_id")
        if not str(activity_id).isdigit():
            return None
        activity = Activity.objects.filter(pk=activity_id).first()
        if activity is None:
            return None
        from .methods import can_change_activity

        if not can_change_activity(request.user, activity):
            return None
        content_type = HorillaContentType.objects.get_for_model(model)
        return cls._saved_related_pk(activity, content_type)

    @staticmethod
    def get_related_objects_queryset(user, model_class):
        """
        Records of model_class the user may relate an activity to: the ones they
        may change. Adding an activity to a record needs the right to change it
        (the same rule as the Add buttons on the record's own tab), so that is
        everything with ``change_<model>``, or, with ``change_own_<model>``, the
        records owned by the user (or by the users below them), plus any record
        that grants them change access (such as a team role).
        """
        from horilla.contrib.core.utils import get_allowed_user_ids
        from horilla.contrib.generics.views.helpers.queryset_utils import (
            get_granted_access_filter,
        )

        queryset = model_class.objects.all()
        if not user or not user.is_authenticated:
            return queryset.none()
        if user.is_superuser:
            return queryset

        meta = model_class._meta
        if user.has_perm(f"{meta.app_label}.change_{meta.model_name}"):
            return queryset

        if model_class is User:
            owner_fields = ["id"]
        else:
            owner_fields = getattr(model_class, "OWNER_FIELDS", None)
        if not owner_fields:
            return queryset.none()

        query = Q(pk__in=[])
        if user.has_perm(f"{meta.app_label}.change_own_{meta.model_name}"):
            allowed_ids = list(get_allowed_user_ids(user))
            for owner_field in owner_fields:
                lookup = "id__in" if owner_field == "id" else f"{owner_field}__id__in"
                query |= Q(**{lookup: allowed_ids})
        granted = get_granted_access_filter(model_class, user, "change")
        if granted is not None:
            query |= granted
        return queryset.filter(query).distinct()

    def _get_allowed_user_ids(self, user):
        """Get list of allowed user IDs (self + subordinates)"""
        from horilla.contrib.core.utils import get_allowed_user_ids

        if not user or not user.is_authenticated:
            return []

        if user.is_superuser:
            return list(User.objects.values_list("id", flat=True))

        return list(get_allowed_user_ids(user))
