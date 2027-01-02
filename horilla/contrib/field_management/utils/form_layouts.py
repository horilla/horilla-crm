"""
Resolve, apply and store per-company create form layouts.

A layout is the ordered set of ``FormLayoutField`` rows for one model in the
active company. A model without rows has no layout, so installing this app
changes nothing until an administrator saves one.
"""

# Standard library imports
from dataclasses import dataclass

# Third-party imports (Django)
from django import forms

# First party imports (Horilla)
from horilla.apps import apps as django_apps
from horilla.contrib.core.models import HorillaContentType
from horilla.contrib.utils.middlewares import get_current_request
from horilla.db import transaction
from horilla.urls import NoReverseMatch, Resolver404, get_resolver, resolve, reverse

# Local imports
from ..models import FormLayoutField
from ..registry.form_layouts import is_layout_configurable

_REQUEST_CACHE_ATTR = "_form_layout_cache"


@dataclass(frozen=True)
class FormLayout:
    """A saved layout: field names in display order, and the ones to leave out."""

    order: tuple
    hidden: frozenset
    full_width: frozenset = frozenset()


@dataclass(frozen=True)
class LayoutEntry:
    """One field of a create form, as shown in the settings editor."""

    name: str
    label: str
    required: bool
    visible: bool
    is_custom: bool
    full_width: bool = False


def get_form_layout(model):
    """
    Return the saved create form layout for ``model``, or None.

    Scoped to the active company through the model's default manager. Results
    are cached on the current request so a page that builds several forms for
    the same model does not re-query.
    """
    if model is None or not is_layout_configurable(model):
        return None

    cache_key = model._meta.label_lower
    request = get_current_request()
    cache = None
    if request is not None:
        cache = getattr(request, _REQUEST_CACHE_ATTR, None)
        if cache is None:
            cache = {}
            setattr(request, _REQUEST_CACHE_ATTR, cache)
        if cache_key in cache:
            return cache[cache_key]

    content_type = HorillaContentType.objects.get_for_model(model)
    rows = list(
        FormLayoutField.objects.filter(content_type=content_type, is_active=True)
        .order_by("sequence", "pk")
        .values_list("field_name", "is_visible", "is_full_width")
    )
    layout = None
    if rows:
        layout = FormLayout(
            order=tuple(name for name, _visible, _wide in rows),
            hidden=frozenset(name for name, visible, _wide in rows if not visible),
            full_width=frozenset(name for name, _visible, wide in rows if wide),
        )

    if cache is not None:
        cache[cache_key] = layout
    return layout


def clear_form_layout_cache(request=None):
    """Forget layouts cached on ``request`` (defaults to the current request)."""
    request = request or get_current_request()
    if request is not None and hasattr(request, _REQUEST_CACHE_ATTR):
        delattr(request, _REQUEST_CACHE_ATTR)


def is_empty_value(value):
    """Return True for the values a form treats as "nothing entered"."""
    return value is None or value == "" or value == [] or value == ()


def apply_form_layout(form, layout, protected=()):
    """
    Leave hidden fields out of ``form`` and put the rest in layout order.

    A field is only removed when leaving it out cannot block or corrupt the
    save: required fields, fields that already render as hidden inputs and
    names in ``protected`` (e.g. values the view pre-filled) always stay.
    Fields the layout does not mention keep their position after the ordered
    ones, so a field added later shows up instead of silently disappearing.

    Returns the names that were removed.
    """
    if form is None or layout is None:
        return []

    protected = set(protected or ())
    removed = []
    for name in layout.hidden:
        field = form.fields.get(name)
        if field is None or name in protected:
            continue
        if field.required or field.widget.is_hidden:
            continue
        del form.fields[name]
        removed.append(name)

    form.order_fields([name for name in layout.order if name in form.fields])
    return removed


