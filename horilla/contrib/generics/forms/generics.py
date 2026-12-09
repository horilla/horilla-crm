"""
Forms for horilla.contrib.generics.

Contains form classes and helpers used across the horilla.contrib.generics app.
"""

# Standard library imports
import logging
import os
import re
import zipfile
from html import unescape

# Django imports
# Third-party imports (Django)
from django import forms
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db.models.fields import Field
from django.utils.encoding import force_str
from django.utils.html import strip_tags

from horilla.contrib.core.models import (
    GroupByPreference,
    HorillaAttachment,
    KanbanPreference,
    ListColumnVisibility,
    TimelineSpanBy,
)
from horilla.contrib.generics.forms.rich_text import HorillaSummernoteWidget
from horilla.contrib.generics.forms.widgets import (
    PHONE_COUNTRY_CODES,
    CustomFileInput,
    HorillaSelect,
    PhoneWidget,
    RowFieldWidget,
)
from horilla.contrib.utils.middlewares import _thread_local

# Horilla application imports
# First party imports (Horilla)
from horilla.utils.date_ranges import get_date_range_choices, get_preset_date_bounds
from horilla.utils.text import enter_placeholder
from horilla.utils.translation import get_language_bidi
from horilla.utils.translation import gettext_lazy as _

# Third-party imports


logger = logging.getLogger(__name__)


class KanbanGroupByForm(forms.ModelForm):
    """Form for configuring group-by settings for Kanban or Group By view."""

    class Meta:
        """Meta options for KanbanGroupByForm."""

        model = KanbanPreference
        fields = ["model_name", "field_name", "app_label"]
        widgets = {
            "model_name": forms.HiddenInput(),
            "app_label": forms.HiddenInput(),
            "field_name": HorillaSelect(),
        }

    # Not stored on the model; the shared settings template posts it back so the
    # view knows which settings (kanban or group by) are being edited.
    view_type = forms.CharField(required=False, widget=forms.HiddenInput())

    def __init__(self, *args, **kwargs):
        self.request = getattr(_thread_local, "request")
        exclude_fields = kwargs.pop("exclude_fields", [])
        include_fields = kwargs.pop("include_fields", [])
        super().__init__(*args, **kwargs)
        self.fields["field_name"].label = _("Field Name")
        self.fields["field_name"].required = True

        # Try to resolve model/app from data, then initial, then instance
        model_name = (
            self.data.get("model_name")
            or self.initial.get("model_name")
            or getattr(self.instance, "model_name", None)
        )
        app_label = (
            self.data.get("app_label")
            or self.initial.get("app_label")
            or getattr(self.instance, "app_label", None)
        )

        if model_name and app_label:
            temp_instance = self._meta.model(model_name=model_name, app_label=app_label)
            user = getattr(self.request, "user", None) if self.request else None
            self.fields["field_name"].choices = temp_instance.get_model_groupby_fields(
                exclude_fields=exclude_fields,
                include_fields=include_fields,
                user=user,
            )
        else:
            self.fields["field_name"].choices = []

        self.fields["view_type"].initial = (
            self.data.get("view_type") or self.initial.get("view_type") or "kanban"
        )

    def clean(self):
        """Validate group-by field and add field_name errors if invalid."""
        cleaned_data = super().clean()
        model_name = cleaned_data.get("model_name")
        app_label = cleaned_data.get("app_label")
        field_name = cleaned_data.get("field_name")

        # Only validate if field_name is filled
        if model_name and field_name:
            temp_instance = self._meta.model(
                model_name=model_name,
                field_name=field_name,
                app_label=app_label,
                user=self.request.user,
            )
            try:
                temp_instance.clean()
            except Exception as e:
                self.add_error("field_name", e)

        return cleaned_data


class GroupByForm(KanbanGroupByForm):
    """Form for configuring the group-by field of the Group By list view."""

    class Meta:
        """Meta options for GroupByForm."""

        model = GroupByPreference
        fields = ["model_name", "field_name", "app_label"]
        widgets = {
            "model_name": forms.HiddenInput(),
            "app_label": forms.HiddenInput(),
            "field_name": HorillaSelect(),
        }

    # One ordered multi-select: the first field is the main group, the rest nest
    # under it. Saved as one comma-separated value.
    field_name = forms.MultipleChoiceField(required=True, label=_("Group By"))

    def clean_field_name(self):
        selected = self.cleaned_data.get("field_name") or []
        # The page posts the order the fields were picked in; a select's own value
        # order follows the option order, not the pick order.
        order = [
            n for n in (self.data.get("field_order") or "").split(",") if n in selected
        ]
        names = []
        for name in order + list(selected):
            if name not in names:
                names.append(name)
        return ",".join(names)


