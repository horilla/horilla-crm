"""
Detail field visibility and selector views for horilla.contrib.generics.

HTMX views for detail field visibility and column selector modals.
"""

# Standard library imports
import json
import logging

# Third-party imports (Django)
from django.db.models.fields import Field
from django.utils.encoding import force_str

from horilla.apps import apps

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.core.models import (
    DetailFieldVisibility,
    KanbanPreference,
    SplitViewFieldVisibility,
)
from horilla.contrib.core.utils import filter_hidden_fields
from horilla.shortcuts import render
from horilla.urls import resolve, reverse
from horilla.utils.decorators import htmx_required, method_decorator
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import View
from horilla.web import HttpResponse, ScriptResponse

from ...methods import get_field_icon

# Local imports
from ..details import HorillaDetailView
from .user_picker import PICKER_EXCLUDED_FIELDS

logger = logging.getLogger(__name__)


def _ensure_json_serializable(fields_list):
    """Convert all values to plain str for JSON serialization (avoids lazy __proxy__)."""
    return [[str(v), str(n)] for v, n in fields_list]


def get_detail_field_defaults_no_request(model):
    """
    Get default header_fields and details_fields without request (for signals).
    When request is None, section view resolution may fall back to model fields.
    """
    return _get_detail_field_defaults(model, None)


def _get_detail_field_defaults(model, request):
    """Get default header_fields and details_fields for a model's detail view."""
    default_header = []
    default_details = []

    detail_view_class = HorillaDetailView._view_registry.get(model)
    if detail_view_class:
        # Use view's effective excluded fields (base_excluded_fields + excluded_fields)
        base = getattr(detail_view_class, "base_excluded_fields", None)
        extra = getattr(detail_view_class, "excluded_fields", [])
        if base is not None:
            excluded = set(base) | set(extra or [])
        else:
            excluded = (
                set(extra)
                if extra
                else {
                    "id",
                    "created_at",
                    "updated_at",
                    "history",
                    "is_active",
                    "additional_info",
                }
            )
        if request is not None and request.session.get("show_all_companies", False):
            excluded = set(excluded) - {"company"}
        # Automatically exclude pipeline_field from header and details
        pf = getattr(detail_view_class, "pipeline_field", None)
        if pf:
            excluded = excluded | {str(pf)}
        body = getattr(detail_view_class, "body", [])
        try:
            default_header = [
                [force_str(model._meta.get_field(f).verbose_name), str(f)]
                for f in body
                if f not in excluded
            ]
        except Exception:
            default_header = []
        details_url = getattr(detail_view_class, "details_section_url_name", None)
        if not details_url and request:
            details_url = request.GET.get("details_section_url") or None
        if details_url:
            try:
                resolved = resolve(reverse(details_url, kwargs={"pk": 1}))
                section_view = getattr(resolved.func, "view_class", None)
                if section_view:
                    view_inst = section_view()
                    view_inst.request = request
                    view_inst.model = model
                    raw_details = view_inst.get_default_body()
                    default_details = _ensure_json_serializable(raw_details)
                    # Automatically exclude pipeline_field (section view may not have it in GET)
                    if pf and default_details:
                        default_details = [
                            f
                            for f in default_details
                            if (
                                f[1]
                                if isinstance(f, (list, tuple)) and len(f) >= 2
                                else f
                            )
                            != str(pf)
                        ]
                else:
                    raise ValueError("No section view")
            except Exception:
                default_details = [
                    [force_str(f.verbose_name), str(f.name)]
                    for f in model._meta.get_fields()
                    if isinstance(f, Field)
                    and f.name not in excluded
                    and hasattr(f, "verbose_name")
                ]
        else:
            # Use detail view's effective excluded (already base + child excluded_fields); pipeline_field already in excluded
            default_details = [
                [force_str(f.verbose_name), str(f.name)]
                for f in model._meta.get_fields()
                if isinstance(f, Field)
                and f.name not in excluded
                and hasattr(f, "verbose_name")
            ]
    else:
        # No registered detail view; use HorillaDetailView base_excluded_fields
        excluded = set(HorillaDetailView.base_excluded_fields)
        default_header = default_details = [
            [force_str(f.verbose_name), str(f.name)]
            for f in model._meta.get_fields()
            if isinstance(f, Field)
            and f.name not in excluded
            and hasattr(f, "verbose_name")
        ]
    default_header = _ensure_json_serializable(default_header)
    return default_header, default_details