def get_create_form_class(model):
    """
    Return the single-page create form class for ``model``.

    The editor must list the fields of the form that create requests really
    render, so this follows the same path as the view extensions: a
    multi-step view of ``model`` marks its own entry ``active: True`` in
    ``form_mode`` (the same list the mode switcher renders from), so the
    other entry names its single-page counterpart, and that view's
    ``form_class`` is the create form. Without such a wizard, a single-page
    form view of ``model`` whose ``form_mode`` names a counterpart the same
    way is used. Otherwise a generic Horilla model form stands in. The
    result is composed with registered form extensions.
    """
    # First party imports (Horilla)
    from horilla.contrib.generics.forms import HorillaModelForm
    from horilla.extension.forms.resolve import resolve_form_class

    form_class = _find_create_form_class(model)
    if form_class is None:
        return forms.modelform_factory(model, form=HorillaModelForm, fields="__all__")
    return resolve_form_class(form_class)


def _find_create_form_class(model):
    """Return the ``form_class`` of ``model``'s single-page create view, or None."""
    # First party imports (Horilla)
    from horilla.contrib.generics.views.multi_form import HorillaMultiStepFormView
    from horilla.contrib.generics.views.single_form import HorillaSingleFormView

    # Loading every URLconf imports every view module, so all subclasses exist.
    get_resolver().url_patterns

    for view_class in _iter_subclasses(HorillaMultiStepFormView):
        if getattr(view_class, "model", None) is not model:
            continue
        form_class = _single_step_create_form_class(view_class)
        if form_class is not None:
            return form_class

    for view_class in _iter_subclasses(HorillaSingleFormView):
        if getattr(view_class, "model", None) is not model:
            continue
        if view_class.form_class is not None and _counterpart_url_name(view_class):
            return view_class.form_class
    return None


def _counterpart_url_name(view_class):
    """
    Return the ``url_name`` of ``view_class.form_mode``'s non-active entry.

    A view declares its own form as ``active: True`` in ``form_mode`` (the
    same list the mode switcher renders from — see
    ``FormViewCommonMixin.form_mode`` in
    ``horilla/contrib/generics/views/toolkit/form_mixin.py``); the other
    entry is its counterpart (wizard <-> single-page). None when the view
    declares no ``form_mode``, or every entry is active.
    """
    for mode in getattr(view_class, "form_mode", None) or []:
        if not mode.get("active"):
            return mode.get("url_name")
    return None


def _iter_subclasses(base):
    """Return every subclass of ``base``, sorted so discovery is deterministic."""
    found = set()
    pending = list(base.__subclasses__())
    while pending:
        cls = pending.pop()
        if cls in found:
            continue
        found.add(cls)
        pending.extend(cls.__subclasses__())
    return sorted(found, key=lambda cls: (cls.__module__, cls.__qualname__))


def _single_step_create_form_class(view_class):
    """Follow a wizard's non-active form_mode entry to that view's form."""
    url_name = _counterpart_url_name(view_class)
    if isinstance(url_name, dict):
        url_name = url_name.get("create")
    if not url_name:
        return None
    try:
        match = resolve(reverse(url_name))
    except (NoReverseMatch, Resolver404):
        return None
    target = getattr(match.func, "view_class", None)
    if target is None or getattr(target, "model", None) is not view_class.model:
        return None
    return getattr(target, "form_class", None)


def get_default_full_width_names(model):
    """
    Return the fields ``model``'s forms already render across both columns.

    Collected from the ``full_width_fields`` / ``fullwidth_fields`` the
    model's form views declare, plus the custom fields marked full width, so
    the editor starts from what the default form really looks like.
    """
    # First party imports (Horilla)
    from horilla.contrib.generics.views.multi_form import HorillaMultiStepFormView
    from horilla.contrib.generics.views.single_form import HorillaSingleFormView

    # Loading every URLconf imports every view module, so all subclasses exist.
    get_resolver().url_patterns

    # Only the create/edit views: other views of the same model (e.g. a
    # change-owner form) declare their own full-width fields.
    create_form_class = _find_create_form_class(model)
    names = set()
    for base in (HorillaMultiStepFormView, HorillaSingleFormView):
        for view_class in _iter_subclasses(base):
            if getattr(view_class, "model", None) is not model:
                continue
            if (
                base is HorillaSingleFormView
                and getattr(view_class, "form_class", None) is not create_form_class
            ):
                continue
            names.update(getattr(view_class, "full_width_fields", None) or ())
            names.update(getattr(view_class, "fullwidth_fields", None) or ())

    if django_apps.is_installed("horilla.contrib.field_management"):
        # First-party / Horilla apps
        from horilla.contrib.field_management.utils.custom_fields import (
            get_full_width_custom_field_names,
        )

        names.update(get_full_width_custom_field_names(model))
    return names


