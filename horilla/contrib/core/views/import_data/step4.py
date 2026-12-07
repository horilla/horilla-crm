"""Step 4 of import: final import execution."""

# Standard library imports
import csv
import logging
import time
from collections import defaultdict
from decimal import Decimal
from functools import partial
from io import StringIO
from zoneinfo import ZoneInfo

# Third-party imports (other)
import pandas as pd
from django.conf import settings
from django.core.exceptions import ValidationError

# Third-party imports (Django)
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models.functions import Lower

# First party imports (Horilla)
from horilla.apps import apps
from horilla.contrib.utils.middlewares import get_active_company
from horilla.db import connection, transaction
from horilla.db.models import CharField, EmailField, ForeignKey, TextField
from horilla.registry.feature import FEATURE_REGISTRY
from horilla.shortcuts import redirect, render
from horilla.utils import timezone
from horilla.utils.decorators import method_decorator, permission_required_or_denied
from horilla.utils.text import value_key
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import View

from ...models import ImportHistory
from .base import (
    count_importable_fields,
    get_field_verbose_names,
    get_import_excluded_fields,
    get_model_verbose_name,
    get_unused_columns,
)

# Local imports
from .fk_matching import AMBIGUOUS, DEFAULT, FkMatcher
from .parsing import (
    CONVERTED_TYPES,
    cell_text,
    clean_cell,
    convert_value,
    is_csv_file,
    open_csv,
)

logger = logging.getLogger(__name__)

# Fields set by the import itself, never validated against the file's values
_SYSTEM_FIELDS = {
    "id",
    "company",
    "created_by",
    "updated_by",
    "created_at",
    "updated_at",
    "is_active",
    "additional_info",
}


def _match_value(value):
    """Match-field value for comparing rows with records: text ignores case and edge spaces."""
    if isinstance(value, str):
        return value.strip().lower()
    return value


