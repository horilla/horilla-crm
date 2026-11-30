"""
HorillaSelect: one consistent blank option for every single-choice <select>

A dropdown's blank choice can come from Django's ``empty_label`` / ``include_blank`` or
from a ``("", "---------")`` entry in form code. Whatever the source, a select rendered
through ``HorillaSelect`` shows:
  * one blank option (added when the choices have none, duplicates dropped);
  * the blank only as the closed-state placeholder, never as a choice in the opened list
    (``data-hide-in-list``, honoured by the select2 ``templateResult`` in global.js). A blank
    with a meaningful label ("General (any model)") is a real choice and stays listed;
  * a placeholder that fits the field ("Select Country") from ``data-placeholder``;
  * an "x" to clear the value when the field is optional (``data-allow-clear``);
  * no blank at all for a required field that already has a value.
``HorillaFormMixin`` gives it to every single select of ``HorillaModelForm`` and
``HorillaMultiStepForm``; any other form can use ``HorillaSelect`` as a field's widget.
"""

import re

from django import forms
from django.forms.models import ModelChoiceIterator
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from horilla.utils.html import format_html

# CSS classes that make a <select> a select2 dropdown (initialised by global.js)
SELECT2_CLASS = "js-example-basic-single headselect"

EMPTY_CHOICE_LABEL = "---------"

# "", "---", "—" or "Select ..." / "Choose ..." are placeholders, anything else is meaningful.
_PLACEHOLDER_LABEL = re.compile(
    r"^\s*(?:[-–—_.\s]*|[-–—\s]*(?:select|choose)\b.*?)\s*$", re.IGNORECASE
)


def _is_blank(option):
    return option.get("value") in ("", None)


def is_placeholder_label(label):
    """True if ``label`` is only a placeholder ("", dashes, "Select ...")."""
    return bool(_PLACEHOLDER_LABEL.match(str(label or "")))


def normalize_blank_options(groups, *, required, has_value):
    """Return Django ``optgroups`` output with at most one, hidden-from-list blank."""
    blanks = [
        (gi, oi)
        for gi, (group_name, options, _idx) in enumerate(groups)
        if not group_name
        for oi, option in enumerate(options)
        if _is_blank(option)
    ]
    if not blanks:
        return groups

    # Keep the first blank with a meaningful label, else the first one.
    keep = next(
        (
            pos
            for pos in blanks
            if not is_placeholder_label(groups[pos[0]][1][pos[1]].get("label"))
        ),
        blanks[0],
    )
    drop_all = (
        required
        and has_value
        and is_placeholder_label(groups[keep[0]][1][keep[1]].get("label"))
    )

    result = []
    for gi, (group_name, options, idx) in enumerate(groups):
        new_options = []
        for oi, option in enumerate(options):
            if (gi, oi) in blanks:
                if (gi, oi) != keep or drop_all:
                    continue
                option = dict(option)
                if is_placeholder_label(option.get("label")):
                    option["label"] = EMPTY_CHOICE_LABEL
                # A placeholder-style blank is only the closed-state text, never a choice. A blank
                # with a meaningful label ("General (any model)") is a real choice and stays listed.
                if is_placeholder_label(option.get("label")):
                    option["attrs"] = {
                        **option.get("attrs", {}),
                        "data-hide-in-list": "",
                    }
            new_options.append(option)
        if new_options or group_name:
            result.append((group_name, new_options, idx))
    return result