class TimelineSpanByForm(forms.ModelForm):
    """Form for persisted timeline start/end date fields (per user + model)."""

    main_url = forms.CharField(required=False, widget=forms.HiddenInput())
    preserve_qs = forms.CharField(required=False, widget=forms.HiddenInput())

    class Meta:
        """Meta class for time line model"""

        model = TimelineSpanBy
        fields = ["model_name", "app_label", "start_field", "end_field"]
        widgets = {
            "model_name": forms.HiddenInput(),
            "app_label": forms.HiddenInput(),
            "start_field": HorillaSelect(),
            "end_field": HorillaSelect(),
        }

    def __init__(self, *args, **kwargs):
        self.request = getattr(_thread_local, "request", None)
        super().__init__(*args, **kwargs)

        model_name = (
            self.data.get("model_name")
            or self.initial.get("model_name")
            or getattr(self.instance, "model_name", None)
        )
        app_label = (
            self.data.get("app_label")
            or self.initial.get("app_label")
            or getattr(self.instance, "app_label", None)
        )

        if model_name and app_label:
            temp = TimelineSpanBy(model_name=model_name, app_label=app_label)
            user = getattr(self.request, "user", None) if self.request else None
            choices = temp.get_model_date_fields(user=user)
            if not choices:
                choices = [("", "---------")]
            self.fields["start_field"].choices = choices
            self.fields["end_field"].choices = choices
        else:
            self.fields["start_field"].choices = [("", "---------")]
            self.fields["end_field"].choices = [("", "---------")]

    def clean(self):
        """Validate timeline start/end fields via TimelineSpanBy model clean."""
        cleaned = super().clean()
        model_name = cleaned.get("model_name")
        app_label = cleaned.get("app_label")
        start_field = cleaned.get("start_field")
        end_field = cleaned.get("end_field")
        if model_name and app_label and self.request and start_field and end_field:
            temp = TimelineSpanBy(
                model_name=model_name,
                app_label=app_label,
                start_field=start_field,
                end_field=end_field,
                user=self.request.user,
            )
            try:
                temp.clean()
            except Exception as e:
                self.add_error("start_field", e)
        return cleaned


class ColumnSelectionForm(forms.Form):
    """Form for selecting visible columns in list views."""

    visible_fields = forms.MultipleChoiceField(
        required=False, widget=forms.MultipleHiddenInput
    )

    def __init__(self, *args, **kwargs):
        """Initialize form with model and app_label; populate visible_fields choices."""
        model = kwargs.pop("model", None)
        app_label = kwargs.pop("app_label", None)
        path_context = kwargs.pop("path_context", None)
        user = kwargs.pop("user", None)
        model_name = kwargs.pop("model_name", None)
        _url_name = kwargs.pop("url_name", None)
        super().__init__(*args, **kwargs)

        if model:
            excluded_fields = ["history"]
            # Get model fields and methods as [verbose_name, field_name]
            instance = model()
            model_fields = [
                [
                    force_str(f.verbose_name or f.name.title()),
                    (
                        f.name
                        if not getattr(f, "choices", None)
                        else f"get_{f.name}_display"
                    ),
                ]
                for f in model._meta.get_fields()
                if isinstance(f, Field) and f.name not in excluded_fields
            ]

            # Use columns property if available, otherwise use model_fields
            all_fields = (
                getattr(instance, "columns", model_fields)
                if hasattr(instance, "columns")
                else model_fields
            )
            field_name_to_verbose = {f[1]: f[0] for f in all_fields}
            unique_field_names = {f[1] for f in all_fields}

            visible_field_lists = []
            removed_custom_field_lists = []
            if app_label and model_name and path_context and user:
                visibility = ListColumnVisibility.all_objects.filter(
                    user=user,
                    app_label=app_label,
                    model_name=model_name,
                    context=path_context,
                ).first()
                if visibility:
                    visible_field_lists = visibility.visible_fields
                    removed_custom_field_lists = visibility.removed_custom_fields

            choices = [(f[1], f[0]) for f in all_fields]

            for visible_field in visible_field_lists:
                if (
                    len(visible_field) >= 2
                    and visible_field[1] not in unique_field_names
                ):
                    choices.append((visible_field[1], visible_field[0]))
                    unique_field_names.add(visible_field[1])
                    field_name_to_verbose[visible_field[1]] = visible_field[0]

            for custom_field in removed_custom_field_lists:
                if len(custom_field) >= 2 and custom_field[1] not in unique_field_names:
                    choices.append((custom_field[1], custom_field[0]))
                    unique_field_names.add(custom_field[1])
                    field_name_to_verbose[custom_field[1]] = custom_field[0]

            choices.sort(key=lambda x: x[1].lower())
            self.fields["visible_fields"].choices = choices

            form_data = getattr(self, "data", None)
            if form_data:
                field_names = (
                    form_data.getlist("visible_fields")
                    if hasattr(form_data, "getlist")
                    else form_data.get("visible_fields", [])
                )
                if not isinstance(field_names, list):
                    field_names = [field_names] if field_names else []
                valid_field_names = [f for f in field_names if f in unique_field_names]
                if valid_field_names:
                    form_data = form_data.copy() if hasattr(form_data, "copy") else {}
                    if hasattr(form_data, "setlist"):
                        form_data.setlist("visible_fields", valid_field_names)
                    else:
                        form_data["visible_fields"] = valid_field_names
                    self.data = form_data


