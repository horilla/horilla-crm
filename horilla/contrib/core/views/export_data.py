"""
This view handles the methods for export view
"""

import csv

# Standard library imports
import io
import logging
import zipfile
from datetime import date, datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from django.contrib import messages

# Third-party imports (Django)
from django.db.models.fields.related import ManyToManyField

# Third-party imports
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from horilla.apps import apps

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.core.utils import get_allowed_user_ids
from horilla.db.models import ForeignKey, Q
from horilla.registry.feature import FEATURE_REGISTRY
from horilla.utils import timezone
from horilla.utils.text import slugify
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import TemplateView
from horilla.web import HttpResponse

# Local imports
from ..utils import sanitize_export_value

logger = logging.getLogger(__name__)


def is_exportable_field(field):
    """
    Return True unless `field` is genuinely non-editable data (e.g. internal
    bookkeeping flags like Lead.is_convert/message_id).

    Auto-managed timestamp fields (auto_now/auto_now_add, e.g. created_at/
    updated_at) are implicitly marked editable=False by Django but are
    meaningful audit data users expect to see in exports, so they're
    included despite failing the editable check.
    """
    return (
        field.editable
        or getattr(field, "auto_now", False)
        or getattr(field, "auto_now_add", False)
    )


def get_export_queryset(user, model):
    """
    Return the queryset this user may export for `model`, or None if the
    user has neither `export_<model>` nor `export_own_<model>`.

    Mirrors `_check_record_permission` in generics/views/details.py, but
    resolves to a queryset (export operates on all matching records, not a
    single object already loaded from a view).
    """
    app_label = model._meta.app_label
    model_name = model._meta.model_name

    if user.is_superuser or user.has_perm(f"{app_label}.export_{model_name}"):
        return model.objects.all()

    if user.has_perm(f"{app_label}.export_own_{model_name}"):
        owner_fields = getattr(model, "OWNER_FIELDS", [])
        if not owner_fields:
            return model.objects.none()
        allowed_ids = get_allowed_user_ids(user)
        query = Q()
        for field in owner_fields:
            query |= Q(**{f"{field}__in": allowed_ids})
        return model.objects.filter(query)

    return None


def get_model_by_name(model_name):
    """Return the Django model class corresponding to the given class name."""
    for model in apps.get_models():
        if model.__name__ == model_name:
            return model
    return None