@method_decorator(htmx_required, name="dispatch")
class FieldSelectorView(LoginRequiredMixin, View):
    """
    Base for the per-user "pick and order the fields shown here" modals
    (split view detail panel, kanban cards).

    Subclasses set ``visibility_model`` (a ``UserViewPreference`` that stores the
    chosen ``[verbose_name, field_name]`` pairs in ``fields_attr``), the URL name
    used to post back and the modal title.
    """

    template_name = "field_selector_modal.html"
    visibility_model = None
    fields_attr = "details_fields"
    selector_url_name = ""
    modal_title = ""
    include_custom_fields = True
    # Which concrete view (e.g. one tab of a tabbed page) the selection is for.
    view_key = ""

    def _saved_fields(self, visibility, model):
        """The saved ``[verbose_name, field_name]`` pairs on ``visibility``."""
        return getattr(visibility, self.fields_attr) if visibility else []

    def _default_names(self, request, model, all_fields):
        """Field names shown when the user has not saved a selection."""
        return [name for _label, name in all_fields]

    def _field_icon(self, model, field_name):
        """Font Awesome class shown next to a field, or ``""``."""
        return ""

    def _slot_labels(self, model):
        """Labels of the leading visible rows that have a fixed role (e.g. Header)."""
        return []

    def _max_visible(self, model):
        """Most fields the user may show, or ``None`` for no limit."""
        return None

    min_visible = 1
    # Overrides the generated "Select at least N fields" text when set.
    min_visible_message = None

    def _required_count(self, request, model):
        """Fields that must be picked: ``min_visible``, or fewer if the model offers fewer."""
        if self.min_visible <= 1:
            return self.min_visible
        return min(self.min_visible, len(self._selectable_fields(request, model)))

    def _min_error(self, required):
        if self.min_visible_message:
            return self.min_visible_message
        if required <= 1:
            return _("Select at least one field to display.")
        return _("Select at least %(count)d fields to display.") % {"count": required}

    def _get_model(self, data):
        app_label = data.get("app_label")
        model_name = data.get("model_name")
        model_name = model_name.strip('"') if model_name else model_name
        if model_name and "." in model_name:
            model_name = model_name.split(".")[-1]
        if not app_label or not model_name:
            return None
        try:
            return apps.get_model(app_label=app_label, model_name=model_name)
        except (LookupError, ValueError):
            return None

    excluded_fields_attrs = (
        "base_excluded_fields",
        "excluded_fields",
        "split_excluded_fields",
    )

    def _excluded_fields_view_class(self, model):
        """View class whose excluded-field attributes also hide fields here."""
        return HorillaDetailView._view_registry.get(model)

    def _selectable_fields(self, request, model):
        """Return [[verbose_name, field_name], ...] mirroring the split panel's defaults."""
        excluded = {
            "id",
            "created_at",
            "updated_at",
            "history",
            "is_active",
            "additional_info",
            "created_by",
            "updated_by",
        }
        # Credentials and login metadata are never offered, whatever the model.
        excluded.update(PICKER_EXCLUDED_FIELDS)
        excluded.add("is_superuser")
        if not request.session.get("show_all_companies", False):
            excluded.add("company")
        view_class = self._excluded_fields_view_class(model)
        if view_class:
            for attr in self.excluded_fields_attrs:
                excluded.update(getattr(view_class, attr, None) or [])
            pipeline_field = getattr(view_class, "pipeline_field", None)
            if pipeline_field:
                excluded.add(str(pipeline_field))
        if request.session.get("show_all_companies", False):
            excluded.discard("company")
        fields = [
            [force_str(f.verbose_name or f.name.title()), f.name]
            for f in model._meta.get_fields()
            if isinstance(f, Field)
            and hasattr(f, "verbose_name")
            and getattr(f, "editable", True)
            and f.name not in excluded
        ]
        visible = filter_hidden_fields(request.user, model, [f[1] for f in fields])
        fields = [f for f in fields if f[1] in visible]
        if not self.include_custom_fields:
            return fields
        try:
            from horilla.contrib.field_management.utils.custom_fields import (
                custom_field_form_name,
                get_custom_field_definitions,
                safe_custom_field_label,
            )

            fields += [
                [force_str(safe_custom_field_label(defn)), custom_field_form_name(defn)]
                for defn in get_custom_field_definitions(model)
            ]
        except Exception:  # field_management unavailable or model without custom fields
            logger.debug("No custom fields for %s", model, exc_info=True)
        return fields

    def _saved_queryset(self, request, model):
        """The user's saved row(s) for ``model``."""
        return self.visibility_model.all_objects.filter(
            user=request.user,
            app_label=model._meta.app_label,
            model_name=model._meta.model_name,
        )

    def _save_selection(self, request, model, fields):
        """Persist the chosen ``[verbose_name, field_name]`` pairs."""
        visibility, _created = self.visibility_model.all_objects.get_or_create(
            user=request.user,
            app_label=model._meta.app_label,
            model_name=model._meta.model_name,
        )
        setattr(visibility, self.fields_attr, _ensure_json_serializable(fields))
        visibility.save()

    def _reset_selection(self, request, model):
        """Forget the saved selection so the defaults apply again."""
        self._saved_queryset(request, model).delete()

    # Set by ``as_view(reset_only=True)`` for routes that only forget the saved selection.
    reset_only = False
    # Whether the modal is scoped to one URL name (list and detail views are).
    requires_url_name = False
    url_name = None
    model = None

    def _load_scope(self, data):
        """Read what the selection is scoped to (``view_key``, ``url_name``) from GET/POST."""
        self.view_key = (data.get("view_key") or "").strip()
        self.url_name = data.get("url_name")

    def _scope_missing(self):
        """True when the request lacks a scope this selector needs."""
        return self.requires_url_name and not self.url_name

    def _clean_selection(self, request, model, names):
        """Turn posted field names into ``[verbose_name, field_name]`` pairs."""
        allowed = {
            name: label for label, name in self._selectable_fields(request, model)
        }
        return [[allowed[name], name] for name in names if name in allowed]

    def _saved_response(self):
        """Response after a successful save."""
        return ScriptResponse(extra="closeModal();", reload=True)

    def _reset_response(self):
        """Response after the saved selection was forgotten."""
        return ScriptResponse(close=True, reload=True)

    # CSS selector of the modal's form, swapped in place to show a save error.
    form_selector = "#fieldSelectorForm"

    def _show_empty(self, context):
        """Show the lists as the user submitted them (what they picked, in order)."""
        rows = list(context.get("visible_fields") or []) + list(
            context.get("available_fields") or []
        )
        by_name = {row[1]: row for row in rows}
        posted = [
            n for n in self.request.POST.getlist("visible_fields") if n in by_name
        ]
        context["visible_fields"] = [by_name[n] for n in posted]
        context["available_fields"] = [row for row in rows if row[1] not in set(posted)]

    def _empty_selection_response(self, message=None):
        """Re-render the open modal with an inline error, replacing only its form."""
        context = self.get_context_data()
        self._show_empty(context)
        context["error"] = message or self._min_error(self.min_visible)
        response = render(self.request, self.template_name, context)
        response["HX-Retarget"] = self.form_selector
        response["HX-Reswap"] = "outerHTML"
        response["HX-Reselect"] = self.form_selector
        return response

    def get_context_data(self, **kwargs):
        """Context for the modal: the visible and available fields for ``self.model``."""
        request = self.request
        model = self.model
        all_fields = self._selectable_fields(request, model)
        labels = {name: label for label, name in all_fields}
        visibility = self._saved_queryset(request, model).first()
        saved = self._saved_fields(visibility, model)
        saved_names = [
            str(f[1] if isinstance(f, (list, tuple)) and len(f) >= 2 else f)
            for f in saved or []
        ]
        has_custom = bool(saved_names)
        visible_names = [n for n in saved_names if n in labels] or (
            self._default_names(request, model, all_fields)
        )
        slot_labels = [force_str(label) for label in self._slot_labels(model)]
        max_visible = self._max_visible(model)
        if max_visible:
            visible_names = visible_names[:max_visible]
        visible_fields = [
            [
                labels[n],
                n,
                self._field_icon(model, n),
                slot_labels[index] if index < len(slot_labels) else "",
            ]
            for index, n in enumerate(visible_names)
        ]
        available_fields = [
            [label, name, self._field_icon(model, name), ""]
            for label, name in all_fields
            if name not in set(visible_names)
        ]
        return {
            "app_label": model._meta.app_label,
            "model_name": model._meta.model_name,
            "view_key": self.view_key,
            "visible_fields": visible_fields,
            "available_fields": available_fields,
            "has_custom_visibility": has_custom,
            "slot_labels": json.dumps(slot_labels),
            "max_visible": max_visible or "",
            "selector_url": reverse(self.selector_url_name),
            "modal_title": self.modal_title,
        }

    def get(self, request, *args, **kwargs):
        """Render the field selector."""
        model = self._get_model(request.GET)
        if model is None:
            return HttpResponse(
                '<div id="error-message" class="p-4 text-red-600">Invalid model or app label</div>',
                status=200,
            )
        self.model = model
        self._load_scope(request.GET)
        if self._scope_missing():
            return HttpResponse(
                '<div id="error-message" class="p-4 text-red-600">Missing app_label, model_name or url_name</div>',
                status=200,
            )
        return render(request, self.template_name, self.get_context_data())

    def form_valid(self, form=None):
        """Save the chosen fields (order preserved); ``form`` is unused."""
        request = self.request
        fields = self._clean_selection(
            request, self.model, request.POST.getlist("visible_fields")
        )
        required = self._required_count(request, self.model)
        if len(fields) < required:
            return self._empty_selection_response(self._min_error(required))
        max_visible = self._max_visible(self.model)
        if max_visible:
            fields = fields[:max_visible]
        self._save_selection(request, self.model, fields)
        return self._saved_response()

    def post(self, request, *args, **kwargs):
        """Save the chosen fields, or forget them when resetting."""
        model = self._get_model(request.POST)
        if model is None:
            return HttpResponse(status=400)
        self.model = model
        self._load_scope(request.POST)
        if self._scope_missing():
            return HttpResponse(status=400)
        if self.reset_only or request.POST.get("reset"):
            self._reset_selection(request, model)
            return self._reset_response()
        return self.form_valid(None)