class SaveFilterListForm(forms.Form):
    """Form for saving filter configurations as reusable filter lists."""

    list_name = forms.CharField(
        max_length=100,
        required=True,
        label=_("List View Name"),
        widget=forms.TextInput(
            attrs={
                "class": "text-color-600 p-2 placeholder:text-xs  w-full border border-dark-50 rounded-md mt-1 focus-visible:outline-0 placeholder:text-dark-100 text-sm [transition:.3s] focus:border-primary-600",
                "placeholder": _("Specify the list view name"),
            }
        ),
    )
    model_name = forms.CharField(
        max_length=100, required=True, widget=forms.HiddenInput()
    )
    main_url = forms.CharField(required=False, widget=forms.HiddenInput())
    saved_list_id = forms.IntegerField(required=False, widget=forms.HiddenInput())
    make_public = forms.BooleanField(
        required=False,
        initial=False,
        label=_("Make as public"),
        widget=forms.CheckboxInput(
            attrs={
                "class": "w-4 h-4 bg-[#E9EDF7] rounded-sm accent-[#e54f38]",
            }
        ),
    )

    def clean(self):
        """Validate list name is non-empty."""
        cleaned_data = super().clean()
        list_name = cleaned_data.get("list_name")
        if not list_name or not list_name.strip():
            self.add_error("list_name", _("List name cannot be empty."))
        return cleaned_data


class HorillaHistoryForm(forms.Form):
    """Base form for filtering history by a date range (same options as the dashboard)."""

    # Named presets (today, this_week, ...) offered in the date-range dropdown.
    DATE_RANGE_CHOICES = get_date_range_choices()

    date_range = forms.CharField(required=False)
    date_from = forms.DateField(required=False)
    date_to = forms.DateField(required=False)

    def clean_date_range(self):
        """Accept only 'all', 'custom' or one of the DATE_RANGE_CHOICES keys."""
        value = (self.cleaned_data.get("date_range") or "").strip()
        valid = ["", "all", "custom"] + [key for key, _label in self.DATE_RANGE_CHOICES]
        if value not in valid:
            raise forms.ValidationError(_("Invalid date range"))
        return value

    def is_filtering(self):
        """Return True when the submitted values narrow the history down."""
        if not self.is_valid():
            return False
        date_range = self.cleaned_data.get("date_range")
        if date_range == "custom":
            return bool(
                self.cleaned_data.get("date_from") or self.cleaned_data.get("date_to")
            )
        return date_range not in ("", "all")

    def apply_filter(self, history_by_date, today):
        """Apply the selected date range to a sequence of (date, entries) pairs.

        ``today`` is the current day in the timezone the history days are
        grouped in. If the form is invalid or no range is selected, the
        original sequence is returned.
        """
        if not self.is_filtering():
            return history_by_date

        date_range = self.cleaned_data["date_range"]
        if date_range == "custom":
            start = self.cleaned_data.get("date_from")
            end = self.cleaned_data.get("date_to")
        else:
            start, end = get_preset_date_bounds(date_range, today)
        return [
            (date, entries)
            for date, entries in history_by_date
            if (start is None or date >= start) and (end is None or date <= end)
        ]