class ExportView(LoginRequiredMixin, TemplateView):
    """
    Template view for export page
    """

    template_name = "export/export_view.html"

    def get_context_data(self, **kwargs):
        """
        Provide context for export view, including modules,
        selected modules, export format, and scheduled exports.
        """
        context = super().get_context_data(**kwargs)
        context["modules"] = self.get_available_models()

        context["selected_modules"] = self.request.GET.getlist(
            "module"
        ) or self.request.POST.getlist("module")
        context["export_format"] = self.request.GET.get(
            "export_format"
        ) or self.request.POST.get("export_format", "xlsx")
        return context

    def get_available_models(self):
        """Return registered export models the user has export permission for."""
        models = []
        try:
            export_models = FEATURE_REGISTRY.get("export_models", [])
            for model in export_models:
                if get_export_queryset(self.request.user, model) is not None:
                    fields = [
                        field
                        for field in model._meta.fields
                        if is_exportable_field(field)
                    ]
                    models.append(
                        {
                            "name": model.__name__,
                            "label": model._meta.verbose_name,
                            "app_label": model._meta.app_label,
                            "module": model.__module__,
                            "fields": [
                                {"name": field.name, "label": str(field.verbose_name)}
                                for field in fields
                            ],
                        }
                    )
        except Exception as e:
            logger.error(e)

        return models

    def post(self, request, *args, **kwargs):
        """
        Handle export requests for selected models.

        Supports CSV, XLSX, and PDF formats.
        If multiple models are selected, bundles them into a ZIP archive.
        """
        selected_models = request.POST.getlist("module")
        export_format = request.POST.get("export_format")

        if not selected_models or not export_format:
            messages.error(
                request, _("Please select at least one model and export format.")
            )
            return self.render_to_response(self.get_context_data())

        for model_name in selected_models:
            if f"expo_{model_name}_field" in request.POST and not request.POST.getlist(
                f"expo_{model_name}_field"
            ):
                model = self.get_model_by_name(model_name)
                label = model._meta.verbose_name if model else model_name
                messages.error(
                    request,
                    _("Please select at least one column for %(module)s.")
                    % {"module": label},
                )
                return self.render_to_response(self.get_context_data())

        if len(selected_models) == 1:
            model_name = selected_models[0]
            model = self.get_model_by_name(model_name)

            if not model:
                messages.error(request, _("Selected module not found."))
                return self.render_to_response(self.get_context_data())

            queryset = get_export_queryset(request.user, model)
            if queryset is None:
                messages.error(
                    request, _("You do not have permission to export this module.")
                )
                return self.render_to_response(self.get_context_data())

            selected_fields = request.POST.getlist(f"expo_{model_name}_field")
            filename, data = self.export_model_data(
                model, export_format, queryset, selected_fields
            )

            if not filename or not data:
                messages.error(request, _("Export failed. Please try again."))
                return self.render_to_response(self.get_context_data())

            messages.success(request, _("Export completed successfully."))

            response = HttpResponse(
                data.getvalue(), content_type=self.get_content_type(export_format)
            )
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
            return response

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for model_name in selected_models:
                model = self.get_model_by_name(model_name)
                if not model:
                    continue

                queryset = get_export_queryset(request.user, model)
                if queryset is None:
                    logger.warning(
                        "Skipping model %s: user %s lacks export permission",
                        model_name,
                        request.user.email,
                    )
                    continue

                selected_fields = request.POST.getlist(f"expo_{model_name}_field")
                filename, data = self.export_model_data(
                    model, export_format, queryset, selected_fields
                )
                zip_file.writestr(filename, data.getvalue())

        messages.success(request, _("Export completed successfully."))

        zip_buffer.seek(0)
        response = HttpResponse(
            zip_buffer,
            content_type="application/zip",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="export_{export_format}.zip"'
        )
        return response

    def get_content_type(self, export_format):
        """Return the appropriate MIME type for the given export format."""
        content_types = {
            "csv": "text/csv",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "pdf": "application/pdf",
        }
        return content_types.get(export_format, "application/octet-stream")

    def get_model_by_name(self, model_name):
        """Return the Django model class corresponding to the given class name."""
        return get_model_by_name(model_name)

    def get_export_filename(self, model, export_format):
        """
        Generate a timestamped, safe filename for exporting a Horilla model.
        """

        tz_str = getattr(self.request.user, "time_zone", None)
        user_tz = ZoneInfo(tz_str) if tz_str else ZoneInfo("UTC")
        dt_format = (
            getattr(self.request.user, "date_time_format", None) or "%Y-%m-%d %H:%M:%S"
        )
        now = timezone.now().astimezone(user_tz)

        # filenames cannot safely contain :
        timestamp = now.strftime(dt_format)
        safe_name = slugify(model._meta.verbose_name_plural)
        return f"{safe_name}_export_{timestamp}.{export_format}"

    def export_model_data(
        self, model, export_format, queryset=None, selected_fields=None
    ):
        """Export data of a given model in the selected format"""
        queryset = model.objects.all() if queryset is None else queryset
        fields = [field for field in model._meta.fields if is_exportable_field(field)]
        if selected_fields:
            fields = [field for field in fields if field.name in selected_fields]
        user = getattr(self.request, "user", None)

        field_data = [(str(field.verbose_name), field.name, field) for field in fields]
        column_headers = [fd[0] for fd in field_data]
        document_title = f"Exported {model._meta.verbose_name_plural}"

        if export_format == "csv":
            filename = self.get_export_filename(model, "csv")
            return stream_export_to_csv(
                model,
                column_headers,
                iter_export_rows(queryset, field_data, user),
                filename,
            )

        if export_format == "xlsx":
            filename = self.get_export_filename(model, "xlsx")
            return stream_export_to_xlsx(
                model,
                column_headers,
                iter_export_rows(queryset, field_data, user),
                filename,
            )

        if export_format == "pdf":
            filename = self.get_export_filename(model, "pdf")
            return stream_export_to_pdf(
                model,
                column_headers,
                iter_export_rows(queryset, field_data, user),
                filename,
                document_title,
            )

        return None, None


