# Horilla Clone Management (Duplicates) — deep dive (`horilla.contrib.duplicates`)

## What this app does

- **MatchingRule** / **MatchingRuleCriteria** — declarative “how to compare two records” (fields, fuzzy options) for duplicate detection.
- **DuplicateRule** / **DuplicateRuleCondition** — when to run detection, thresholds, and which models merge together.
- **`view_extensions.py`** registers `ViewExtension`s (`_inherit_view`) on shared generics base classes so duplicate checks run on **create/update** flows and a **Potential Duplicates** tab appears on **detail** views; **UpdateAllFieldsView** (bulk Edit Details) also warns via `check_before_save` before commit.

---

## App startup (`apps.py`)

`DuplicatesConfig`:

| Setting | Value |
|---------|--------|
| `url_prefix` | `duplicates/` |
| `url_module` | `horilla.contrib.duplicates.urls` |
| `auto_import_modules` | `menu`, `registration`, **`view_extensions`** |

`app_name` in `urls.py` is **`duplicates`**. App config does not set `url_namespace` explicitly; URL reversing uses `duplicates:` from `urls.py`.

---

## Menu (`menu.py`)

Registers settings or admin entries for **Matching rules** and **Duplicate rules** list views (`matching_rule_view`, `duplicate_rule_view`, etc.). Icons and permissions are defined alongside each item.

---

## Feature registration (`registration.py`)

```text
register_feature("duplicate_data", "duplicate_models", auto_register_all=False)
```

Models registered under **`duplicate_models`** participate in duplicate detection and merge UIs.

---

## Cross-app integration (`view_extensions.py`)

Registered at import when **`view_extensions`** is auto-imported. Each is a real `ViewExtension` (`_inherit_view` — see [extension index](../../extension/inherit.md)), not a monkey-patch: `HorillaSingleFormView`, `HorillaMultiStepFormView`, and `HorillaDetailTabView` are shared base classes every concrete view across every app inherits, so a registration on the base applies to every concrete subclass automatically via `resolve_view_class()`'s base-class MRO fallback (see [extension index — Targeting a shared base class](../../extension/inherit.md#targeting-a-shared-base-class)).

| Extension | Target | Effect |
|-----------|--------|--------|
| `DuplicateCheckSingleFormExtension` | `HorillaSingleFormView` (base) | Overrides `form_valid` to run duplicate detection before redirect. |
| `DuplicateCheckMultiStepFormExtension` | `HorillaMultiStepFormView` (base) | Same, for the final step of a wizard form. |
| `DuplicateTabExtension` | `HorillaDetailTabView` (base) | Overrides `_prepare_detail_tabs` to append the **Potential Duplicates** tab. |
| `DuplicateCheckBulkEditExtension` | `UpdateAllFieldsView` (concrete) | Overrides `check_before_save` to block commit and re-render Edit Details / refresh the duplicates tab when matches are found. |

Each override calls a real zero-arg `super()` to reach "the rest of the chain" (the next-highest-priority extension on the same base, or the real target method) — the actual duplicate-checking logic is unchanged, in `form_integration.py`'s `create_*_with_duplicate_check` factory functions. `DuplicateTabExtension` and `horilla.contrib.cadences`'s `CadenceTabExtension` both target `HorillaDetailTabView` and compose together correctly.

---

## Models — roles

### `MatchingRule` / `MatchingRuleCriteria`

- Defines **similarity** logic (exact, fuzzy, concatenated fields).
- Criteria rows are ordered; evaluation code lives in duplicate engine modules (see `methods.py` / services next to views).

### `DuplicateRule` / `DuplicateRuleCondition`

- Business rules: which model, auto-merge vs suggest, minimum score, etc.
- Conditions narrow **when** the rule runs (same pattern as automations/cadences).

All extend **`HorillaCoreModel`** — company-scoped.

---

## Forms (`forms.py`)

Both rule forms use **`HorillaModelForm`** with **`fields = "__all__"`** and explicit **`field_order`** (model has no extra columns beyond those lists). Criteria rows use **`condition_fields`** on the views, not extra model fields on these forms.

### `MatchingRuleForm`

- **`field_order`**: `name`, `content_type`, `description`
- **Conditions**: `MatchingRuleCriteria` — `field_name`, `matching_method`, `match_blank_fields` (dynamic choices in **`__init__`**)
- **`clean()`**: requires at least one valid criterion row; no duplicate `field_name` across rows
- Field choices (add and edit) come from `get_condition_model_fields`, so editing a rule offers the same field list as adding one. The Matching Criteria title shows a red asterisk.

### `DuplicateRuleForm`

- **`field_order`**: `name`, `content_type`, `description`, `matching_rule`, `action_on_create`, `action_on_edit`, `alert_title`, `alert_message`, `show_duplicate_records`
- **`__init__`**: HTMX on `content_type` filters `matching_rule` queryset; **`clean()`** enforces matching rule / content type alignment
- **Alert messages**: with `use_separate_alert_messages` on, the Create and Edit alert messages show a red asterisk (`alert-msg-star`) and `clean()` requires both (`SEPARATE_MESSAGE_FIELDS`); with it off, the single `alert_message` is required and the asterisks are hidden. The checkbox toggles the asterisks and the required state in the browser.

---

## Permissions