class HorillaSelect(forms.Select):
    """A ``forms.Select`` with the shared blank-option behaviour; see the module docstring."""

    def __init__(self, attrs=None, choices=()):
        """Make the select a select2 dropdown unless the caller passes its own ``class``."""
        attrs = dict(attrs or {})
        attrs.setdefault("class", SELECT2_CLASS)
        super().__init__(attrs, choices)

    def use_required_attribute(self, initial):
        # Django only emits ``required`` when the first choice is blank; this widget supplies
        # the blank itself, so a required field always keeps the attribute.
        return not self.is_hidden

    def _is_required(self, attrs=None):
        return bool((attrs and attrs.get("required")) or self.attrs.get("required"))

    def optgroups(self, name, value, attrs=None):
        has_value = any(v not in ("", None) for v in (value or []))
        required = self._is_required(attrs)
        original = self.choices
        # Form code does not need to add a blank choice: a plain list of choices gets one here,
        # unless the field is required and already has a value. (A queryset field gets its blank
        # from Django's own ``empty_label``.)
        if not isinstance(original, ModelChoiceIterator):
            items = list(original)
            has_blank = any(
                not isinstance(c[1], (list, tuple)) and c[0] in ("", None)
                for c in items
            )
            if not has_blank and not (required and has_value):
                self.choices = [("", EMPTY_CHOICE_LABEL)] + items
        try:
            groups = super().optgroups(name, value, attrs)
        finally:
            self.choices = original
        return normalize_blank_options(groups, required=required, has_value=has_value)

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        widget = context["widget"]
        blank = next(
            (
                o
                for _g, options, _i in widget.get("optgroups", [])
                for o in options
                if _is_blank(o)
            ),
            None,
        )
        if blank is None:
            return context
        if not is_placeholder_label(blank["label"]):
            # Meaningful blank ("General (any model)"): a normal listed choice, so no
            # placeholder (select2 would hide it) and no "x".
            return context
        # The field's own placeholder ("Select Country"), else a generic one.
        placeholder = widget["attrs"].get("data-placeholder") or gettext(
            "Select an Option"
        )
        widget["attrs"] = {**widget["attrs"], "data-placeholder": str(placeholder)}
        if not widget["attrs"].get("required"):
            # A form can opt out (data-allow-clear="false") for a field it validates itself.
            widget["attrs"].setdefault("data-allow-clear", "true")
        return context


class PasswordInputWithEye(forms.PasswordInput):
    """Password input widget with eye icon toggle for showing/hiding password."""

    def __init__(self, attrs=None):
        """Initialize widget with default styling and optional extra attrs."""
        default_attrs = {
            "class": "text-color-600 p-2 placeholder:text-xs font-normal w-full border border-dark-50 rounded-md mt-1 focus-visible:outline-0 placeholder:text-dark-100 text-sm transition duration-300 focus:border-primary-600 pr-10",
        }
        if attrs:
            default_attrs.update(attrs)
        super().__init__(attrs=default_attrs)

    def render(self, name, value, attrs=None, renderer=None):
        """Render password input with eye toggle button markup.

        When ``keep_existing`` is set by the form (a value is already saved and
        never echoed back), show a hint and drop the HTML ``required`` so a blank keeps it.
        """
        if getattr(self, "keep_existing", False):
            attrs = {
                **(attrs or {}),
                "placeholder": gettext("Leave blank to keep current"),
            }
            attrs.pop("required", None)
        password_input = super().render(name, value, attrs, renderer)

        return format_html(
            """
            <div class="relative">
                {}
                <button type="button" class="absolute inset-y-0 end-0 pe-3 flex items-center"
                        onclick="togglePassword(this)">
                    <img src="/static/assets/icons/eye-hide.svg"
                        alt="Toggle Password"
                        class="w-4 h-4 text-gray-400 hover:text-gray-600 cursor-pointer" />
                </button>
            </div>
            <script>
            function togglePassword(btn) {{
                const container = btn.closest('.relative');
                const passwordField = container.querySelector('input');
                const eyeIcon = btn.querySelector('img');
                if (passwordField.type === 'password') {{
                    passwordField.type = 'text';
                    eyeIcon.src = '/static/assets/icons/eye.svg';
                }} else {{
                    passwordField.type = 'password';
                    eyeIcon.src = '/static/assets/icons/eye-hide.svg';
                }}
            }}
            </script>
            """,
            password_input,
        )