def get_export_cell_value(obj, field_name, field, user):
    """
    Get cell value for export: display labels for choices/CountryField,
    user-formatted date/datetime, and proper handling for FK/M2M.
    Shared by ExportView and scheduled export tasks.
    """
    try:
        # Prefer display value for choice fields and CountryField
        display_method_name = f"get_{field_name}_display"
        if hasattr(obj, display_method_name):
            display_method = getattr(obj, display_method_name)
            if callable(display_method):
                value = display_method()
            else:
                value = getattr(obj, field_name, "")
        else:
            value = getattr(obj, field_name, "")
        if isinstance(field, ForeignKey):
            value = str(value) if value else ""
        elif isinstance(field, ManyToManyField):
            value = ", ".join(str(item) for item in value.all()) if value else ""
        # Format date/datetime with user's chosen format and timezone
        if user and value is not None:
            if isinstance(value, datetime):
                if getattr(user, "time_zone", None):
                    try:
                        user_tz = ZoneInfo(user.time_zone)
                        if timezone.is_naive(value):
                            value = timezone.make_aware(
                                value, timezone.get_default_timezone()
                            )
                        value = value.astimezone(user_tz)
                    except Exception:
                        pass
                fmt = getattr(user, "date_time_format", None) or "%Y-%m-%d %H:%M:%S"
                try:
                    value = value.strftime(fmt)
                except Exception:
                    value = value.strftime("%Y-%m-%d %H:%M:%S")
            elif isinstance(value, date) and not isinstance(value, datetime):
                fmt = getattr(user, "date_format", None) or "%Y-%m-%d"
                try:
                    value = value.strftime(fmt)
                except Exception:
                    value = value.strftime("%Y-%m-%d")
        value_str = str(value) if value is not None else ""
        return sanitize_export_value(value_str)
    except Exception as e:
        logger.error("Error retrieving field %s: %s", field_name, str(e))
        return ""


def iter_export_rows(queryset, field_data, user):
    """
    Yield one export row (list of cell values) at a time.

    Consumes `queryset` via `.iterator()` so the DB driver streams rows
    instead of Django caching the full result set, and never materialises
    more than one row in memory at a time.
    """
    for obj in queryset.iterator(chunk_size=2000):
        yield [
            get_export_cell_value(obj, field_name, field, user)
            for _verbose_name, field_name, field in field_data
        ]