- **Merge** (`views/merge/merge_flow.py`): `lacks_merge_access(user, *records)` is true when the user may not change every record involved, by the edit rule (global change, own permission on a record the user or a subordinate owns, or a per-record grant). `MergeDuplicatesCompareView`, `MergeDuplicatesSummaryView` and `MergeDuplicatesView` check the master and every selected duplicate and show `NO_MERGE_PERMISSION_MESSAGE` ("You don't have permission to merge these records.").
- **Potential Duplicates tab** (`views/merge/potential.py`): `PotentialDuplicatesTabView` opens for anyone who may view the record (`check_record_access`, else a 403 page). For a user who can view but not change the record, or for a locked record, bulk select and the merge actions are hidden.
- **Rule screens**: the Is Active switch of the duplicate rule list uses `duplicates.change_duplicaterule` as its change permission, and `MatchingRuleCriteriaFieldChoicesView` requires `duplicates.add_duplicaterule` or `duplicates.change_duplicaterule`.

---

## Merge summary and merge: id handling and escaping (changed in v1.20.0, commit `0037b6d5c`)

`MergeDuplicatesSummaryView` (`duplicates:merge_duplicates_summary`, `merge-duplicates-summary/`) and `MergeDuplicatesView` (`duplicates:merge_duplicates`, `merge-duplicates/`) in `views/merge/merge_flow.py` read `object_id`, `content_type_id`, the repeated `duplicate_ids`, the per-field `row_user_select*` choices and `master_record_select` (default `record_1`) from the POST body. They used the ids in lookups unchecked, so a non-numeric value, a missing record or content type, or a negative choice such as `record_-5` ended in a 500, and `_reload_tab` wrote the posted ids into an `hx-get` attribute unencoded.

**Id validation.** A module-level helper decides what counts as an id:

```python
def _is_valid_pk(value):
    """True for a plain integer string that fits a 64-bit id column."""
    return bool(value and value.isascii() and value.isdigit() and int(value) <= 2**63 - 1)
```

- `object_id` and `content_type_id` must pass `_is_valid_pk`.
- `duplicate_ids` are filtered to the valid ones; invalid entries are silently dropped.
- If a required id is invalid, or no duplicate id is left, both views answer with the existing message "Missing required parameters.": the summary returns it as `HttpResponse(..., status=400)` (plus a `messages.error`), the merge adds the message and reloads the Potential Duplicates tab.

**Unknown records.** `(Http404, HorillaContentType.DoesNotExist)` is now caught before the generic handler:

| View | Result for a valid-looking id that does not exist |
|------|----------------------------------------------------|
| summary | `messages.error` with the exception message and `HttpResponse(str(e), status=404)` (instead of "Error loading merge summary" and a 500) |
| merge | `messages.error` with the exception message and the tab reload (instead of "Error merging duplicates") |

Any other exception still goes to the generic handlers as before.

**Record choice bounds.** The index for the master record (`master_record_select`, `record_<n>`) and for each field (`row_user_select*`) is used only when `0 <= index < selected_objects.count()`. The master index defaults to 1 (a non-numeric `record_<n>` also gives 1); an out-of-range or negative master index now uses the first selected record (`selected_objects[0]`) instead of failing on a negative list index. A per-field choice outside the range is not applied: the summary leaves that field out of its rows, and the merge does not copy a value for it. This applies to both views.

**Escaping in `_reload_tab(request, object_id, content_type_id)`.** The reload response is `<div hx-get="<url>" hx-trigger="load" hx-target="#inner-tab-potential-duplicates-content" hx-swap="innerHTML"></div>`. The URL is now built as

```python
query = urlencode({"object_id": object_id or "", "content_type_id": content_type_id or ""})
url = escape(f"{reverse('duplicates:potential_duplicates_tab')}?{query}")
```

so the ids are percent-encoded for the query string and the whole URL is HTML-escaped for the attribute; a crafted id such as `1"><script>` can no longer break out of it. Note `_reload_tab` is also used on the invalid-id path, so it receives the raw (possibly invalid) values and must be safe with them.

The permission check from above (`lacks_merge_access`, `NO_MERGE_PERMISSION_MESSAGE`) is unchanged. `forms.py` only had a docstring wording change this week.

---

## Typical flows

1. Admin defines a **matching rule** for Lead email + phone.
2. User creates a lead via **HorillaSingleFormView** → `DuplicateCheckSingleFormExtension.form_valid` runs → modal warns if high-confidence duplicate exists.
3. User opens lead detail → **Potential Duplicates** tab lists side-by-side candidates → merge action uses rule configuration.

---

## Empty states (v1.13.8)

Matching rules accordion and potential-duplicates list use [empty_state.html](../../../templates/components/empty_state.md) instead of inline SVG blocks:

| Template | Message |
|----------|---------|
| `matching_rule_accordion.html` | “Nothing to show yet. Please add your Matching Rules.” |
| `potential_duplicates_list_view.html` | “No potential duplicates found.” |

---

## Rule conditions on fields that aren't model columns

`duplicate_checker.evaluate_rule_conditions` reads a condition's value from the field's owning extension (`get_condition_field_extension` / `get_condition_field_value` in [condition_fields.md](../generics/forms/condition_fields.md#conditionfieldprovider-extension-seam)) when one owns the field, and from the instance attribute otherwise. A path such as `owner__department` uses the shared related-field registry (the user's department, role and company) and is compared on the related record.

---

## Related documentation

- Generics forms and detail tabs: [../generics/views/single_form.md](../generics/views/single_form.md), [../generics/views/detail_tabs.md](../generics/views/detail_tabs.md)
- Core content types: [../core/models.md](../core/models.md)
- Empty-state partials: [../../../templates/components/empty_state.md](../../../templates/components/empty_state.md)