@method_decorator(htmx_required, name="dispatch")
class DetailFieldSelectorView(FieldSelectorView):
    """Pick and order the header and details fields of a detail view.

    Also serves the save and reset routes (``reset_only=True``) for that modal.
    """

    template_name = "add_field_to_detail.html"
    requires_url_name = True
    modal_title = _("Detail Fields")
    form_selector = "#detailFieldSelectorForm"

    # Fewest fields each section needs (fewer if the model offers fewer).
    min_header_fields = 3
    min_details_fields = 5

    def _show_empty(self, context):
        """Show each section as submitted (an emptied section stays empty)."""
        for shown, available, posted_key in (
            ("header_fields", "header_available", "header_fields"),
            ("details_fields", "details_available", "details_fields"),
        ):
            rows = list(context.get(shown) or []) + list(context.get(available) or [])
            by_name = {row[1]: row for row in rows}
            posted = [n for n in self.request.POST.getlist(posted_key) if n in by_name]
            context[shown] = [by_name[n] for n in posted]
            context[available] = [row for row in rows if row[1] not in set(posted)]

    def _scope_names(self, data):
        """``(app_label, model_name)`` as posted, with any ``app.`` prefix removed."""
        model_name = data.get("model_name")
        model_name = model_name.strip('"') if model_name else model_name
        if model_name and "." in model_name:
            model_name = model_name.split(".")[-1]
        return data.get("app_label"), model_name

    def _saved_response(self):
        return ScriptResponse(extra="closeContentModal();", reload=True)

    def _reset_response(self):
        return ScriptResponse(extra="closeContentModal();", reload=True)

    def _reset_selection(self, request, model):
        app_label, model_name = self._scope_names(request.POST)
        DetailFieldVisibility.all_objects.filter(
            user=request.user,
            app_label=app_label,
            model_name=model_name,
            url_name=self.url_name,
        ).delete()

    def get_context_data(self, **kwargs):
        """Header/details fields, what is still available for each, and the reset flag."""
        request = self.request
        model = self.model
        url_name = self.url_name
        data = request.POST if request.method == "POST" else request.GET
        app_label, model_name = self._scope_names(data)
        base_excluded = {
            "id",
            "created_at",
            "updated_at",
            "history",
            "is_active",
            "additional_info",
            "created_by",
            "updated_by",
        }
        # The company field is only offered when "all companies" is enabled.
        if not request.session.get("show_all_companies", False):
            base_excluded.add("company")
        header_excluded = set(base_excluded)
        details_excluded = set(base_excluded)

        detail_view_class = HorillaDetailView._view_registry.get(model)

        allowed_field_names = None
        default_header = None
        default_details = None
        if detail_view_class and hasattr(
            detail_view_class, "get_available_fields_for_selector"
        ):
            result = detail_view_class.get_available_fields_for_selector(request, model)
            if result:
                default_header, default_details, allowed_field_names = result

        if detail_view_class:
            header_excluded.update(getattr(detail_view_class, "excluded_fields", []))
            pf = getattr(detail_view_class, "pipeline_field", None)
            if pf:
                pf_str = str(pf)
                header_excluded.add(pf_str)
                details_excluded.add(pf_str)
            details_url = getattr(detail_view_class, "details_section_url_name", None)
            if not details_url:
                details_url = request.GET.get("details_section_url") or None
            details_excluded_override = getattr(
                detail_view_class, "details_excluded_fields", None
            )
            if details_url:
                try:
                    resolved = resolve(reverse(details_url, kwargs={"pk": 1}))
                    section_view = getattr(resolved.func, "view_class", None)
                    if section_view:
                        view_inst = section_view()
                        view_inst.request = request
                        view_inst.model = model
                        details_excluded.update(
                            view_inst.get_excluded_fields()
                            if hasattr(view_inst, "get_excluded_fields")
                            else getattr(view_inst, "excluded_fields", [])
                        )
                except Exception:
                    details_excluded.update(header_excluded)
            elif details_excluded_override is not None:
                details_excluded.update(details_excluded_override)
            else:
                details_excluded.update(
                    getattr(detail_view_class, "excluded_fields", [])
                )

        if request.session.get("show_all_companies", False):
            header_excluded.discard("company")
            details_excluded.discard("company")

        all_model_fields = [
            [force_str(f.verbose_name or f.name.title()), f.name]
            for f in model._meta.get_fields()
            if isinstance(f, Field)
            and f.name not in ["history"]
            and f.name not in base_excluded
            and (allowed_field_names is None or f.name in allowed_field_names)
        ]

        field_names = [f[1] for f in all_model_fields]
        visible = filter_hidden_fields(request.user, model, field_names)
        all_model_fields = [f for f in all_model_fields if f[1] in visible]

        if default_header is None or default_details is None:
            default_header, default_details = _get_detail_field_defaults(model, request)

        visibility = DetailFieldVisibility.all_objects.filter(
            user=request.user,
            app_label=app_label,
            model_name=model_name,
            url_name=url_name,
        ).first()
        header_fields = (
            visibility.header_fields
            if visibility and visibility.header_fields
            else default_header
        )
        details_fields = (
            visibility.details_fields
            if visibility and visibility.details_fields
            else default_details
        )

        def resolve_verbose_names(fields_list):
            """Resolve verbose_name from model for current request language."""
            result = []
            for f in fields_list:
                fn = f[1] if isinstance(f, (list, tuple)) and len(f) >= 2 else f
                try:
                    mf = model._meta.get_field(str(fn))
                    result.append([mf.verbose_name, str(fn)])
                except Exception:
                    result.append(
                        [f[0] if isinstance(f, (list, tuple)) else str(fn), str(fn)]
                    )
            return result

        header_fields = resolve_verbose_names(header_fields)
        details_fields = resolve_verbose_names(details_fields)
        header_fields = [f for f in header_fields if f[1] not in header_excluded]
        details_fields = [f for f in details_fields if f[1] not in details_excluded]
        header_field_names_list = [f[1] for f in header_fields]
        details_field_names_list = [f[1] for f in details_fields]
        visible_header_names = filter_hidden_fields(
            request.user, model, header_field_names_list
        )
        visible_details_names = filter_hidden_fields(
            request.user, model, details_field_names_list
        )
        header_fields = [f for f in header_fields if f[1] in visible_header_names]
        details_fields = [f for f in details_fields if f[1] in visible_details_names]

        if allowed_field_names is not None:
            header_fields = [f for f in header_fields if f[1] in allowed_field_names]
            details_fields = [f for f in details_fields if f[1] in allowed_field_names]

        header_field_names = {f[1] for f in header_fields}
        details_field_names = {f[1] for f in details_fields}
        header_available = []
        details_available = []
        for _label, fn in all_model_fields:
            try:
                vn = model._meta.get_field(fn).verbose_name
                if fn not in header_field_names and fn not in header_excluded:
                    header_available.append([vn, fn])
                if fn not in details_field_names and fn not in details_excluded:
                    details_available.append([vn, fn])
            except Exception:
                pass

        has_custom = False
        if visibility and (visibility.header_fields or visibility.details_fields):

            def _field_names(fields):
                return [
                    f[1] if isinstance(f, (list, tuple)) and len(f) >= 2 else str(f)
                    for f in (fields or [])
                ]

            saved_header_names = _field_names(visibility.header_fields)
            saved_details_names = _field_names(visibility.details_fields)
            default_header_names = _field_names(default_header)
            default_details_names = _field_names(default_details)
            has_custom = (
                saved_header_names != default_header_names
                or saved_details_names != default_details_names
            )

        return {
            "app_label": app_label,
            "model_name": model_name,
            "url_name": url_name,
            "header_fields": header_fields,
            "header_available": header_available,
            "details_fields": details_fields,
            "details_available": details_available,
            "has_custom_visibility": has_custom,
        }

    def form_valid(self, form=None):
        """Save header and details field order in one request."""
        request = self.request
        model = self.model
        app_label, model_name = self._scope_names(request.POST)
        url_name = self.url_name
        header_field_names = request.POST.getlist("header_fields")
        details_field_names = request.POST.getlist("details_fields")
        if (
            len(header_field_names) < self.min_header_fields
            or len(details_field_names) < self.min_details_fields
        ):
            context = self.get_context_data()
            problems = []
            for label, names, minimum, shown, available in (
                (
                    _("Header"),
                    header_field_names,
                    self.min_header_fields,
                    "header_fields",
                    "header_available",
                ),
                (
                    _("Details"),
                    details_field_names,
                    self.min_details_fields,
                    "details_fields",
                    "details_available",
                ),
            ):
                required = min(minimum, len(context[shown]) + len(context[available]))
                if len(names) < required:
                    problems.append(
                        _("%(section)s needs at least %(count)d fields.")
                        % {"section": label, "count": required}
                    )
            if problems:
                return self._empty_selection_response(" ".join(map(str, problems)))
        header_field_names = filter_hidden_fields(
            request.user, model, header_field_names
        )
        details_field_names = filter_hidden_fields(
            request.user, model, details_field_names
        )
        all_model_fields = {
            f.name: force_str(f.verbose_name or f.name.title())
            for f in model._meta.get_fields()
            if isinstance(f, Field) and f.name not in ["history"]
        }
        header_fields = [
            [all_model_fields.get(fn, fn.replace("_", " ").title()), fn]
            for fn in header_field_names
        ]
        details_fields = [
            [all_model_fields.get(fn, fn.replace("_", " ").title()), fn]
            for fn in details_field_names
        ]
        default_header, default_details = _get_detail_field_defaults(model, request)
        visibility, _created = DetailFieldVisibility.all_objects.get_or_create(
            user=request.user,
            app_label=app_label,
            model_name=model_name,
            url_name=url_name,
            defaults={
                "header_fields": default_header,
                "details_fields": default_details,
            },
        )
        visibility.header_fields = _ensure_json_serializable(header_fields)
        visibility.details_fields = _ensure_json_serializable(details_fields)
        visibility.save()
        return self._saved_response()