def stream_export_to_csv(model, column_headers, row_iter, filename):
    """Write export rows to CSV in a single forward pass over `row_iter`."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(column_headers)
    for row in row_iter:
        writer.writerow(row)
    buffer.seek(0)
    return filename, io.BytesIO(buffer.getvalue().encode("utf-8"))


def stream_export_to_xlsx(model, column_headers, row_iter, filename):
    """
    Write export rows to XLSX in a single forward pass over `row_iter`,
    using openpyxl's write-only mode so rows are streamed to disk instead
    of being kept as in-memory cell objects.
    """
    from openpyxl.cell import WriteOnlyCell

    wb = Workbook(write_only=True)
    ws = wb.create_sheet()

    # Column widths must be set before the first append() in write-only mode.
    for idx in range(1, len(column_headers) + 1):
        ws.column_dimensions[get_column_letter(idx)].width = 25

    header_font = Font(bold=True)
    header_alignment = Alignment(horizontal="center")
    header_fill = PatternFill(
        start_color="eafb5b", end_color="eafb5b", fill_type="solid"
    )
    header_cells = []
    for header in column_headers:
        cell = WriteOnlyCell(ws, value=str(header))
        cell.font = header_font
        cell.alignment = header_alignment
        cell.fill = header_fill
        header_cells.append(cell)
    ws.append(header_cells)

    for row in row_iter:
        ws.append([str(cell) if cell is not None else "" for cell in row])

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return filename, buffer


def stream_export_to_pdf(model, column_headers, row_iter, filename, document_title):
    """
    Write export rows to PDF in a single forward pass over `row_iter`,
    buffering only one page's worth of rows (`max_rows_per_page`) at a time.

    Pages are grouped by row-batch first, then by column-chunk within that
    batch (e.g. for >6 columns: page 1 = cols 1-6/rows 1-7, page 2 = cols
    7-12/rows 1-7, page 3 = cols 1-6/rows 8-14, ...).
    """
    from reportlab.lib import colors

    buffer = BytesIO()
    page_size = (letter[1], letter[0])
    width, height = page_size

    c = canvas.Canvas(buffer, pagesize=page_size)
    c.setTitle(document_title)

    title_font_size = 18
    header_font_size = 12
    data_font_size = 10

    start_x = 50
    start_y = height - 100
    min_col_width = 120
    padding = 8
    max_rows_per_page = 7
    max_cols_per_page = 6
    extra_row_spacing = 10

    def wrap_text(text, max_chars):
        text = str(text) if text is not None else ""
        if len(text) <= max_chars:
            return [text] if text else [""]
        words = text.split()
        lines = []
        current_line = ""
        for word in words:
            if len(current_line) + len(word) + 1 <= max_chars:
                current_line += word + " "
            else:
                lines.append(current_line.strip())
                current_line = word + " "
        if current_line:
            lines.append(current_line.strip())
        return lines if lines else [""]

    column_chunks = [
        column_headers[i : i + max_cols_per_page]
        for i in range(0, len(column_headers), max_cols_per_page)
    ]

    def render_page(chunk_idx, chunk_headers, page_rows):
        total_table_width = min(len(chunk_headers) * min_col_width, width - 100)
        col_width = total_table_width / len(chunk_headers) if chunk_headers else 100
        max_chars_per_line = int(col_width // (header_font_size * 0.5))

        c.setFont("Helvetica-Bold", title_font_size)
        column_range = f"Columns {(chunk_idx * max_cols_per_page) + 1} to {min((chunk_idx + 1) * max_cols_per_page, len(column_headers))}"
        c.drawCentredString(
            width / 2, height - 50, f"{document_title} ({column_range})"
        )

        c.setFont("Helvetica-Bold", header_font_size)
        c.setFillColor(colors.black)
        header_y = start_y
        max_header_lines = 1
        for header in chunk_headers:
            wrapped_header = wrap_text(header, max_chars_per_line)
            max_header_lines = max(max_header_lines, len(wrapped_header))

        header_height = max_header_lines * (header_font_size + 2) + 15
        c.setFillColor(colors.lightgrey)
        c.rect(
            start_x,
            header_y - header_height + 5,
            total_table_width,
            header_height,
            fill=1,
            stroke=0,
        )

        c.setFont("Helvetica-Bold", header_font_size)
        c.setFillColor(colors.black)
        for i, header in enumerate(chunk_headers):
            x = start_x + i * col_width + padding
            wrapped_header = wrap_text(header, max_chars_per_line)
            total_text_height = len(wrapped_header) * (header_font_size + 2)
            y_offset = (header_height - total_text_height) / 2 + 3
            for line in wrapped_header:
                c.drawString(x, header_y - y_offset, line)
                y_offset += header_font_size + 2

        c.setFont("Helvetica", data_font_size)
        y = header_y - header_height - 10

        start_col = chunk_idx * max_cols_per_page
        for rows_drawn, full_row in enumerate(page_rows):
            end_col = min((chunk_idx + 1) * max_cols_per_page, len(full_row))
            row = full_row[start_col:end_col]

            max_lines_in_row = 1
            for value in row:
                wrapped_value = wrap_text(value, max_chars_per_line)
                max_lines_in_row = max(max_lines_in_row, len(wrapped_value))
            row_height = max_lines_in_row * (data_font_size + 2) + extra_row_spacing
            total_text_height = max_lines_in_row * (data_font_size + 2)
            text_y_offset = (row_height - total_text_height) / 2 + 9

            if rows_drawn % 2 == 0:
                c.setFillColor(colors.whitesmoke)
                c.rect(
                    start_x,
                    y - row_height,
                    total_table_width,
                    row_height,
                    fill=1,
                    stroke=0,
                )

            for i, value in enumerate(row):
                wrapped_value = wrap_text(value, max_chars_per_line)
                x = start_x + i * col_width + padding
                y_offset = text_y_offset
                for line in wrapped_value:
                    c.setFillColor(colors.black)
                    c.drawString(x, y - y_offset, line)
                    y_offset += data_font_size + 2

            y -= row_height

        c.showPage()

    page_rows = []
    any_rows = False
    for row in row_iter:
        any_rows = True
        page_rows.append(row)
        if len(page_rows) >= max_rows_per_page:
            for chunk_idx, chunk_headers in enumerate(column_chunks):
                render_page(chunk_idx, chunk_headers, page_rows)
            page_rows = []

    if page_rows or not any_rows:
        for chunk_idx, chunk_headers in enumerate(column_chunks):
            render_page(chunk_idx, chunk_headers, page_rows)

    c.save()
    buffer.seek(0)
    return filename, buffer