class RowFieldWidget(forms.MultiWidget):
    """Multi-widget for rendering multiple fields in a single row layout."""

    template_name = "forms/widgets/row_field_widget.html"

    def __init__(self, field_configs, attrs=None):
        widgets = []
        self.field_configs = field_configs
        for config in field_configs:
            if config["type"] == "select":
                widgets.append(
                    forms.Select(
                        attrs={
                            "class": "normal-seclect headselect",
                            "choices": config.get("choices", []),
                        }
                    )
                )
            elif config["type"] == "text":
                widgets.append(
                    forms.TextInput(
                        attrs={
                            "class": "h-[35px] text-color-600 p-2 placeholder:text-xs w-full border border-dark-50 rounded-md focus-visible:outline-0 placeholder:text-dark-100 text-sm transition focus:border-primary-600",
                            "placeholder": config.get("placeholder", "Enter Value"),
                        }
                    )
                )
        super().__init__(widgets, attrs)

    def decompress(self, value):
        """Split a combined value into one value per subwidget."""
        if isinstance(value, (list, tuple)):
            return list(value)
        return [None] * len(self.widgets)

    def get_context(self, name, value, attrs):
        """Add field_configs to the widget template context."""
        context = super().get_context(name, value, attrs)
        context["field_configs"] = self.field_configs
        return context


class CustomFileInput(forms.ClearableFileInput):
    """Custom file input widget with enhanced display and preview capabilities."""

    template_name = "forms/widgets/custom_file_input.html"

    def get_context(self, name, value, attrs):
        """Add selected_filename and other display data to the widget template context."""
        context = super().get_context(name, value, attrs)

        selected_filename = None
        if value:
            # Check if it's a FieldFile object
            if hasattr(value, "name") and value.name:
                # Extract just the filename from the full path
                selected_filename = value.name.split("/")[-1]
            elif isinstance(value, str):
                selected_filename = value.split("/")[-1]

        context["selected_filename"] = selected_filename
        return context


class CheckboxGridSelectMultiple(forms.CheckboxSelectMultiple):
    """Checkbox-grid widget for any multi-choice field (weekdays, roles, etc).

    Renders options as a responsive grid of bordered checkbox+label
    pills instead of Django's default stacked ``<ul><li>`` list or the
    select2 tag-input that generic Horilla forms apply to ordinary
    ``forms.Select``-based widgets. Drop-in replacement for
    ``forms.SelectMultiple``/``forms.CheckboxSelectMultiple`` on any
    ``ModelMultipleChoiceField`` or ``MultipleChoiceField``.

    Generic form templates (e.g. single_form_view.html) key off
    ``widget.input_type == "checkbox"`` to detect a *single* boolean
    toggle field and render it as an on/off switch. That check can't
    tell a lone ``CheckboxInput`` apart from this multi-option widget,
    since Django gives both the same ``input_type`` value. ``input_type``
    is set to ``None`` here so this widget is treated as a regular field
    by those templates; ``create_option`` is overridden to still emit
    ``type="checkbox"`` on each individual option input, since Django's
    ``ChoiceWidget.create_option`` otherwise reads that type from
    ``self.input_type`` too.
    """

    template_name = "forms/widgets/checkbox_grid_select.html"
    option_template_name = "forms/widgets/checkbox_grid_option.html"
    input_type = None

    def create_option(self, *args, **kwargs):
        """Create a checkbox option for the checkbox grid select multiple widget."""
        option = super().create_option(*args, **kwargs)
        option["type"] = "checkbox"
        return option


class DayQuickFillWidget(forms.Widget):
    """UI-only helper that bulk-fills the per-day start/end time inputs.

    Renders a start/end time pair plus one checkbox per weekday and an
    "Apply" button. Nothing here is submitted (the inputs carry no ``name``);
    the inline script copies the chosen range into the ``<day>_start`` /
    ``<day>_end`` inputs of the ticked days. Use it with a non-model,
    ``required=False`` form field placed before the per-day fields.
    """

    template_name = "forms/widgets/day_quick_fill.html"

    def __init__(self, attrs=None, field_prefix=""):
        """``field_prefix`` is what sits between ``id_`` and ``<day>_start``/``_end``.

        Empty for ``monday_start``; ``"break1_diff_"`` for ``break1_diff_monday_start``.
        """
        super().__init__(attrs)
        self.field_prefix = field_prefix

    def get_context(self, name, value, attrs):
        """Add the weekday list (short code, label, field-name prefix)."""
        # Local import: keeps this module's import graph unchanged
        from horilla.utils.choices import DAY_LABELS, SHORT_TO_DAY_PREFIX, WEEK_ORDER

        context = super().get_context(name, value, attrs)
        context["widget"]["field_prefix"] = self.field_prefix
        context["widget"]["days"] = [
            {
                "code": code,
                "label": DAY_LABELS[code],
                "prefix": SHORT_TO_DAY_PREFIX[code],
            }
            for code in WEEK_ORDER
        ]
        return context

    def value_from_datadict(self, data, files, name):
        """Never read back; this widget is display-only."""
        return None


