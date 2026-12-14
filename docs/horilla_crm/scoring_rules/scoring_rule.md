# Scoring Rules (`horilla_crm.scoring_rules.views.scoring_rule`)

## What this module does

Manages **ScoringRule** records — rules that accumulate point scores on leads based on field-match criteria. Each rule has child `ScoringCriterion` rows; each criterion has `ScoringCondition` rows.

---

## View inventory

| View | Base | Purpose |
|------|------|---------|
| `ScoringRuleView` | `HorillaView` | Main shell template |
| `ScoringRuleNavbar` | `HorillaNavView` | Navigation bar with "Create Rule" action |
| `ScoringRuleListView` | `HorillaListView` | Rule list with edit/delete/activate column actions. The **Is Active** column follows Description and is hidden from users without `scoring_rules.change_scoringrule` |
| `ScoringRuleFormView` | `HorillaSingleFormView` | Create/update a scoring rule |
| `ScoringRuleDeleteView` | `HorillaSingleDeleteView` | Delete a scoring rule |
| `ScoringRuleDetailView` | `HorillaDetailView` | Rule detail page showing criteria list |
| `ScoringRuleDetailNavbar` | `HorillaNavView` | Navbar for the detail page |
| `ScoringCriterionCreateUpdateView` | `HorillaSingleFormView` | Create/update a criterion linked to a rule |
| `ScoringCriteriaDeleteView` | `HorillaSingleDeleteView` | Delete a criterion |
| `ScoringActiveToggleView` | `View` | HTMX POST — toggles `is_active` on a rule |

---

## Key patterns

### Permissions: criteria follow the rule

`ScoringCriterion` is `@permission_exempt_model`: it has no permissions of its own, so `add_scoringcriterion` / `delete_scoringcriterion` are not checked anywhere. A criterion follows the scoring rule it belongs to:

| Action | Permission |
|--------|------------|
| Add a criterion (the detail page's new-criterion button, `ScoringCriterionCreateUpdateView` without `pk`) | `scoring_rules.add_scoringrule` |
| Edit a criterion (`pk` in the URL; `permission_required` is a property that decides from it) | `scoring_rules.change_scoringrule` |
| Delete a criterion (`ScoringCriteriaDeleteView`, which sets `check_delete_permission = False` because the generic per-object check can never pass for an exempt model) | `scoring_rules.delete_scoringrule` |

`ScoringRuleFormView` has no `add_scoringrule` decorator, so the generic form check decides between add and change. The detail page template checks `scoring_rules.change_scoringrule` / `scoring_rules.delete_scoringrule` for its edit and delete buttons.

REST API: `ScoringCriterionViewSet` uses `ScoringRulePermissions`, which presents the view to the base permission check as a scoring rule view and checks the parent rule's record access for a single criterion. The criterion list is limited to criteria of scoring rules the user may view.

### Dynamic `model_name` in criterion form

`ScoringCriterionCreateUpdateView` resolves the target model for field choices in two ways:

1. **From parent rule**: if `obj` (rule PK) is in GET params, the criterion form reads the rule's `model_name` and injects it as initial.
2. **From GET param directly**: `?model_name=leads.Lead` is accepted for cases where the rule context is already known.

Invalid `obj_id` or `model_name` values are caught and logged (no unhandled exception).

### Score computation (`scoring_rules/utils.py`)

`compute_score()` evaluates matching criteria for a record. Criteria and their
conditions are **prefetched** so a save does O(1) query shape for the rule
tree instead of N+1 per criterion/condition.

### URL param cleanup

Some HTMX call chains append extra query strings, producing values like `3?obj=3`. The view normalizes `obj` via:

```python
obj = request.GET.get("obj", "").split("?")[0].strip()
```

This prevents `DoesNotExist` errors from malformed URLs without requiring callers to be perfectly clean.

### `@cached_property form_url` with preserved query params

`ScoringCriterionCreateUpdateView.form_url` preserves `obj` and `model_name` query params in the submission URL so the form reloads with the correct context if re-rendered after validation errors.

### Active toggle

`ScoringActiveToggleView` is a simple `View` that flips `is_active` on the rule, saves, and returns an HTMX response triggering a list row update — no full page reload needed.

---

## Scoring rule signals

Three Django signal receivers in `scoring_rules/signals.py` recalculate lead scores when rules, criteria, or conditions change:

- `post_save` on `ScoringRule` → recalculates scores for all affected leads.
- `post_save` on `ScoringCriterion` → same.
- `post_save` / `post_delete` on `ScoringCondition` → same.

These are auto-imported by `AppLauncher` via `auto_import_modules = ["signals"]`.

---

## URL names (reference)

All URLs are namespaced under `scoring_rules:`.

| Name | View |
|------|------|
| `scoring_rules:scoring_rule_view` | `ScoringRuleView` |
| `scoring_rules:scoring_rule_list` | `ScoringRuleListView` |
| `scoring_rules:scoring_rule_form` | `ScoringRuleFormView` (create) |
| `scoring_rules:scoring_rule_form` with `pk` | `ScoringRuleFormView` (update) |
| `scoring_rules:scoring_rule_delete` | `ScoringRuleDeleteView` |
| `scoring_rules:scoring_rule_detail` | `ScoringRuleDetailView` |
| `scoring_rules:scoring_criterion_form` | `ScoringCriterionCreateUpdateView` |
| `scoring_rules:scoring_criterion_delete` | `ScoringCriteriaDeleteView` |
| `scoring_rules:scoring_active_toggle` | `ScoringActiveToggleView` |

---

## Operators and logical joins

The condition form stores Django-lookup operators (`gte`, `lte`, `ne`, `icontains`, `istartswith`, `iendswith`, …). `normalize_scoring_operator` maps them to the evaluator names (`greater_than_equal`, `not_equals`, `contains`, …) and is used by both `ScoringCondition.evaluate` and `build_query_from_conditions`. Dates support `equals`/`not_equals`/`greater_than(_equal)`/`less_than(_equal)`/`between`; numbers also support `between` (`"low,high"`).

### Not Equals (`ne`) in v1.20.0

The shared condition operator lists (`horilla/contrib/generics/filters.py`) now offer **Not Equals** (`ne`) for number, float, decimal, date, datetime, boolean, choice, foreign key and other fields (`95a1c786d`). A scoring condition picks its operator from `OPERATOR_CHOICES` (`horilla.utils.choices`) and `ne` was already handled by scoring, so no scoring code changed. What it does:

| Field kind | Evaluation (`ScoringCondition.evaluate`) | Queryset (`build_query_from_conditions`) |
|------------|-------------------------------------------|------------------------------------------|
| Text, number, choice | `_evaluate_text_operator`: `field_value != value` (string comparison) | `~Q(field__exact=value)` |
| Foreign key | compared by the stored value text | `~Q(field_id__exact=value)` |
| Date / datetime | `_evaluate_date_comparison`: parsed with `parse_date` / `parse_datetime`; when the value parses, true if the field is empty or differs; when it does not parse, the string forms are compared | |

The scoring condition holds a **single** value: unlike list filters, `ne` does not split a comma separated list, so "Stage is not A, B" is not expressed in one scoring condition (add two conditions joined with AND). Whether the scoring condition form offers Not Equals for every new field type was not checked.

A condition's `logical_operator` joins it to the **next** condition (not the previous one), in both `ScoringCriterion.evaluate` and the queryset builder, matching the form and detail page. The detail page shows readable values (`get_condition_value_display`) instead of raw pks.

---

## Conditions on fields that aren't model columns

`ScoringCondition.evaluate` calls `evaluate_extension_condition` first (see [condition_fields.md](../../horilla/contrib/generics/forms/condition_fields.md#conditionfieldprovider-extension-seam)): when an extension owns the field (e.g. a custom field) its value is compared as text with the scoring operators (`exact` → `equals`, `gt` → `greater_than`, `isnull` → `is_empty`, …); otherwise the model field is read as before. Without this step the lookup raises `FieldDoesNotExist`, which `evaluate` swallows as "no match".

---

## Related documentation

- Lead scoring pipeline: [../leads/assignment_rule.md](../leads/assignment_rule.md)
- `HorillaSingleFormView`: [../../horilla/contrib/generics/views/single_form.md](../../horilla/contrib/generics/views/single_form.md)
- Signals auto-import: [../../horilla/contrib/core/core_app.md](../../horilla/contrib/core/core_app.md)