class RowField(forms.MultiValueField):
    """Multi-value field for handling multiple related fields in a row layout."""

    widget = RowFieldWidget

    def __init__(self, field_configs, *args, **kwargs):
        fields = []
        self.field_configs = field_configs
        for config in field_configs:
            if config["type"] == "select":
                fields.append(
                    forms.ChoiceField(
                        choices=config.get("choices", []),
                        required=config.get("required", True),
                    )
                )
            elif config["type"] == "text":
                fields.append(
                    forms.CharField(
                        required=config.get("required", True),
                        max_length=config.get("max_length", None),
                    )
                )
        super().__init__(fields, *args, **kwargs)
        self.is_row_field = True

    def compress(self, data_list):
        """Return the list of subfield values as the combined value for the row."""
        return data_list


class PhoneField(forms.MultiValueField):
    """Form field that pairs a country-code selector with a phone-number input.

    Compresses into a single string (``+XX NNNNNN``) saved to the CharField.
    Both sub-fields are optional so the whole field can be blank.
    """

    widget = PhoneWidget

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("required", False)
        fields = [
            forms.ChoiceField(
                choices=PHONE_COUNTRY_CODES,
                required=False,
            ),
            forms.CharField(
                required=False,
                max_length=50,
            ),
        ]
        super().__init__(fields, *args, **kwargs)
        if self.label:
            self.widget.widgets[1].attrs["placeholder"] = enter_placeholder(self.label)

    def compress(self, data_list):
        """Combine dial code and number into a single string."""
        if not data_list:
            return ""
        code = (data_list[0] or "").strip()
        number = (data_list[1] or "").strip()
        if not code and not number:
            return ""

        if number and not re.match(r"^[0-9 \-().]+$", number):
            raise ValidationError(
                _("Enter a valid phone number."), code="invalid_phone"
            )

        if number:
            import phonenumbers

            try:
                parsed = phonenumbers.parse(
                    f"{code} {number}" if code else number, None
                )
            except phonenumbers.NumberParseException as exc:
                raise ValidationError(
                    _("Enter a valid phone number."), code="invalid_phone"
                ) from exc
            if not phonenumbers.is_valid_number(parsed):
                raise ValidationError(
                    _("Enter a valid phone number."), code="invalid_phone"
                )

        if code and number:
            return f"{code} {number}"
        return number or code


ATTACHMENT_MAX_SIZE = 25 * 1024 * 1024  # 25 MB
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_OOXML_FOLDERS = {"docx": "word/", "xlsx": "xl/", "pptx": "ppt/"}
_IMAGE_FORMATS = {
    "png": {"PNG"},
    "jpg": {"JPEG"},
    "jpeg": {"JPEG"},
    "gif": {"GIF"},
    "webp": {"WEBP"},
}
ATTACHMENT_ALLOWED_EXTENSIONS = {
    "pdf",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "ppt",
    "pptx",
    "txt",
    "csv",
    "zip",
} | set(_IMAGE_FORMATS)


def _content_matches_extension(upload, ext):
    """Return True when the uploaded bytes really are a file of type ``ext``."""
    upload.seek(0)
    head = upload.read(2048)
    upload.seek(0)

    if ext == "pdf":
        return b"%PDF-" in head
    if ext in ("doc", "xls", "ppt"):
        return head.startswith(_OLE_MAGIC)
    if ext == "zip":
        return zipfile.is_zipfile(upload)
    if ext in _OOXML_FOLDERS:
        try:
            with zipfile.ZipFile(upload) as archive:
                names = archive.namelist()
        except zipfile.BadZipFile:
            return False
        finally:
            upload.seek(0)
        return "[Content_Types].xml" in names and any(
            name.startswith(_OOXML_FOLDERS[ext]) for name in names
        )
    if ext in _IMAGE_FORMATS:
        try:
            from PIL import Image

            with Image.open(upload) as image:
                image.verify()
                return image.format in _IMAGE_FORMATS[ext]
        except Exception:
            return False
        finally:
            upload.seek(0)
    if ext in ("txt", "csv"):
        return b"\x00" not in head
    return False