@method_decorator(
    permission_required_or_denied("core.can_view_horilla_import"),
    name="dispatch",
)
class ImportStep4View(View):
    """Handle final import process"""

    def get(self, request, *args, **kwargs):
        """Handle navigation back to step 4 (review)"""
        import_data = request.session.get("import_data", {})
        import_config = request.session.get("import_config", {})
        single_import = import_config.get("single_import", False)

        if not import_data:
            return redirect("core:import_data")

        module = import_data.get("module")
        app_label = import_data.get("app_label")

        if not module or not app_label:
            return redirect("core:import_data")

        # Calculate mapped and unmapped fields
        field_mappings = import_data.get("field_mappings", {})
        headers = import_data.get("headers", [])

        mapped_count = len(field_mappings)
        unmapped_count = len(headers) - mapped_count

        # Get the verbose name for the module
        module_verbose_name = get_model_verbose_name(module, app_label)

        return render(
            request,
            "import/import_step4.html",
            {
                "import_data": import_data,
                "mapped_count": mapped_count,
                "unmapped_count": unmapped_count,
                "module": module,
                "module_verbose_name": module_verbose_name,
                "match_field_labels": get_field_verbose_names(
                    module, app_label, import_data.get("match_fields", [])
                ),
                "field_total": count_importable_fields(module, app_label),
                "unused_columns": get_unused_columns(import_data),
                "app_label": app_label,
                "single_import": single_import,
            },
        )

    def post(self, request, *args, **kwargs):
        """Handle the actual import when user clicks Import button"""

        import_data = request.session.get("import_data", {})
        import_config = request.session.get("import_config", {})
        single_import = import_config.get("single_import", False)

        if not import_data:
            return render(
                request,
                "common/message_fragment.html",
                {"message": _("No import data found in session"), "variant": "sm"},
            )

        module_name = import_data.get("module", "")
        app_label_check = import_data.get("app_label", "")
        if module_name and app_label_check:
            import_models = FEATURE_REGISTRY.get("import_models", [])
            registered = next(
                (
                    m
                    for m in import_models
                    if m.__name__ == module_name
                    and m._meta.app_label == app_label_check
                ),
                None,
            )
            add_perm = f"{app_label_check}.add_{module_name.lower()}"
            change_perm = f"{app_label_check}.change_{module_name.lower()}"
            # Update and create-or-update imports change existing records.
            updates_records = import_data.get("import_option", "1") in ("2", "3")
            may_update = not updates_records or request.user.has_perm(change_perm)
            if not registered or not request.user.has_perm(add_perm) or not may_update:
                field_mappings = import_data.get("field_mappings", {})
                headers = import_data.get("headers", [])
                return render(
                    request,
                    "import/import_step4.html",
                    {
                        "import_data": import_data,
                        "mapped_count": len(field_mappings),
                        "unmapped_count": len(headers) - len(field_mappings),
                        "module": module_name,
                        "module_verbose_name": get_model_verbose_name(
                            module_name, app_label_check
                        ),
                        "app_label": app_label_check,
                        "single_import": single_import,
                        "error_message": (
                            _(
                                'You do not have permission to change existing records, so you cannot import with the update options. Choose "create only" or ask for the change permission.'
                            )
                            if registered and not may_update
                            else _(
                                "Invalid module selection. Please choose a valid module from the list."
                            )
                        ),
                    },
                )

        process_start = time.perf_counter()
        # Create import history record
        import_history = ImportHistory.objects.create(
            import_name=import_data.get("import_name", ""),
            module_name=import_data.get("module", ""),
            app_label=import_data.get("app_label", ""),
            original_filename=import_data.get("original_filename", ""),
            imported_file_path=import_data.get("file_path", ""),
            import_option=import_data.get("import_option", "1"),
            match_fields=import_data.get("match_fields", []),
            field_mappings=import_data.get("field_mappings", {}),
            created_by=request.user if request.user.is_authenticated else None,
            company=get_active_company(request),
            status="processing",
        )

        try:
            # Process the import
            result = self.process_import(import_data)
            duration = time.perf_counter() - process_start

            # Update import history with results
            import_history.total_rows = result["total_rows"]
            import_history.created_count = result["created_count"]
            import_history.updated_count = result["updated_count"]
            import_history.error_count = result["error_count"]
            import_history.success_rate = Decimal(str(result["success_rate"]))
            import_history.error_file_path = result.get("error_file_path", "")
            import_history.error_summary = result.get("errors", [])[
                :5
            ]  # Store first 5 errors
            import_history.duration_seconds = Decimal(str(duration))

            # Determine status
            if result["total_rows"] == 0:
                import_history.status = "failed"
                import_history.error_summary = [str(_("The file has no data rows."))]
            elif result["error_count"] == 0:
                import_history.status = "success"
            elif result["successful_rows"] > 0:
                import_history.status = "partial"
            else:
                import_history.status = "failed"

            import_history.save()

            if result["total_rows"] == 0:
                return render(
                    request,
                    "common/message_fragment.html",
                    {
                        "message": _(
                            "The file has no data rows, so nothing was imported."
                        ),
                        "variant": "sm",
                    },
                )

            # Render success page with results

            response = render(
                request,
                "import/import_success.html",
                {
                    "result": result,
                    "import_data": import_data,
                    "import_history": import_history,
                    "module_verbose_name": get_model_verbose_name(
                        import_data.get("module", ""), import_data.get("app_label", "")
                    ),
                    "single_import": single_import,
                },
            )
            return response

        except Exception as e:
            # Update import history with error
            import_history.status = "failed"
            import_history.error_summary = [str(e)]
            import_history.duration_seconds = Decimal(
                str(time.perf_counter() - process_start)
            )
            import_history.save()

            return render(
                request,
                "common/message_fragment.html",
                {"message": f"Error during import: {e!s}", "variant": "sm"},
            )

    def generate_error_csv(self, detailed_errors, import_data):
        """Generate a CSV file with original file structure plus error column"""
        try:
            original_filename = import_data.get("original_filename", "file")

            # Extract filename without extension for error file naming
            if "." in original_filename:
                base_filename = original_filename.rsplit(".", 1)[0]
            else:
                base_filename = original_filename

            timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{base_filename}_errors_{timestamp}.csv"
            file_path = f"import_errors/{filename}"

            # Read original file to get structure
            original_file_path = import_data.get("file_path")
            original_headers = import_data.get("headers", [])

            if not original_file_path or not original_headers:
                raise ValueError("Original file path or headers not found")

            # Read all original data
            original_data = self.read_file_data(original_file_path)

            # Create error lookup by row number
            error_lookup = {
                error["row_number"]: error["errors"] for error in detailed_errors
            }

            # Create CSV content with original structure + error column
            csv_content = StringIO()
            writer = csv.writer(csv_content)

            # Write headers (original headers + Error column)
            headers_with_error = original_headers + ["Import_Error"]
            writer.writerow(headers_with_error)

            # Write data rows
            for row_index, row_data in enumerate(original_data, 1):
                # Get original row values in correct order
                row_values = []
                for header in original_headers:
                    row_values.append(cell_text(row_data.get(header, "")))

                # Add error information if this row had errors
                error_info = error_lookup.get(row_index, "")
                row_values.append(error_info)

                # Only write rows that had errors
                if error_info:
                    writer.writerow(row_values)

            # Save to storage
            full_file_path = default_storage.save(
                file_path, ContentFile(csv_content.getvalue().encode("utf-8-sig"))
            )

            return full_file_path

        except Exception as e:
            logger.error("Error generating error CSV: %s", e)

            return None

    def process_import(self, import_data):
        """Process the import based on the provided import_data"""

        # Database-specific batch size optimization
        is_postgres = connection.vendor == "postgresql"
        is_sqlite = connection.vendor == "sqlite"
        create_batch_size = 1000 if is_postgres else (500 if is_sqlite else 999)
        update_batch_size = 500 if is_postgres else (100 if is_sqlite else 200)

        module_name = import_data["module"]
        app_label = import_data["app_label"]
        file_path = import_data["file_path"]
        field_mappings = import_data.get("field_mappings", {})
        replace_values = import_data.get("replace_values", {})
        choice_mappings = import_data.get("choice_mappings", {})
        fk_mappings = import_data.get("fk_mappings", {})
        import_option = import_data["import_option"]
        match_fields = import_data.get("match_fields", [])

        model = apps.get_model(app_label, module_name)
        field_metadata = {
            f.name: {
                "type": f.get_internal_type(),
                "is_fk": isinstance(f, ForeignKey),
                "is_choice": bool(f.choices) and not isinstance(f, ForeignKey),
                "related_model": f.related_model if isinstance(f, ForeignKey) else None,
                "choices": (
                    {str(key): key for key, _label in f.flatchoices}
                    if f.choices and not isinstance(f, ForeignKey)
                    else {}
                ),
                "null": f.null,
                "blank": f.blank,
                "verbose_name": f.verbose_name,
            }
            for f in model._meta.fields
        }

        # Company field-requirement overrides (see ``get_required_overrides``)
        relaxed_fields = set()
        for name, required in self.get_required_overrides(model).items():
            if name in field_metadata:
                if not required and not model._meta.get_field(name).blank:
                    relaxed_fields.add(name)
                field_metadata[name]["blank"] = not required
                field_metadata[name]["null"] = (
                    field_metadata[name]["null"] if required else True
                )

        # Only fields the import screen offers can be written: a crafted request
        # must not set the id, creator, creation date, company, etc.
        not_importable = set(get_import_excluded_fields(model))
        field_mappings = {
            name: header
            for name, header in field_mappings.items()
            if name in field_metadata and name not in not_importable
        }
        replace_values = {
            name: value
            for name, value in replace_values.items()
            if name in field_metadata and name not in not_importable
        }
        fk_mappings = {
            name: mapping
            for name, mapping in fk_mappings.items()
            if name in field_metadata
            and field_metadata[name]["is_fk"]
            and name not in not_importable
        }
        choice_mappings = {
            name: mapping
            for name, mapping in choice_mappings.items()
            if name in field_metadata and name not in not_importable
        }

        # Precompute update fields for bulk operations
        base_update_fields = set()
        for field in model._meta.fields:
            if field.primary_key:
                continue
            if field.name in field_mappings or field.name in [
                "updated_at",
                "updated_by",
                "company",
            ]:
                base_update_fields.add(field.name)
        update_fields_for_update = list(
            base_update_fields - {"created_at", "created_by"}
        )

        data_rows = self.read_file_data(file_path)
        max_rows = getattr(settings, "IMPORT_MAX_ROWS", 10000)
        if len(data_rows) > max_rows:
            raise ValueError(
                f"The file has {len(data_rows)} rows; at most {max_rows} rows can be "
                "imported at a time. Split the file and import it in parts."
            )
        use_bulk = getattr(model, "IMPORT_BULK_CREATE", False)
        fk_match_by = import_data.get("fk_match_by", {})
        matchers = {}

        created, errors = [], []
        detailed_errors = []  # For CSV export
        created_count = updated_count = error_count = 0
        current_time = timezone.now()
        user = self.request.user if self.request.user.is_authenticated else None
        company = get_active_company(self.request)

        # Timezone the file's date-times are written in: UTC unless the user chose
        # their own or another one (files from other systems are usually UTC).
        file_timezone = import_data.get("file_timezone") or "UTC"
        try:
            file_tz = None if file_timezone == "__user__" else ZoneInfo(file_timezone)
        except Exception:  # pylint: disable=broad-exception-caught
            file_tz = ZoneInfo("UTC")
        convert = partial(convert_value, tz=file_tz)

        # Preload FK objects referenced in mappings
        fk_cache = {}
        for field, mapping in fk_mappings.items():
            related_model = field_metadata[field]["related_model"]
            try:
                records = {
                    str(pk): record
                    for pk, record in related_model.objects.in_bulk(
                        list({str(v) for v in mapping.values()})
                    ).items()
                }
            except (ValueError, TypeError):
                records = {}
            fk_cache[field] = {k: records.get(str(v)) for k, v in mapping.items()}

        # Preload replace_values FKs
        for field, value in replace_values.items():
            if field_metadata[field]["is_fk"]:
                related_model = field_metadata[field]["related_model"]
                fk_cache.setdefault(field, {})
                fk_cache[field]["__replace__"] = related_model.objects.filter(
                    pk=value
                ).first()

        with transaction.atomic():
            existing_objs = {}
            unique_seen = None
            if match_fields and import_option in ["1", "2", "3"]:
                qset = model.objects.all()
                for f in match_fields:
                    if f not in field_mappings:
                        continue
                    wanted = {
                        cell_text(row.get(field_mappings[f], "")) for row in data_rows
                    } - {""}
                    if not wanted:
                        continue
                    if isinstance(
                        model._meta.get_field(f), (CharField, EmailField, TextField)
                    ):
                        # Text compares without regard to case or surrounding spaces
                        qset = qset.annotate(**{f"_ci_{f}": Lower(f)}).filter(
                            **{f"_ci_{f}__in": {_match_value(w) for w in wanted}}
                        )
                    else:
                        qset = qset.filter(**{f"{f}__in": wanted})
                if company and "company" in field_metadata:
                    # Update only the active company's records, even when the
                    # manager is showing every company.
                    qset = qset.filter(company=company)
                existing_objs = {
                    tuple(_match_value(getattr(obj, f)) for f in match_fields): obj
                    for obj in qset
                }
            file_keys = set()

            # Group objects by changed fields for efficient updates
            updated_groups = defaultdict(list)
            provided_fields = set(field_mappings) | set(replace_values)

            def add_error(row_no, message):
                nonlocal error_count
                error_count += 1
                errors.append(f"Row {row_no}: {message}")
                detailed_errors.append({"row_number": row_no, "errors": message})

            for row_index, row_data in enumerate(data_rows, 1):
                row_errors = []
                try:
                    mapped = {}
                    blank_cells = set()
                    for model_field, file_header in field_mappings.items():
                        raw = clean_cell(row_data.get(file_header, ""))
                        value = cell_text(raw)
                        meta = field_metadata[model_field]
                        original_value = value  # Keep original for error reporting

                        if not value and model_field in replace_values:
                            value = replace_values[model_field]
                            raw = value
                        elif not value:
                            blank_cells.add(model_field)

                        if meta["is_fk"]:
                            slug_val = value_key(value) if value else None
                            obj = fk_cache.get(model_field, {}).get(slug_val)
                            fk_status = None
                            if not obj and original_value:
                                # Not picked by hand: find it the way "match by" says
                                matcher = matchers.get(model_field)
                                if matcher is None:
                                    matcher = matchers[model_field] = FkMatcher(
                                        meta["related_model"],
                                        fk_match_by.get(model_field, DEFAULT),
                                    )
                                record_id, fk_status = matcher.resolve(original_value)
                                if record_id is not None:
                                    obj = (
                                        meta["related_model"]
                                        .objects.filter(pk=record_id)
                                        .first()
                                    )
                                    fk_cache.setdefault(model_field, {})[slug_val] = obj
                            if not obj and model_field in replace_values:
                                obj = fk_cache.get(model_field, {}).get("__replace__")

                            # Enhanced FK validation
                            if not obj and original_value and fk_status == AMBIGUOUS:
                                row_errors.append(
                                    f"Foreign key '{meta['verbose_name']}': '{original_value}' matches more than one record. Match by ID or another unique value"
                                )
                            elif not obj and original_value:
                                row_errors.append(
                                    f"Foreign key '{meta['verbose_name']}': No matching record found for '{original_value}'"
                                )
                            elif (
                                not obj
                                and not value
                                and not meta["null"]
                                and not meta["blank"]
                            ):
                                row_errors.append(
                                    f"Foreign key '{meta['verbose_name']}': Required field cannot be empty"
                                )

                            mapped[model_field] = obj

                        elif meta["is_choice"]:
                            if value and model_field in choice_mappings:
                                slug_val = value_key(value)
                                if slug_val in choice_mappings[model_field]:
                                    value = choice_mappings[model_field][slug_val]
                                elif model_field in replace_values:
                                    value = replace_values[model_field]
                            elif not value and model_field in replace_values:
                                value = replace_values[model_field]

                            # Enhanced choice validation
                            if value and value not in meta["choices"]:
                                valid_choices = ", ".join(
                                    [f"'{choice}'" for choice in meta["choices"].keys()]
                                )
                                row_errors.append(
                                    f"Choice field '{meta['verbose_name']}': Invalid value '{original_value}'. Valid choices are: {valid_choices}"
                                )
                            elif not value and not meta["null"] and not meta["blank"]:
                                row_errors.append(
                                    f"Choice field '{meta['verbose_name']}': Required field cannot be empty"
                                )

                            mapped[model_field] = meta["choices"].get(value, value)

                        else:
                            if not value and model_field in replace_values:
                                value = replace_values[model_field]
                                raw = value

                            field_failed = False
                            if meta["type"] in CONVERTED_TYPES:
                                try:
                                    value = convert(
                                        meta["type"], raw, user, company, meta["null"]
                                    )
                                except ValueError as exc:
                                    # Unreadable value: use the fallback if one is set
                                    fallback = replace_values.get(model_field)
                                    value = None
                                    if fallback not in (None, ""):
                                        try:
                                            value = convert(
                                                meta["type"],
                                                fallback,
                                                user,
                                                company,
                                                meta["null"],
                                            )
                                        except ValueError:
                                            value = None
                                    if value is None:
                                        field_failed = True
                                        row_errors.append(
                                            f"Field '{meta['verbose_name']}': Cannot convert '{original_value}'. {exc}"
                                        )

                            # Check for required field violations
                            if (
                                not field_failed
                                and value is None
                                and not meta["null"]
                                and not meta["blank"]
                            ):
                                row_errors.append(
                                    f"Required field '{meta['verbose_name']}': Cannot be empty or invalid"
                                )

                            mapped[model_field] = value

                    for field, replace_value in replace_values.items():
                        if field not in field_mappings and field in field_metadata:
                            meta = field_metadata[field]

                            if meta["is_fk"]:
                                obj = fk_cache.get(field, {}).get("__replace__")
                                mapped[field] = obj
                            elif meta["is_choice"]:
                                if replace_value in meta["choices"]:
                                    mapped[field] = meta["choices"][replace_value]
                                else:
                                    row_errors.append(
                                        f"Replace value for '{meta['verbose_name']}': Invalid choice '{replace_value}'"
                                    )
                            else:
                                try:
                                    value = convert(
                                        meta["type"],
                                        replace_value,
                                        user,
                                        company,
                                        meta["null"],
                                    )
                                except ValueError as exc:
                                    row_errors.append(
                                        f"Replace value for '{meta['verbose_name']}': {exc}"
                                    )
                                    value = None
                                mapped[field] = value

                    if row_errors:
                        error_count += 1
                        row_error_summary = f"Row {row_index}: {'; '.join(row_errors)}"
                        errors.append(row_error_summary)

                        # Add detailed error for CSV export
                        detailed_errors.append(
                            {"row_number": row_index, "errors": "; ".join(row_errors)}
                        )
                        continue

                    # Skip rows that would duplicate a model-defined unique key
                    unique_fields = getattr(model, "IMPORT_UNIQUE_FIELDS", None)
                    if unique_fields and import_option in ("1", "3"):
                        if (
                            import_option == "3"
                            and match_fields
                            and tuple(_match_value(mapped.get(f)) for f in match_fields)
                            in existing_objs
                        ):
                            unique_fields = None
                    if unique_fields and import_option in ("1", "3"):
                        if unique_seen is None:
                            unique_seen = set(model.objects.values_list(*unique_fields))
                        ukey = tuple(
                            (
                                company.pk
                                if f == "company_id" and company
                                else mapped.get(f)
                            )
                            for f in unique_fields
                        )
                        if ukey in unique_seen:
                            msg = "Record already exists (duplicate entry). Skipped."
                            error_count += 1
                            errors.append(f"Row {row_index}: {msg}")
                            detailed_errors.append(
                                {"row_number": row_index, "errors": msg}
                            )
                            continue
                        unique_seen.add(ukey)

                    # Handle import_option
                    if import_option == "1":  # create only
                        if match_fields:
                            key = tuple(
                                _match_value(mapped.get(f)) for f in match_fields
                            )
                            if key in existing_objs:
                                # Add error for existing record when in create-only mode
                                error_count += 1
                                match_field_values = []
                                for field in match_fields:
                                    field_value = mapped.get(field, "N/A")
                                    if field_value is None:
                                        field_value = "N/A"
                                    match_field_values.append(
                                        f"{field}='{field_value}'"
                                    )
                                match_criteria = ", ".join(match_field_values)

                                error_msg = f"Row {row_index}: Record already exists with matching criteria: {match_criteria}. Skipped in create-only mode."
                                errors.append(error_msg)

                                # Add detailed error for CSV export
                                detailed_errors.append(
                                    {
                                        "row_number": row_index,
                                        "errors": f"Record already exists with matching criteria: {match_criteria}. Skipped in create-only mode.",
                                    }
                                )
                                continue
                            if all(key):
                                if key in file_keys:
                                    add_error(
                                        row_index,
                                        "Duplicate of an earlier row in this file with the same matching values. Skipped in create-only mode.",
                                    )
                                    continue
                                file_keys.add(key)

                        obj = model(**mapped)
                        problem = self._validation_message(
                            obj, model, field_metadata, relaxed_fields, provided_fields
                        )
                        if problem:
                            add_error(row_index, problem)
                            continue
                        obj.created_at = mapped.get("created_at", current_time)
                        obj.updated_at = current_time
                        if user:
                            obj.created_by = mapped.get("created_by", user)
                            obj.updated_by = user
                        obj.company = company
                        obj._import_row = row_index
                        created.append(obj)

                    elif import_option == "2":  # update only
                        key = tuple(_match_value(mapped.get(f)) for f in match_fields)
                        instance = existing_objs.get(key)
                        if instance:
                            changed_fields = self._update_instance(
                                instance,
                                mapped,
                                field_metadata,
                                update_fields_for_update,
                                current_time,
                                user,
                                company,
                                skip_fields=blank_cells,
                            )
                            problem = self._validation_message(
                                instance,
                                model,
                                field_metadata,
                                relaxed_fields,
                                changed_fields,
                            )
                            if problem:
                                add_error(row_index, problem)
                                continue
                            instance._import_row = row_index
                            updated_groups[frozenset(changed_fields)].append(instance)
                        else:
                            error_count += 1
                            match_field_values = []
                            for field in match_fields:
                                field_value = mapped.get(field, "N/A")
                                if field_value is None:
                                    field_value = "N/A"
                                match_field_values.append(f"{field}='{field_value}'")
                            match_criteria = ", ".join(match_field_values)

                            error_msg = f"Row {row_index}: No existing record found to update with matching criteria: {match_criteria}"
                            errors.append(error_msg)

                            # Add detailed error for CSV export
                            detailed_errors.append(
                                {
                                    "row_number": row_index,
                                    "errors": f"No existing record found to update with matching criteria: {match_criteria}",
                                }
                            )

                    elif import_option == "3":  # create + update
                        key = tuple(_match_value(mapped.get(f)) for f in match_fields)
                        instance = existing_objs.get(key)
                        if instance:
                            changed_fields = self._update_instance(
                                instance,
                                mapped,
                                field_metadata,
                                update_fields_for_update,
                                current_time,
                                user,
                                company,
                                skip_fields=blank_cells,
                            )
                            problem = self._validation_message(
                                instance,
                                model,
                                field_metadata,
                                relaxed_fields,
                                changed_fields,
                            )
                            if problem:
                                add_error(row_index, problem)
                                continue
                            instance._import_row = row_index
                            updated_groups[frozenset(changed_fields)].append(instance)
                        else:
                            obj = model(**mapped)
                            problem = self._validation_message(
                                obj,
                                model,
                                field_metadata,
                                relaxed_fields,
                                provided_fields,
                            )
                            if problem:
                                add_error(row_index, problem)
                                continue
                            obj.created_at = mapped.get("created_at", current_time)
                            obj.updated_at = current_time
                            if user:
                                obj.created_by = mapped.get("created_by", user)
                                obj.updated_by = user
                            obj.company = company
                            obj._import_row = row_index
                            created.append(obj)
                            if match_fields:
                                existing_objs[key] = obj

                except Exception as e:
                    error_count += 1
                    error_msg = f"Row {row_index}: Unexpected error - {str(e)}"
                    errors.append(error_msg)
                    detailed_errors.append(
                        {
                            "row_number": row_index,
                            "errors": f"Unexpected error - {str(e)}",
                        }
                    )

            def _record_failure(obj, exc):
                nonlocal error_count
                row_no = getattr(obj, "_import_row", None)
                msg = f"Database error - {exc}"
                error_count += 1
                errors.append(f"Row {row_no}: {msg}")
                detailed_errors.append({"row_number": row_no, "errors": msg})

            if created and not use_bulk:
                # One save() per record, like the create form: signals, audit
                # history and any custom save() logic all run.
                for obj in created:
                    try:
                        with transaction.atomic():
                            obj.save()
                        created_count += 1
                    except Exception as exc:  # pylint: disable=broad-except
                        _record_failure(obj, exc)
            elif created:
                try:
                    with transaction.atomic():
                        model.objects.bulk_create(created, batch_size=create_batch_size)
                    created_count = len(created)
                except Exception:  # pylint: disable=broad-except
                    # Bulk insert failed: save row by row, skip only bad rows
                    for obj in created:
                        try:
                            with transaction.atomic():
                                obj.pk = None
                                obj._state.adding = True
                                obj.save()
                            created_count += 1
                        except Exception as exc:  # pylint: disable=broad-except
                            _record_failure(obj, exc)

            for fields, objs in updated_groups.items():
                if not fields:
                    continue
                if not use_bulk:
                    for obj in objs:
                        try:
                            with transaction.atomic():
                                obj.save(update_fields=list(fields))
                            updated_count += 1
                        except Exception as exc:  # pylint: disable=broad-except
                            _record_failure(obj, exc)
                    continue
                for i in range(0, len(objs), update_batch_size):
                    batch = objs[i : i + update_batch_size]
                    try:
                        with transaction.atomic():
                            model.objects.bulk_update(
                                batch, fields=list(fields), batch_size=len(batch)
                            )
                        updated_count += len(batch)
                    except Exception:  # pylint: disable=broad-except
                        for obj in batch:
                            try:
                                with transaction.atomic():
                                    model.objects.bulk_update(
                                        [obj], fields=list(fields)
                                    )
                                updated_count += 1
                            except Exception as exc:  # pylint: disable=broad-except
                                _record_failure(obj, exc)

        # Generate error CSV if there are errors
        error_file_path = None
        if detailed_errors:
            error_file_path = self.generate_error_csv(detailed_errors, import_data)

        if "import_data" in self.request.session:
            del self.request.session["import_data"]
            self.request.session.modified = True

        successful_rows = created_count + updated_count
        total_rows = len(data_rows)
        success_rate = (successful_rows / total_rows * 100) if total_rows > 0 else 0

        return {
            "created_count": created_count,
            "updated_count": updated_count,
            "error_count": error_count,
            "errors": errors[:3],
            "total_rows": total_rows,
            "successful_rows": successful_rows,
            "success_rate": round(success_rate, 1),
            "error_file_path": error_file_path,
            "has_more_errors": len(errors) > 3,
            "remaining_errors": max(len(errors) - 3, 0),
        }

    def _update_instance(
        self,
        instance,
        mapped,
        field_metadata,
        update_fields,
        current_time,
        user,
        company,
        skip_fields=frozenset(),
    ):
        """
        Update instance with change detection and return changed fields.

        Fields whose cell in the file is blank (``skip_fields``) keep the value
        the record already has.
        """
        changed_fields = {"updated_at", "company"}  # System fields always change
        if user:
            changed_fields.add("updated_by")

        # Update data fields with change detection
        for field in update_fields:
            if field in ["updated_at", "updated_by", "company"] or field in skip_fields:
                continue

            new_value = mapped.get(field)
            old_value = getattr(instance, field)

            # Skip if values are the same
            if old_value == new_value:
                continue

            # Handle special field types
            meta = field_metadata.get(field, {})
            if meta.get("is_fk"):
                # Foreign keys are already resolved in mapped
                pass
            elif meta.get("is_choice"):
                # Choices are already converted in mapped
                pass
            else:
                # Type conversion already handled in mapped
                pass

            setattr(instance, field, new_value)
            changed_fields.add(field)

        # Update system fields
        instance.updated_at = current_time
        if user:
            instance.updated_by = user
        # Never move an existing record to another company.
        if company is not None and getattr(instance, "company_id", None) is None:
            instance.company = company

        return changed_fields

    def get_required_overrides(self, model):
        """
        Per-company "required" overrides ``{field_name: bool}`` for the model.

        Empty here; an extension supplies the configured overrides so the
        import enforces what the forms enforce.
        """
        return {}

    @staticmethod
    def _validation_message(
        instance, model, field_metadata, relaxed_fields, only_fields
    ):
        """
        Check the values the file provided (length, email, URL, choices...), like a form.

        Returns a readable message, or "" when the values are valid. Fields the
        import sets itself and related records are not checked.
        """
        exclude = set(_SYSTEM_FIELDS) | set(relaxed_fields)
        for field in model._meta.fields:
            if field.primary_key or isinstance(field, ForeignKey):
                exclude.add(field.name)
            elif only_fields is not None and field.name not in only_fields:
                exclude.add(field.name)
        try:
            instance.clean_fields(exclude=list(exclude))
        except ValidationError as exc:
            return "; ".join(
                f"{field_metadata.get(name, {}).get('verbose_name', name)}: {' '.join(messages)}"
                for name, messages in exc.message_dict.items()
            )
        return ""

    def read_file_data(self, file_path):
        """Read data from the uploaded file"""

        full_path = default_storage.path(file_path)
        data_rows = []
        if is_csv_file(file_path):
            with open_csv(full_path) as file:
                reader = csv.DictReader(file)
                for row in reader:
                    data_rows.append(dict(row))
        else:
            df = pd.read_excel(full_path)
            data_rows = [
                {key: clean_cell(value) for key, value in row.items()}
                for row in df.to_dict("records")
            ]
        return data_rows
