"""
Views for scheduled exports.

Lets a user schedule recurring exports that are emailed through an outgoing
mail server: the schedule modal, create/update, list, detail and delete views.
The export engine itself (column picking, file generation) stays in
``horilla.contrib.core``.
"""

# Standard library imports
import logging
from datetime import datetime

# Third-party imports (Django)
from django.contrib import messages

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.generics.views import (
    HorillaListView,
    HorillaModalDetailView,
    HorillaSingleDeleteView,
)
from horilla.contrib.utils.middlewares import get_active_company
from horilla.core.exceptions import ValidationError
from horilla.shortcuts import render
from horilla.utils import timezone
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required_or_denied,
)
from horilla.utils.functional import cached_property
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import View
from horilla.web import HttpResponse, ScriptResponse

# Local imports
from ..export_schedule_provider import build_schedule_modules_context
from ..export_schedule_utils import build_mail_server_context
from ..models import ExportSchedule, HorillaMailConfiguration

logger = logging.getLogger(__name__)


def get_schedule_form_options():
    """Weekday, day-of-month and month choices shared by the schedule modal views."""
    return {
        "weekdays": [
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ],
        "days_in_month": list(range(1, 32)),
        "months": [
            (1, _("January")),
            (2, _("February")),
            (3, _("March")),
            (4, _("April")),
            (5, _("May")),
            (6, _("June")),
            (7, _("July")),
            (8, _("August")),
            (9, _("September")),
            (10, _("October")),
            (11, _("November")),
            (12, _("December")),
        ],
    }


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied("core.can_view_horilla_export"),
    name="dispatch",
)
class ExportScheduleModalView(LoginRequiredMixin, View):
    """
    Modal view for displaying a scheduled export form.

    Editing a schedule opens it by id (GET). A new schedule is opened from the
    Export page with POST: the selected modules, format and columns travel in the
    request body, because the column list is far too long for a URL.
    """

    def get(self, request):
        """Open the modal for a schedule (``?id=``), or for a new one from GET parameters."""
        return self.render_modal(request, request.GET, request.GET.get("id"))

    def post(self, request):
        """Open the modal for a new schedule from the Export page's selection."""
        return self.render_modal(request, request.POST)

    def render_modal(self, request, data, schedule_id=None):
        """
        Render the schedule modal.

        ``data`` holds the Export page's selection (``module``, ``export_format``,
        ``expo_<Model>_field``) for a new schedule; ``schedule_id`` opens a saved one.
        """
        schedule = None
        if schedule_id:
            try:
                schedule = ExportSchedule.objects.get(pk=schedule_id, user=request.user)
                modules = schedule.modules
                export_format = schedule.export_format
                selected_frequency_option = schedule.frequency
                start_date = (
                    schedule.start_date.strftime("%Y-%m-%d")
                    if schedule.start_date
                    else ""
                )
                end_date = (
                    schedule.end_date.strftime("%Y-%m-%d") if schedule.end_date else ""
                )
                form_data = {
                    "weekday": schedule.weekday,
                    "day_of_month": schedule.day_of_month,
                    "yearly_day_of_month": schedule.yearly_day_of_month,
                    "yearly_month": schedule.yearly_month,
                    "start_date": start_date,
                    "end_date": end_date,
                }
                saved_fields = schedule.fields or {}
            except ExportSchedule.DoesNotExist:
                messages.error(request, _("Schedule not found."))
                return ScriptResponse(
                    close=True, extra="$('#reloadScheduleListButton').click();"
                )
        else:
            modules = data.getlist("module")
            if not modules:
                messages.error(
                    request, _("Please select at least one module before scheduling.")
                )
                return ScriptResponse(reload=True, msgs=True, close=True)

            export_format = data.get("export_format", "xlsx")
            selected_frequency_option = data.get("frequency", "daily")
            form_data = {}
            saved_fields = {
                name: data.getlist(f"expo_{name}_field") for name in modules
            }

        company = schedule.company if schedule else get_active_company(request)
        mail_context = build_mail_server_context(
            company, saved_server=schedule.mail_server if schedule else None
        )
        if not mail_context["mail_servers"]:
            # Scheduled exports are emailed, so there is nothing to schedule
            # until an outgoing mail server exists.
            return render(request, "export_schedule/schedule_mail_config_popup.html")

        schedule_modules = build_schedule_modules_context(modules, saved_fields)

        context = {
            **mail_context,
            "selected_modules": modules,
            "schedule_modules": schedule_modules,
            "schedule": schedule,
            "schedule_id": schedule_id,
            "selected_format": export_format,
            "selected_frequency_option": selected_frequency_option,
            "form_data": form_data,
            **get_schedule_form_options(),
        }
        return render(request, "export_schedule/schedule_modal.html", context)


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied("core.can_view_horilla_export"),
    name="dispatch",
)
class ExportScheduleCreateView(LoginRequiredMixin, View):
    """
    Handles creation and updating of scheduled exports.

    Validates the submitted schedule form, applies frequency rules,
    and saves or updates the ExportSchedule instance.
    """

    def post(self, request):
        """
        ExportScheduleCreateView post request method
        """
        field_errors = {}
        non_field_error = None
        existing = None
        company = get_active_company(request)

        try:
            schedule_id = request.POST.get("schedule_id")
            if schedule_id:
                existing = ExportSchedule.objects.get(pk=schedule_id, user=request.user)
                company = existing.company

            modules = request.POST.getlist("module")
            fields = {
                name: request.POST.getlist(f"expo_{name}_field") for name in modules
            }
            export_format = request.POST["export_format"]
            frequency = request.POST["frequency"]

            day_of_month = None
            weekday = None
            yearly_day_of_month = None
            yearly_month = None

            if frequency == "weekly":
                weekday = request.POST.get("weekday")
            elif frequency == "monthly":
                day_of_month = request.POST.get("day_of_month")
            elif frequency == "yearly":
                yearly_day_of_month = request.POST.get("yearly_day_of_month")
                yearly_month = request.POST.get("yearly_month")

            start_date = request.POST.get("start_date")
            end_date = request.POST.get("end_date") or None

            # Validate start_date
            if not start_date:
                field_errors["start_date"] = _("Start date is required.")
            else:
                try:
                    start_date_obj = datetime.strptime(start_date, "%Y-%m-%d").date()

                    today = timezone.now().date()
                    if start_date_obj < today:
                        field_errors["start_date"] = _(
                            "Start date cannot be in the past."
                        )
                except ValueError:
                    field_errors["start_date"] = _("Invalid date format.")

            # Validate end_date if provided
            if end_date:
                try:
                    end_date_obj = datetime.strptime(end_date, "%Y-%m-%d").date()
                    if start_date and not field_errors.get("start_date"):
                        if end_date_obj < start_date_obj:
                            field_errors["end_date"] = _(
                                "End date must be after start date."
                            )
                except ValueError:
                    field_errors["end_date"] = _("Invalid date format.")

            # Validate frequency-specific fields
            if frequency == "yearly":
                if not yearly_day_of_month or not yearly_month:
                    non_field_error = _(
                        "Day of month and month are required for yearly schedule."
                    )
                    raise ValueError(non_field_error)

            if frequency == "weekly" and not weekday:
                field_errors["weekday"] = _(
                    "Day of week is required for weekly schedule."
                )

            if frequency == "monthly" and not day_of_month:
                field_errors["day_of_month"] = _(
                    "Day of month is required for monthly schedule."
                )

            # Mail server: required, and it must be able to send for this company.
            mail_server = None
            posted_mail_server = request.POST.get("mail_server", "")
            if posted_mail_server.isdigit():
                # Not limited to this company's servers: clean() reports a
                # server that cannot be used as "invalid", not as "missing".
                mail_server = HorillaMailConfiguration.all_objects.filter(
                    pk=posted_mail_server
                ).first()
            try:
                ExportSchedule(company=company, mail_server=mail_server).clean()
            except ValidationError as exc:
                field_errors["mail_server"] = exc.message_dict["mail_server"][0]

            if field_errors:
                raise ValueError("Validation failed")

            if existing:
                schedule = existing
                schedule.modules = modules
                schedule.fields = fields
                schedule.export_format = export_format
                schedule.frequency = frequency
                schedule.day_of_month = day_of_month
                schedule.weekday = weekday
                schedule.yearly_day_of_month = yearly_day_of_month
                schedule.yearly_month = yearly_month
                schedule.start_date = start_date
                schedule.end_date = end_date
                schedule.mail_server = mail_server
                # A saved edit gets a fresh attempt, even if it failed today.
                schedule.last_attempt = None
                schedule.updated_by = request.user
                schedule.save()

                success_message = _("Scheduled export updated successfully.")
            else:
                schedule = ExportSchedule(
                    user=request.user,
                    modules=modules,
                    fields=fields,
                    export_format=export_format,
                    frequency=frequency,
                    day_of_month=day_of_month,
                    weekday=weekday,
                    yearly_day_of_month=yearly_day_of_month,
                    yearly_month=yearly_month,
                    start_date=start_date,
                    end_date=end_date,
                    mail_server=mail_server,
                    created_by=request.user,
                    updated_by=request.user,
                    company=company,
                )
                schedule.save()

                success_message = _("Scheduled export created successfully.")

            messages.success(request, success_message)
            return HttpResponse(
                """
                                <script>
                                    closeModal();
                                    setTimeout(function() {
                                        $('#reloadScheduleListButton').click();
                                        $('#reloadButton').click();
                                        $('#reloadMessagesButton').click();
                                    }, 200);
                                </script>
                                """
            )

        except Exception as e:
            if not field_errors and not non_field_error:
                non_field_error = str(e).strip("[]'")

            posted_modules = request.POST.getlist("module")
            posted_fields = {
                name: request.POST.getlist(f"expo_{name}_field")
                for name in posted_modules
            }
            mail_context = build_mail_server_context(
                company,
                saved_server=existing.mail_server if existing else None,
                posted_id=request.POST.get("mail_server"),
            )
            if not mail_context["mail_servers"]:
                return render(
                    request, "export_schedule/schedule_mail_config_popup.html"
                )
            context = {
                **mail_context,
                "schedule": existing,
                "schedule_id": existing.pk if existing else None,
                "selected_modules": posted_modules,
                "schedule_modules": build_schedule_modules_context(
                    posted_modules, posted_fields
                ),
                "selected_format": request.POST.get("export_format", "xlsx"),
                "selected_frequency_option": request.POST.get("frequency", "daily"),
                "field_errors": field_errors,
                "non_field_error": non_field_error,
                **get_schedule_form_options(),
                "form_data": {
                    "weekday": request.POST.get("weekday"),
                    "day_of_month": request.POST.get("day_of_month"),
                    "yearly_day_of_month": request.POST.get("yearly_day_of_month"),
                    "yearly_month": request.POST.get("yearly_month"),
                    "start_date": request.POST.get("start_date"),
                    "end_date": request.POST.get("end_date"),
                },
            }
            return render(request, "export_schedule/schedule_modal.html", context)


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied("core.can_view_horilla_export"),
    name="dispatch",
)
class ScheduleExportListView(LoginRequiredMixin, HorillaListView):
    """
    List view for displaying all scheduled exports for the logged-in user.

    Columns include modules, export format, frequency, schedule details,
    and last executed timestamp.
    """

    model = ExportSchedule
    view_id = "Schedule_Export_List"
    table_width = False
    bulk_select_option = False
    list_column_visibility = False
    enable_sorting = False
    no_record_section = False
    store_ordered_ids = True

    columns = [
        ("modules", "module_names_display"),
        "export_format",
        "frequency",
        (_("Schedule Details"), "frequency_display"),
        (_("Mail Server"), "mail_server_display"),
        ("last_run", "last_executed"),
        (_("Last Status"), "last_status_display"),
    ]

    @cached_property
    def col_attrs(self):
        """
        Add HTMX attributes to the "Modules" column for opening the detail modal on click.
        """
        query_string = self.request.session.get(self.ordered_ids_key, [])
        attrs = {
            "hx-get": f"{{get_detail_url}}?instance_ids={query_string}",
            "hx-target": "#detailModalBox",
            "hx-swap": "innerHTML",
            "hx-push-url": "false",
            "hx-on:click": "openDetailModal();",
            "style": "cursor:pointer",
            "class": "hover:text-primary-600",
        }
        return [{"module_names_display": {**attrs}}]

    actions = [
        {
            "action": "Edit",
            "src": "assets/icons/edit.svg",
            "img_class": "w-4 h-4",
            "attrs": """
                    hx-get="{get_edit_url}?id={id}"
                    hx-target="#modalBox"
                    hx-swap="innerHTML"
                    onclick="openModal()"
                    """,
        },
        {
            "action": "Delete",
            "src": "assets/icons/a4.svg",
            "img_class": "w-4 h-4",
            "attrs": """
                    hx-post="{get_delete_url}"
                    hx-target="#deleteModeBox"
                    hx-swap="innerHTML"
                    hx-trigger="click"
                    hx-vals='{{"check_dependencies": "true"}}'
                    onclick="openDeleteModeModal()"
                """,
        },
    ]


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied("core.can_view_horilla_export", modal=True),
    name="dispatch",
)
class ScheduleExportDeleteView(LoginRequiredMixin, HorillaSingleDeleteView):
    """
    Handles deletion of a scheduled export.

    Triggers frontend refresh actions to reload the schedule list and messages.
    """

    model = ExportSchedule

    def get_post_delete_response(self):
        return ScriptResponse(
            extra="$('#reloadScheduleListButton').click();closeDetailModal();",
            reload=True,
            msgs=True,
            close=True,
        )


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied("core.can_view_horilla_export"),
    name="dispatch",
)
class ScheduleExportDetailView(LoginRequiredMixin, HorillaModalDetailView):
    """
    Detail view for a scheduled export.
    """

    model = ExportSchedule
    title = _("Scheduled Export Details")

    header = {
        "title": "module_names_display",
        "subtitle": "frequency_display",
        "avatar": "",
    }

    body = []

    def get_queryset(self):
        queryset = ExportSchedule.all_objects.filter(user=self.request.user)
        instance_ids = self.request.session.get(self.ordered_ids_key, [])
        if instance_ids:
            queryset = queryset.filter(pk__in=instance_ids)
        return queryset

    def get_body_fields(self):
        from horilla.core.exceptions import FieldDoesNotExist

        instance = self.instance or self.object
        fields = [("modules", "module_names_display"), "export_format", "frequency"]

        if instance.frequency == "weekly":
            fields.append("weekday")
        elif instance.frequency == "monthly":
            fields.append("day_of_month")
        elif instance.frequency == "yearly":
            fields += ["yearly_month", "yearly_day_of_month"]

        fields += ["start_date", "end_date"]
        fields.append((_("Mail Server"), "mail_server_display"))
        fields.append((_("Last Executed On"), "last_executed"))
        fields.append((_("Last Status"), "last_status_display"))
        if instance.last_status == "failed" and instance.last_error:
            fields.append("last_error")

        normalized = []
        blank = self.model()
        for entry in fields:
            if isinstance(entry, tuple):
                normalized.append(entry)
                continue
            try:
                label = blank._meta.get_field(entry).verbose_name
            except FieldDoesNotExist:
                label = entry.replace("_", " ").title()
            normalized.append((label, entry))
        return normalized

    actions = [
        {
            "action": "Delete",
            "src": "assets/icons/a4.svg",
            "img_class": "svg-themed w-3 h-3",
            "permission": "core.can_view_horilla_export",
            "attrs": """
                class="outline outline-1 outline-offset-[-1px] outline-primary-600 rounded-md hover:bg-primary-300 transition duration-300 text-primary-600 w-24 justify-center bg-[white] flex items-center gap-2 disabled:cursor-not-allowed cursor-pointer text-xs px-4 py-2"
                hx-post="{get_delete_url}"
                hx-target="#deleteModeBox"
                hx-swap="innerHTML"
                hx-trigger="click"
                hx-vals='{{"check_dependencies": "true"}}'
                onclick="openDeleteModeModal()"
            """,
        },
        {
            "action": "Edit",
            "src": "assets/icons/edit_white.svg",
            "img_class": "w-3 h-3 flex gap-4 filter brightness-0 invert",
            "permission": "core.can_view_horilla_export",
            "attrs": """
                class="w-24 justify-center px-4 py-2 bg-primary-600 text-white rounded-md text-xs flex items-center gap-2 hover:bg-primary-800 transition duration-300 disabled:cursor-not-allowed cursor-pointer"
                hx-get="{get_edit_url}?id={id}"
                hx-target="#modalBox"
                hx-swap="innerHTML"
                onclick="openModal();"
            """,
        },
    ]