class HorillaAttachmentForm(forms.ModelForm):
    """Form for creating and editing attachments with title, file, and description."""

    class Meta:
        """Meta options for HorillaAttachmentForm."""

        model = HorillaAttachment
        fields = ["title", "file", "description", "is_pinned"]
        labels = {
            "file": "",  # hide label
        }
        widgets = {
            "is_pinned": forms.CheckboxInput(attrs={"class": "peer sr-only"}),
            "title": forms.TextInput(
                attrs={
                    "class": "text-color-600 p-2 placeholder:text-xs pr-[40px] w-full border border-dark-50 rounded-md mt-1 focus-visible:outline-0 placeholder:text-dark-100 text-sm [transition:.3s] focus:border-primary-600",
                    "placeholder": _("e.g. Signed Contract"),
                }
            ),
            "file": CustomFileInput(
                attrs={
                    "class": "hidden",
                    "id": "attachmentUpload",
                }
            ),
            "description": HorillaSummernoteWidget(
                settings={
                    "height": "300px",
                    "styleTags": [
                        "p",
                        "blockquote",
                        "pre",
                        "h1",
                        "h2",
                        "h3",
                        "h4",
                        "h5",
                        "h6",
                        {
                            "title": "Bold",
                            "tag": "b",
                            "className": "font-bold",
                            "value": "b",
                        },
                        {
                            "title": "Italic",
                            "tag": "i",
                            "className": "italic",
                            "value": "i",
                        },
                    ],
                }
            ),
        }

    def __init__(self, *args, inline=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.inline = inline
        if inline:
            # Compact composer on the detail page: title is optional.
            self.fields["title"].required = False
            self.fields["title"].label = ""
            self.fields["title"].widget.attrs.update(
                {
                    "class": "notes-title-input w-full bg-primary-50 text-sm font-semibold text-gray-800 placeholder:font-normal placeholder:text-gray-400 focus:outline-none",
                    "placeholder": _("Title (optional)"),
                    "autocomplete": "off",
                }
            )
            if self.instance.pk:
                # Editing in place: the pin state stays as it is. A title that
                # was derived from the note is not offered as one to edit.
                self.fields.pop("is_pinned", None)
                self.initial["title"] = (
                    self.instance.title_text if self.instance.show_title else ""
                )
            self.fields["description"].widget = HorillaSummernoteWidget(
                preset="chatter",
                settings={
                    "placeholder": str(_("Log a note…")),
                    "disableResizeEditor": True,
                    "direction": "rtl" if get_language_bidi() else "ltr",
                },
            )
            if self.instance.pk and self.instance.file:
                self.fields["remove_file"] = forms.BooleanField(
                    required=False, widget=forms.HiddenInput(attrs={"value": "False"})
                )
            file_attrs = {"class": "hidden"}
            if not self.instance.pk:
                file_attrs["id"] = "composerFile"
            self.fields["file"].widget = forms.FileInput(attrs=file_attrs)

    def clean_file(self):
        """Reject uploads that are too big, of a disallowed type, or not what their extension claims."""
        upload = self.cleaned_data.get("file")
        # Only a fresh upload is checked; False (clear) and the stored
        # FieldFile of an unchanged entry are not UploadedFile instances.
        if not isinstance(upload, UploadedFile):
            return upload

        if upload.size > ATTACHMENT_MAX_SIZE:
            raise ValidationError(
                _("File is too large. Maximum size is %(mb)s MB."),
                code="file_too_large",
                params={"mb": ATTACHMENT_MAX_SIZE // (1024 * 1024)},
            )
        ext = os.path.splitext(upload.name)[1].lstrip(".").lower()
        if ext not in ATTACHMENT_ALLOWED_EXTENSIONS:
            raise ValidationError(
                _("This file type is not allowed."), code="file_type_not_allowed"
            )
        if not _content_matches_extension(upload, ext):
            raise ValidationError(
                _("The file content does not match its extension."),
                code="file_content_mismatch",
            )
        return upload

    def clean(self):
        """In the inline composer, build the title from the note or file when left blank."""
        cleaned = super().clean()
        new_upload = self.files.get(self.add_prefix("file"))
        removing = bool(self.inline and cleaned.get("remove_file") and not new_upload)
        if removing:
            # False tells the model form to clear the stored file.
            cleaned["file"] = False
        if self.inline:
            title = (cleaned.get("title") or "").strip()
            cleaned["title"] = title or None
            if not title:
                # No title is stored for an entry logged without one; it needs a
                # note or a file instead.
                has_text = bool(
                    unescape(strip_tags(cleaned.get("description") or "")).strip()
                )
                has_file = bool(
                    cleaned.get("file") or (self.instance.file and not removing)
                )
                if not (has_text or has_file):
                    self.add_error(
                        "description", _("Write a note or attach a file to log it.")
                    )
                self.errors.pop("title", None)
        return cleaned
