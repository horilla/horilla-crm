"""
Scheduled-export engine: the column picker context, the file builder and the
extension seam for extra columns.

``ScheduleExportProvider`` is the seam apps extend with ``_inherit_view`` (for
example Custom Fields adds ``cf_*`` columns). The schedule modal and the Celery
task build their columns and files through it, so there is no view method to
override. The generic export helpers (``get_export_queryset``, ``iter_export_rows``,
``stream_export_to_*``) stay in ``horilla.contrib.core.views.export_data``.
"""

# Standard library imports
import logging

# First party imports (Horilla)
from horilla.contrib.core.views.export_data import (
    get_export_queryset,
    get_model_by_name,
    is_exportable_field,
    iter_export_rows,
    stream_export_to_csv,
    stream_export_to_pdf,
    stream_export_to_xlsx,
)
from horilla.views.generic import View

logger = logging.getLogger(__name__)


class ScheduleExportProvider(View):
    """
    Extension seam for non-model columns in scheduled exports.

    Scheduled exports are built by plain functions (the schedule modal's
    column picker and the Celery task), so there is no view method for an
    extension to override. Apps add extra columns (custom fields, for
    instance) with an ``_inherit_view`` extension overriding these methods,
    resolved through :func:`get_schedule_export_provider` - the same
    late-binding pattern as ``ExtraFieldsProvider``. The defaults mean
    "nothing extra". Never dispatched via ``as_view()``.
    """

    def get_extra_fields(self, model):
        """Return extra ``(label, name)`` columns offered for ``model``."""
        return []

    def export_model_data(
        self, model, export_format, user=None, queryset=None, selected_fields=None
    ):
        """Export ``model``; extensions may add their extra columns."""
        return export_model_data(
            model,
            export_format,
            user=user,
            queryset=queryset,
            selected_fields=selected_fields,
        )


def get_schedule_export_provider():
    """Return a ScheduleExportProvider with ``_inherit_view`` extensions applied."""
    from horilla.extension.view.resolve import resolve_view_class

    return resolve_view_class(ScheduleExportProvider)()


def build_schedule_modules_context(module_names, saved_fields):
    """
    Build the per-module column-picker context for the schedule modal.

    `saved_fields` maps model name -> list of previously selected field
    names; an empty/missing entry means "all fields checked" (matches
    ExportSchedule.fields' "no entry = export everything" semantics).
    """
    schedule_modules = []
    for name in module_names:
        model = get_model_by_name(name)
        if not model:
            continue
        fields = [field for field in model._meta.fields if is_exportable_field(field)]
        selected = saved_fields.get(name) or []
        field_context = [
            {
                "name": field.name,
                "label": str(field.verbose_name),
                "checked": not selected or field.name in selected,
            }
            for field in fields
        ]
        for label, extra_name in get_schedule_export_provider().get_extra_fields(model):
            field_context.append(
                {
                    "name": extra_name,
                    "label": str(label),
                    "checked": not selected or extra_name in selected,
                }
            )
        schedule_modules.append(
            {
                "name": name,
                "label": model._meta.verbose_name,
                "fields": field_context,
                "all_checked": all(f["checked"] for f in field_context),
            }
        )
    return schedule_modules


def generate_export_files(module_names, export_format, user=None, fields_by_model=None):
    """
    Generate export files for the specified modules.
    Returns a list of tuples: (filename, file_data).
    user: optional; when set, choice/date/datetime fields use display values and user format/timezone.
    fields_by_model: optional {model_name: [field_name, ...]}; missing/empty
        entries export all exportable fields for that model.
    """
    export_files = []
    fields_by_model = fields_by_model or {}

    for model_name in module_names:
        try:
            model = get_model_by_name(model_name)
            if not model:
                logger.warning("Model %s not found", model_name)
                continue

            queryset = None
            if user is not None:
                queryset = get_export_queryset(user, model)
                if queryset is None:
                    logger.warning(
                        "Skipping model %s: user %s lacks export permission",
                        model_name,
                        user.email,
                    )
                    continue

            filename, data = get_schedule_export_provider().export_model_data(
                model,
                export_format,
                user=user,
                queryset=queryset,
                selected_fields=fields_by_model.get(model_name),
            )
            if filename and data:
                export_files.append((filename, data))
        except Exception as e:
            logger.error("Error exporting model %s: %s", model_name, e)
            continue

    return export_files


def export_model_data(
    model, export_format, user=None, queryset=None, selected_fields=None
):
    """
    Export data of a given model in the selected format.
    Returns tuple of (filename, BytesIO buffer).
    user: optional; when set, choice/date/datetime use display values and user format/timezone.
    queryset: optional; defaults to all rows when not provided (e.g. no user context).
    selected_fields: optional list of field names; defaults to all exportable
        fields when not provided/empty.
    """
    queryset = model.objects.all() if queryset is None else queryset
    fields = [field for field in model._meta.fields if is_exportable_field(field)]
    if selected_fields:
        fields = [field for field in fields if field.name in selected_fields]

    field_data = [(str(field.verbose_name), field.name, field) for field in fields]
    column_headers = [fd[0] for fd in field_data]
    row_iter = iter_export_rows(queryset, field_data, user)

    if export_format == "csv":
        filename = f"{model.__name__}_export.csv"
        return stream_export_to_csv(model, column_headers, row_iter, filename)
    if export_format == "xlsx":
        filename = f"{model.__name__}_export.xlsx"
        return stream_export_to_xlsx(model, column_headers, row_iter, filename)
    if export_format == "pdf":
        filename = f"{model.__name__}_export.pdf"
        document_title = f"Exported {model._meta.verbose_name_plural}"
        return stream_export_to_pdf(
            model, column_headers, row_iter, filename, document_title
        )

    return None, None


def get_content_type(export_format):
    """Get content type based on export format."""
    content_types = {
        "csv": "text/csv",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "pdf": "application/pdf",
    }
    return content_types.get(export_format, "application/octet-stream")