class SplitColumnSelectorView(FieldSelectorView):
    """Add/remove/reorder the fields shown in the split view's detail panel."""

    visibility_model = SplitViewFieldVisibility
    fields_attr = "details_fields"
    selector_url_name = "generics:split_column_selector"
    modal_title = _("Split View Fields")
    min_visible = 5


class KanbanCardFieldSelectorView(FieldSelectorView):
    """Add/remove/reorder the fields shown on the kanban cards."""

    # Card fields live on the user's KanbanPreference row, next to the group field.
    visibility_model = KanbanPreference
    fields_attr = "card_fields"
    selector_url_name = "generics:kanban_card_field_selector"
    modal_title = _("Kanban Card Fields")
    # Card values are read straight off the record, which custom fields are not.
    include_custom_fields = False
    excluded_fields_attrs = ("exclude_kanban_card_fields", "exclude_columns")

    def _saved_queryset(self, request, model):
        # KanbanPreference stores the class name ("Lead"), not _meta.model_name.
        return KanbanPreference.all_objects.filter(
            user=request.user,
            app_label=model._meta.app_label,
            model_name=model.__name__,
        )

    def _card_key(self, model):
        """Name of the kanban view class the selection belongs to."""
        return self.view_key or getattr(
            self._excluded_fields_view_class(model), "__name__", ""
        )

    @staticmethod
    def _card_map(visibility):
        """``{view class name: [[verbose_name, field_name], ...]}`` on a row."""
        value = getattr(visibility, "card_fields", None)
        return dict(value) if isinstance(value, dict) else {}

    def _saved_fields(self, visibility, model):
        if not visibility:
            return []
        return self._card_map(visibility).get(self._card_key(model), [])

    def _save_selection(self, request, model, fields):
        """Set this view's card fields without touching the saved group field.

        ``KanbanPreference.save()`` replaces the row and validates the group
        field, so the row is updated directly (or created without a group field,
        which falls back to the view's default group).
        """
        fields = _ensure_json_serializable(fields)
        key = self._card_key(model)
        qs = self._saved_queryset(request, model)
        row = qs.first()
        if row is None:
            KanbanPreference.all_objects.bulk_create(
                [
                    KanbanPreference(
                        user=request.user,
                        app_label=model._meta.app_label,
                        model_name=model.__name__,
                        field_name="",
                        card_fields={key: fields},
                    )
                ]
            )
            return
        mapping = self._card_map(row)
        mapping[key] = fields
        qs.update(card_fields=mapping)

    def _reset_selection(self, request, model):
        qs = self._saved_queryset(request, model)
        row = qs.first()
        if row is None:
            return
        mapping = self._card_map(row)
        mapping.pop(self._card_key(model), None)
        if not mapping and not row.field_name:
            qs.delete()
        else:
            qs.update(card_fields=mapping)

    def _excluded_fields_view_class(self, model):
        """The kanban view (one tab of a tabbed page, say) being customised."""
        from ..kanban import HorillaKanbanView

        if self.view_key:
            pending = list(HorillaKanbanView.__subclasses__())
            while pending:
                view_class = pending.pop()
                if (
                    view_class.__name__ == self.view_key
                    and getattr(view_class, "model", None) is model
                ):
                    return view_class
                pending.extend(view_class.__subclasses__())
        return HorillaKanbanView._view_registry.get(model)

    def _view_columns(self, model):
        """The view's ``(label, field_name)`` columns, resolved as the view does.

        A view resolves its declared columns when it is created (a field name
        becomes the model's verbose name, and so on), so the same is done here
        instead of reading the raw declarations.
        """
        view_class = self._excluded_fields_view_class(model)
        if view_class is None:
            return []
        try:
            columns = view_class().columns
        except Exception:  # a view that cannot be created without a request
            logger.debug("Could not resolve columns of %s", view_class, exc_info=True)
            columns = getattr(view_class, "columns", None)
        resolved = []
        for col in columns or []:
            if isinstance(col, (list, tuple)) and len(col) >= 2:
                resolved.append((col[0], col[1]))
            else:
                resolved.append((None, col))
        return resolved

    def _default_names(self, request, model, all_fields):
        """The view's own ``columns``, as when nothing has been saved."""
        available = {name for _label, name in all_fields}
        names = [
            name
            for _label, name in self._view_columns(model)
            if isinstance(name, str) and name in available
        ]
        return names or super()._default_names(request, model, all_fields)

    def _field_icon(self, model, field_name):
        return get_field_icon(model, field_name)

    def _selectable_fields(self, request, model):
        """Model fields plus the view's own computed columns (e.g. a full name).

        Those columns are not model fields but cards may use them as the header,
        so leaving them out would shift every other field up a slot.
        """
        fields = super()._selectable_fields(request, model)
        known = {name for _label, name in fields}
        computed = []
        for label, name in self._view_columns(model):
            if not isinstance(name, str) or name in known:
                continue
            try:
                # A concrete (real column) field here was excluded on purpose.
                # Virtual ones (e.g. a generic "related to") are only ever
                # offered through the view's columns.
                if model._meta.get_field(name).concrete:
                    continue
            except Exception:
                pass
            fields.append([force_str(label or name.replace("_", " ").title()), name])
            known.add(name)
            computed.append(fields[-1])
        # A computed column stands in for the model field it is built from
        # (e.g. "Start Date" for start_datetime), so the field is not offered
        # a second time under the same name.
        computed_names = {name for _label, name in computed}
        computed_labels = {label.lower() for label, _name in computed}
        return [
            f
            for f in fields
            if f[1] in computed_names or f[0].lower() not in computed_labels
        ]

    # A card needs a header and at least one more field.
    min_visible = 2
    min_visible_message = _("Select at least two fields: a header and one more field.")

    # Body fields (below the header and sub title) a card may show.
    max_body_fields = 5

    def _max_visible(self, model):
        return len(self._slot_labels(model)) + self.max_body_fields

    def _slot_labels(self, model):
        """A card has a header and, when the view enables it, a sub title."""
        view_class = self._excluded_fields_view_class(model)
        if getattr(view_class, "show_subtitle", True):
            return [_("Header"), _("Sub Title")]
        return [_("Header")]