def build_layout_entries(model, request=None):
    """
    Describe the fields of ``model``'s create form for the settings editor.

    The form is built the way a create request builds it, so custom fields
    and requiredness overrides from other apps are reflected. Entries follow
    the saved layout, then the form's own order for fields it does not cover.
    """
    # First party imports (Horilla)
    from horilla.contrib.generics.forms import HorillaModelForm

    form_class = get_create_form_class(model)
    kwargs = {}
    if issubclass(form_class, HorillaModelForm):
        kwargs["request"] = request or get_current_request()
    form = form_class(**kwargs)

    layout = get_form_layout(model)
    hidden = layout.hidden if layout else frozenset()
    position = (
        {name: index for index, name in enumerate(layout.order)} if layout else {}
    )
    default_full_width = get_default_full_width_names(model)

    indexed = []
    for index, (name, field) in enumerate(form.fields.items()):
        if field.widget.is_hidden:
            continue
        required = bool(field.required)
        entry = LayoutEntry(
            name=name,
            label=str(form[name].label or name),
            required=required,
            visible=required or name not in hidden,
            is_custom=_is_custom_field(name, field),
            full_width=(
                name in default_full_width
                or (layout is not None and name in layout.full_width)
            ),
        )
        indexed.append((position.get(name, len(position)), index, entry))

    indexed.sort(key=lambda item: (item[0], item[1]))
    return [entry for _position, _index, entry in indexed]


def _is_custom_field(name, field):
    """Return True for fields added at runtime by a custom-fields app."""
    if getattr(field, "is_custom_field", False):
        return True
    if not django_apps.is_installed("horilla.contrib.field_management"):
        return False
    try:
        # First-party / Horilla apps
        from horilla.contrib.field_management.utils.custom_fields import (
            is_custom_field_name,
        )
    except ImportError:
        return False
    return is_custom_field_name(name)


def save_form_layout(
    model, ordered_names, visible_names, company, request=None, full_width_names=None
):
    """
    Replace the stored layout for ``model`` in ``company``.

    Unknown names are ignored, required fields are always stored as visible,
    fields missing from ``ordered_names`` are appended in form order and rows
    for fields the form no longer has are removed. ``full_width_names`` marks
    the fields that span both columns. Returns the saved entries.
    """
    entries = {entry.name: entry for entry in build_layout_entries(model, request)}
    visible_names = set(visible_names or ())
    full_width_names = set(full_width_names or ())

    order = [name for name in dict.fromkeys(ordered_names or ()) if name in entries]
    order += [name for name in entries if name not in order]

    content_type = HorillaContentType.objects.get_for_model(model)
    with transaction.atomic():
        existing = {
            row.field_name: row
            for row in FormLayoutField.all_objects.filter(
                content_type=content_type, company=company
            )
        }
        for sequence, name in enumerate(order, start=1):
            row = existing.pop(name, None) or FormLayoutField(
                content_type=content_type, company=company, field_name=name
            )
            row.is_visible = entries[name].required or name in visible_names
            row.sequence = sequence
            row.is_full_width = name in full_width_names
            row.is_active = True
            row.save()
        for row in existing.values():
            row.delete()

    clear_form_layout_cache(request)
    return build_layout_entries(model, request)


def reset_form_layout(model, company, request=None):
    """Delete the stored layout for ``model`` in ``company``; returns rows removed."""
    content_type = HorillaContentType.objects.get_for_model(model)
    deleted, _details = FormLayoutField.all_objects.filter(
        content_type=content_type, company=company
    ).delete()
    clear_form_layout_cache(request)
    return deleted