# Phone country-dial-code data: (dial_code, country_name)
def _build_phone_country_codes():
    """Build sorted, deduplicated dial-code choices from the phonenumbers library."""
    try:
        import phonenumbers

        seen = set()
        codes = []
        for region in sorted(phonenumbers.SUPPORTED_REGIONS):
            dial = phonenumbers.country_code_for_region(region)
            label = f"+{dial}"
            if label not in seen:
                seen.add(label)
                codes.append((label, label))
        codes.sort(key=lambda x: int(x[0][1:]))
        return [("", "---")] + codes
    except ImportError:
        return [("", "---")]


PHONE_COUNTRY_CODES = _build_phone_country_codes()


class PhoneWidget(forms.MultiWidget):
    """Phone input widget combining a country-code selector and a number input.

    Stores the combined value in the underlying CharField as ``+XX NNNNNN``.
    No migration is required — the field type is unchanged.
    """

    template_name = "forms/widgets/phone_widget.html"

    def __init__(self, attrs=None, placeholder=None):
        widgets = [
            HorillaSelect(
                choices=PHONE_COUNTRY_CODES,
                attrs={
                    # The blank "---" entry is only the closed-state placeholder (not listed);
                    # the "x" lets the user clear a code they picked.
                    "class": f"{SELECT2_CLASS} phone-country-code",
                    "data-placeholder": "+",
                },
            ),
            forms.TextInput(
                attrs={
                    "class": (
                        "phone-number-input text-color-600 p-2 placeholder:text-xs "
                        "w-full border border-dark-50 rounded-md "
                        "focus-visible:outline-0 placeholder:text-dark-100 text-sm "
                        "[transition:.3s] focus:border-primary-600"
                    ),
                    "placeholder": placeholder or _("Enter Phone Number"),
                }
            ),
        ]
        super().__init__(widgets, attrs)

    def decompress(self, value):
        """Split stored ``+XX NNNNNN`` into [dial_code, number]."""
        if value:
            value = value.strip()
            if value.startswith("+"):
                # Match longest known dial code first
                for code, _ in PHONE_COUNTRY_CODES[1:]:
                    if value.startswith(code):
                        rest = value[len(code) :].strip()
                        return [code, rest]
                parts = value.split(" ", 1)
                if len(parts) == 2:
                    return parts
                return ["", value]
            return ["", value]
        return ["", ""]

    def render(self, name, value, attrs=None, renderer=None):
        """Render as a flex row: [Select2 country-code select][number input]."""
        if not isinstance(value, list):
            value = self.decompress(value)
        code_widget, number_widget = self.widgets
        final_attrs = self.build_attrs(self.attrs, attrs or {})
        id_ = final_attrs.get("id", f"id_{name}")
        select_id = f"{id_}_0"

        code_html = code_widget.render(f"{name}_0", value[0], {"id": select_id})
        number_html = number_widget.render(f"{name}_1", value[1], {"id": f"{id_}_1"})

        if isinstance(code_widget, forms.HiddenInput):
            return format_html(
                '<div class="phone-widget-wrapper">{}{}</div>',
                code_html,
                number_html,
            )

        # No per-field init script here: the country-code <select> carries
        # "js-example-basic-single" (see widgets above), so the app-wide
        # htmx:afterSwap handler in global.js already re-initialises it,
        # scoped to the swapped content. A per-field script bound its own
        # permanent document-level listener keyed by this element's id;
        # since ids are reused across wizard steps, that listener kept
        # firing select2() on later steps' hidden replacement input too.
        return format_html(
            '<div class="flex items-center gap-2 w-full phone-widget-wrapper mt-1">'
            '<div style="width:25%;min-width:5.5rem;flex-shrink:0">{}</div>'
            '<div style="width:75%">{}</div>'
            "</div>",
            code_html,
            number_html,
        )
