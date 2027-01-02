# Horilla Core app — deep dive index (`horilla.contrib.core`)

The **core** app is the largest contrib module: authentication helpers, **multi-company tenancy**, **roles & permissions**, **menus**, **HorillaContentType**, **signals**, **middleware**, **demo data**, and **REST** surface for branches, currencies, users, etc.

This page is an **index and orientation**. Detailed topics live in focused files under `docs/horilla/contrib/core/`.

---

## Changes in v1.20.0 (week of 2026-12-07 to 2026-12-14)

| Change | Commit(s) | Where it is documented |
|--------|-----------|------------------------|
| Scheduled exports moved from core to the mail app (model, views, URLs `mail:schedule_*`, Celery tasks, mail server per schedule, `core.0019`, `mail.0011`-`0014`) | `abf7b33dc` | [Scheduled export](#scheduled-export-moved-to-the-mail-app) |
| Export schedule modal opens with POST; foreign keys export as `str(record)`; display-method columns export through `EXPORT_COLUMN_ALIASES` | `9c78771ea`, `f0071cb81` / `4db8946ac`, `cfba30995` / `6be1e52f5` | [Export cell values](#export-cell-values-viewsexport_datapy) |
| Import reads dates, times and numbers like the create form, matches foreign keys by name, ID or a listed field, handles Excel `nan` and CSV BOM, needs `change` permission to update, stays in the active company, keeps only mapped fields | `b783b1e8e` / `16d6db3a6`, `7ded235f9` | [Import wizard](#import-wizard-viewsimport_data) |
| Settings is a sidebar item below My Jobs, not a header or floating button | `726144ba1` / `5126c5ad4` (replacing `f94b149f6` / `11419915d`) | [main section menu](../../menu/main_section_menu.md#settings-item-v1200) |
| Note detail needs login; note detail, search suggestions, tour panel and call access roles answer only HTMX; converted lead list answers only Select2 ajax (405 page otherwise) | `9e3badd1c` | [HTMX-only views](#htmx-only-views-and-the-405-page) |
| Recycle bin bulk restore and bulk delete read ids through `_parse_selected_ids` | `4cda3a2e3` | [Recycle bin](#recycle-bin-bulk-actions-viewsrecycle_binpy) |
| Assign permissions keeps only valid ids and reports users or permissions that are not found | `457fc2d0a` | [Assign permissions](#assign-permissions-to-users-assignusersview) |
| `post_migrate` custom permissions are created once per app, in bulk | `de3023aeb` (public PR 124) | [Custom permissions on migrate](#custom-permissions-on-migrate-signalspy) |
| Per-user view preference models (`UserViewPreference`, `SplitViewFieldVisibility`, `KanbanPreference`, `GroupByPreference`), `core.0017` / `0018` | `edf5c3d1e` | [models.md](models.md#per-user-view-preference-models) |
| `FIELD_ICONS` on models for kanban and card icons; user kanban shows full name, role, email, phone and city | `6cc13311a`, `88c0da0f8` | [Field icons](#field-icons-and-kanban-cards) |
| "Not Equals" (`ne`) operator on number, date, choice, foreign key and other condition filters | `95a1c786d` | [Not Equals](#not-equals-operator-filters-and-rules) |
| Holiday: detail modal limited to the user's holidays and needs a view permission; `created_by` / `updated_by` not required on save | `3931013bb`, `125b71ad8` | [Holidays](#holidays-viewsuser_holidayspy--menupy) |
| Core tests moved into `core/tests/` | `955ceee4f` | [Tests](#tests-coretests) |
| Public PR 122 (Persian `fa` translations) merged | `8985da0b1` | [Translations](#translations-persian-fa) |

---

## App startup (`apps.py`)

`CoreConfig` (`AppLauncher`):

| Setting | Value |
|---------|--------|
| `name` | `horilla.contrib.core` |
| `label` | `core` |
| `verbose_name` | Core System |
| `url_prefix` | `""` (empty — routes mount at project root via include) |
| `url_module` | `horilla.contrib.core.urls` |
| `url_namespace` | `core` |
| `auto_import_modules` | `registration`, `signals`, **`scheduler`**, `login_history`, `menu` |
| `celery_schedule_module` | `celery_schedules` |
| `demo_data` | JSON packs: `company.json`, `role.json`, `users.json` with ordering metadata |

`get_api_paths()` exposes multiple `/`-prefixed API includes (read `apps.py` for the authoritative list).

---

## Middleware (high impact)

Registered from **`horilla.contrib.core.middlewares`** in project settings:

- **`TimezoneMiddleware`**, **`ActiveCompanyMiddleware`** — per-request active company + tz.
- **`HorillaExceptionMiddleware`** — maps **`HttpNotFound`** (`horilla.web`) to the custom 404 flow.
- **`Horilla405Middleware`** — when the view returns **405 Method Not Allowed**, renders **`templates/405.html`** (same card layout as other error pages).
- **`SVGSecurityMiddleware`**, **`EnsureSectionMiddleware`** — security + navigation polish.
- Signed-out HTMX requests are redirected to login by **`LoginRequiredMixin`** / **`login_redirect`** in `horilla.auth.mixins` (204 + `HX-Redirect`), not by middleware.

- **`htmx_required`** (a decorator, not middleware) renders `405.html` for a non-HTMX request; see [HTMX-only views](#htmx-only-views-and-the-405-page).

Deep behavior belongs next to source; cross-check [settings `base.py`](../../settings/base.md) for middleware order and CSRF settings.

---

## Custom error pages (`templates/` + `views/error_pages.py`)

User-facing errors share **`templates/error.html`** (Tailwind card, dark-mode script). Child templates live at the project **`templates/`** root.

| Template | When it appears | HTTP status |
|----------|-----------------|-------------|
| **`403.html`** | Permission denied (views, decorators, includes with `embed=True`) | 403 |
| **`404.html`** | **`HttpNotFound`** / not found | 404 |
| **`405.html`** | **`Horilla405Middleware`** on disallowed HTTP method | 405 |
| **`csrf_failure.html`** | CSRF verification failed when **`DEBUG=False`** | 403 |

Settings-only embed variant: **`horilla/contrib/core/templates/error/settings_403.html`** (extends the same base).

### CSRF failure (`CSRF_FAILURE_VIEW`)

In **`horilla/settings/base.py`**:

```python
CSRF_FAILURE_VIEW = "horilla.contrib.core.views.error_pages.csrf_failure"
```

Implementation: **`horilla/contrib/core/views/error_pages.py`** → **`csrf_failure(request, reason="")`**.

| `DEBUG` | Behavior |
|---------|----------|
| **`True`** | Delegates to Django’s built-in CSRF failure view (yellow technical help page). |
| **`False`** | Renders **`csrf_failure.html`** with a short user message (`message` context). |

**HTMX POST:** returns **`HX-Redirect`** to `HX-Current-URL`, `Referer`, or `/` so the client reloads and picks up a fresh CSRF token.

**Configuration (common fix):** origin mismatches (e.g. `127.0.0.1` vs `localhost`) require the exact browser origin in **`CSRF_TRUSTED_ORIGINS`** (from `.env`). Example:

```env
CSRF_TRUSTED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000
```

### Permission 403 vs CSRF 403

Both may return HTTP **403**, but they are different paths:

- **Permission** — view renders **`403.html`** (or modal embed); user lacks access.
- **CSRF** — middleware aborts POST before the view; **`csrf_failure`** runs when **`DEBUG=False`**.

### HTMX-only views and the 405 page

Fragments that only make sense inside the app answer a plain browser visit with `405.html` (`9e3badd1c`, 2026-12-08). `htmx_required(view_func=None, login=True)` in `horilla/utils/decorators/wrapper.py` first sends a signed-out user to `login_redirect(request)`, then checks `request.headers.get("HX-Request") == "true"` and otherwise returns `render(request, "405.html")`. That render has HTTP status **200**; the true 405 status comes only from `Horilla405Middleware` for a disallowed method.

| View | Change |
|------|--------|
| `HorillaNotesAttachementDetailView` (`generics/views/attachments.py`, note and attachment detail modal) | `@method_decorator(htmx_required, name="dispatch")` and `LoginRequiredMixin`; before, a signed-out user could open the page |
| `GlobalSearchSuggestView` (`generics/views/global_search.py`, header search suggestions) | `htmx_required` |
| `TourPanelView` (`tour/views.py`, product tour panel) | `htmx_required` |
| `CallAccessRolesView` (`calls/views/core.py`, call access roles modal) | `htmx_required` turned back on (it had been commented out) |
| `ConvertedLeadSelect2View` (`horilla_crm/leads/views/lead_link_from_record.py`, converted leads for the "link leads" field) | Not HTMX-only, because Select2 loads it with jQuery ajax and sends no `HX-Request`; it requires `X-Requested-With: XMLHttpRequest` and renders `405.html` otherwise, so the JSON no longer shows in the address bar |

The global search page uses the centered spinner (`{% spinner centered=True %}`) like the list views.

### Custom permissions on migrate (`signals.py`)

Public PR 124 (`de3023aeb`, 2026-12-11) rewrote `add_custom_permissions`, the `post_migrate` receiver that creates Horilla's own permissions. `post_migrate` is sent once for every installed app that has a models module; the old receiver looped over every model of every app each time. The new one handles only the sending app, like Django's `create_permissions`:

| Piece | Behaviour |
|-------|-----------|
| `_custom_permissions_for(model, export_models)` | Returns `(codename, name)` pairs. A model whose `default_permissions` is `()` gets none. A model with `("add", "change", "delete", "view")` or the option in `default_permissions` gets `view_own_<model>`, `change_own_<model>`, `add_own_<model>` (option `create_own`) and `delete_own_<model>`; a model in `FEATURE_REGISTRY["export_models"]` also gets `export_<model>` and `export_own_<model>`. Names read "Can view own ...", "Can create own ...", "Can export own ..." with the model's `verbose_name_raw` |
| `add_custom_permissions(sender, using=DEFAULT_DB_ALIAS, **kwargs)` | Returns when `sender.models_module` is `None` or `router.allow_migrate_model(using, Permission)` is false. Otherwise: one `get_for_models` content type lookup, one query for permissions that already exist, one `bulk_create` per app, all on the `using` database |
| Idempotent | An existing `(content_type, codename)` is skipped, so running it twice creates nothing new; a deleted permission is recreated once |
| Own permissions only where they mean something | `view_own`, `change_own`, `add_own`, `delete_own` and `export_own` are created only for models where `supports_own_permissions(model)` is true (`OWNER_FIELDS`, `is_owned_by`, `view_access_parent` or `granted_access_filter`, see [permission_registry.md](../../registry/permission_registry.md)). Nothing is created for exempt models, including those exempt by name or as extension classes, whose default permissions `_switch_off_default_permissions_for_exempt_models` switches off at startup |
| `_remove_stale_own_permissions(sender, using)` | Runs after migrate and deletes the own permissions of a model that lost its owner field and every permission of an exempt model, outside `PERMISSION_PROTECTED_APPS`. It removes only the exact names created for that model, never a name declared in `Meta.permissions`, and does not log a warning for each one (`c132568d4`) |

The Roles and Permissions list (`permission_utils.py`) orders models with single-permission entries such as About System first, then models with own permissions, then models with export, then app and model name. The permission grid uses four columns for a model without an export permission. `LoginHistoryDisplayExtension.is_owned_by` makes a history row belong to the user who logged in, so login history keeps its own permissions.

Tests: `AddCustomPermissionsTests` in `core/tests/tests.py` (every app together gives the full permission set, a call handles only the sending app, the query count does not grow with models or apps, a missing permission is recreated once). The signal handlers that clean `ListColumnVisibility` and `DetailFieldVisibility` caches were only reformatted; `edf5c3d1e` adds that a hidden field is also removed from `SplitViewFieldVisibility.details_fields` (matches the field name or `get_<field>_display`).

### Translations (Persian `fa`)

Public PR 122 (`8985da0b1`, 2026-12-07; the same merge also appears as `162a7422c`) only adds Persian message catalogs: `horilla/locale/fa/LC_MESSAGES/django.po` (194 lines) and the `fa` catalogs of booking, calls, activity, automations, calendar, dashboard, duplicates, generics, mail, notifications, approvals, reports, workflow, campaigns, contacts, forecast, leads and opportunities. No code changed. See [translation utilities](../../utils/translation.md).

---

## Custom signals (`horilla.contrib.core.signals`)

Platform-wide hooks consumed by theme, currency, login, and installed apps, including:

- **`company_created`** — fired when a new `Company` is created; listeners initialize fiscal year, currency, etc.
- **`company_currency_changed`** — fired after default currency changes; listeners bulk-update `MoneyField` amounts (sent in a background thread so bulk updates do not block the HTTP response)
- **`initialize_database_go_home`** — fired when the init wizard exits early via **Go To Home** (after user + company exist); CRM listeners seed default lead and opportunity stages when none exist for the company. See [initialize_database.md](initialize_database.md).
- **`pre_logout_signal`**, **`pre_login_render_signal`** — theme/login customization
- Product-specific pipeline hooks (e.g. `lead_stage_created`, `opp_stage_created` in `horilla_crm`) connect in their own apps

Theme app listens to **`pre_logout_signal`** / **`pre_login_render_signal`**—see [../theme/theme.md](../theme/theme.md).

### Role-change permission sync (User model receivers)

Two `User` `pre_save` / `post_save` receivers work together to keep `user_permissions` in sync whenever a user's role is changed through any code path (admin, API, bulk update, etc.):

| Receiver | Signal | Behavior |
|----------|--------|----------|
| **`capture_user_old_role`** | `pre_save` | Snapshots `instance.role` onto `instance._previous_role` before the save, so the post-save handler can compare old vs. new role. No-ops for new users. |
| **`sync_role_permissions_on_role_change`** | `post_save` | Skips when `created=True` or when `old_role == new_role`. Otherwise, inside `transaction.on_commit`: removes permissions from the old role (preserving any `view_own_*` defaults), then adds all permissions from the new role. Errors are logged but do not abort the save. |

**Why `transaction.on_commit`?** The sync runs after the transaction commits, so it always reads the fully persisted role state and avoids acting on a partially-committed row.

**`view_own_*` preservation:** Permissions whose `codename` starts with `view_own_` are never removed during role cleanup, even if the old role held them, because they represent per-user defaults that exist independently of role assignment.

---

## Documentation map

| Topic | Doc |
|-------|-----|
| Initialize Database + Go To Home | [initialize_database.md](initialize_database.md) |
| Settings list shell (`#navBar` / `#mainSession`) | [settings_list_shell.md](settings_list_shell.md) |
| Shared empty-state partials (activate company, no-data) | [../../../templates/components/empty_state.md](../../../templates/components/empty_state.md) |
| Base models, `HorillaCoreModel`, managers, `HorillaContentType` | [models.md](models.md) |
| Custom `HorillaUser` | [user_model.md](user_model.md) |
| Menus (floating, main, settings, sub-section, my settings, header) | [Menu/](Menu/floating_menu.md) · [header menu](../../menu/header_menu.md) |
| Registry (features, permissions, assets, limiters) | [Registry/feature.md](Registry/feature.md) |
| URL helpers (`horilla.urls`) | [Urls/urls.md](Urls/urls.md) |
| Web utilities (`horilla.web`) | [web/web.md](../../web/web.md) |
| Decorators (legacy path name) | [Decorator ( Utils )/decorators.md](Decorator%20(%20Utils%20)/decorators.md) |
| Translation shim | [Translation (Utils )/translation.md](Translation%20(Utils%20)/translation.md) |
| Settings / `horilla_apps` / passwords / `CSRF_FAILURE_VIEW` | [settings `base.py`](../../settings/base.md) |
| Exceptions | [Core/exceptions.md](Core/exceptions.md) |
| Keyboard shortcuts registration (core vs keys) | [Shortcuts/shortcuts.md](Shortcuts/shortcuts.md) |
| Shift hours (`ShiftHour` model + form) | [models.md](models.md) · `horilla/contrib/core/forms/shift_hour.py` |
| Fiscal year settings views | [core_app.md — Fiscal year views](#fiscal-year-views-viewsfiscal_yearpy) · `horilla/contrib/core/views/fiscal_year.py` |
| Ownership (`get_allowed_user_ids`) and field-permission (`get_user_field_permission`) request caches | [core_app.md — Ownership and field-permission helpers](#ownership-and-field-permission-helpers-utilspy) · `horilla/contrib/core/utils.py` |

---

## Fiscal year views (`views/fiscal_year.py`)

Class-based views that manage company fiscal year configuration under Settings → Company → Fiscal Year.

| View | Base | HTTP methods | Purpose |
|------|------|--------------|---------|
| `CompanyFiscalYearTab` | `TemplateView` | GET | Fiscal year settings tab shell |
| `FiscalYearFormView` | `HorillaSingleFormView` | GET, POST | Create/update fiscal year configuration (`core:fiscal_year_form` / `_edit`) |
| `FiscalYearFieldsView` | `View` | **GET only** (`head`, `options`) | HTMX partial that re-renders dynamic form fields + preview (`core:fiscal_year_fields`) |
| `CalculateWeekStartDayView` | `View` | GET | Computes week-start day for custom fiscal year setups |
| `CalculateStartDateDayView` | `View` | GET | Reverse of the above: sets `start_date_day` to the first day of `start_date_month` that falls on the chosen `week_start_day` (`core:calculate_start_date_day`; needs `core.add_fiscalyear` or `core.change_fiscalyear`) |
| `FiscalYearCalendarPreviewView` | `View` + mixin | **GET only** (`head`, `options`) | HTMX calendar preview while configuring (`core:fiscal_year_calendar_preview`) |
| `FiscalYearCalendarView` | `DetailView` + mixin | GET | Read-only calendar for an existing fiscal year instance |

### GET-only HTMX endpoints

Both dynamic partials are loaded with **`hx-get`** from `settings/fiscal_year_form.html` / related field templates. They build context from query params and do **not** save the model.

| View | URL name | Permission |
|------|----------|------------|
| `FiscalYearFieldsView` | `core:fiscal_year_fields` | `core.add_fiscalyear` **or** `core.change_fiscalyear` |
| `FiscalYearCalendarPreviewView` | `core:fiscal_year_calendar_preview` | `core.add_fiscalyear` **or** `core.change_fiscalyear` |

| Detail | Value |
|--------|--------|
| Decorator | `@htmx_required` on `dispatch` |
| Allowed methods | `get`, `head`, `options` (`http_method_names`) |
| Disallowed POST | Django returns **405 Method Not Allowed**; **`Horilla405Middleware`** may render `405.html` |

**Why not `FormView`?** Both views previously subclassed `FormView` without `form_class`. A POST then called `FormView.post()` → `get_form()` → `None()`, causing `TypeError: 'NoneType' object is not callable` (HTTP 500). They now subclass `View` and reject POST cleanly.

**Start day and instance checks** (`3d7fd0770`): `get_start_date_day_error` (`mixins.py`) returns a message when the start day is not a whole number or is outside the month (a non-leap year is used, so February 29 is refused). `FiscalYearForm.clean` adds it to `start_date_day` for a custom fiscal year, so a bad day cannot be saved. `FiscalYearCalendarPreviewView` checks the day first and, when invalid, returns the message with `HX-Retarget` to the Start Date Day field and closes the preview modal; `fiscal_year_form.html` runs `validateFiscalStartDay` on Preview Calendar so no request is sent for an invalid day. `FiscalYearCalendarView` answers "Invalid fiscal year instance selected." (reloads the fiscal year tab, closes the calendar modal) for an `fy_instance` that is not a number or does not belong to the fiscal year.

Saving a fiscal year configuration rebuilds the stored years, quarters and periods only when the row is new, `structure_changed()` is true, or no year instances exist yet. `STRUCTURE_FIELDS` is the type, format, start month and start day, and how the year is displayed. Week start, week numbering and the period display option change the preview only, which is computed when the preview is opened. A failed rebuild rolls back, so the previous years stay. The Preview Calendar buttons target `#calendarPreviewModal`, the full-page overlay. The button sends the request only when the form is valid, otherwise the browser shows its validation messages. The preview falls back to day 1 when `start_date_day` is empty or invalid. The selects use the select2 placeholder (`data-placeholder`, clearable when not required), and the form shows errors through the shared error box tag.

---

## Business hour views (`views/business_hour.py`)

Ten class-based views manage business hour configuration per company.

| View | Base | Purpose |
|------|------|---------|
| `BusinessHourView` | `View` | Shell template; guarded by `@permission_required` |
| `BusinessHourCardView` | `View` | Single company card summary partial |
| `BusinessHourFormView` | `HorillaSingleFormView` | Create/update business hours; blocks duplicate per company |
| `BusinessHourHolidayListView` | `HorillaListView` | Filtered list of holidays for a business hour config; needs `core.view_businesshour` and `core.view_holiday` |
| `BusinessHourHolidayModalView` | `TemplateView` | Modal that renders the holiday list in `#contentModalBox`; needs `core.view_businesshour` and `core.view_holiday` |
| `BusinessHourAddHolidayView` | `HorillaSingleFormView` | Modal form that links existing all-users holidays that are not yet linked to a business hour; needs `core.change_businesshour` and `core.view_holiday` |
| `BusinessHourHolidayReadonlyDetailView` | `HolidayDetailView` | Read-only holiday detail opened from the business-hour holiday list (`core:business_hour_holiday_readonly_detail`); `actions = []` |
| `BusinessHourHolidayRemoveView` | `View` | Remove one holiday from a business hour config |

**Holiday gating** — the card (`business_hour_card.html`) and the holiday modal get `can_view_holiday`; the Add Holiday button and the holiday count row show only when it is true.

**Form validation** — `BusinessHourForm.clean()` rejects an end time at or before the start time, for the same hours every day and for each day when hours differ (24-hour time is explained in the message). With the same hours every day it also requires a start time, an end time and at least one weekday. The form clears every field's help text, and `timing_type` is no longer a full-width field on the business hour and shift hour forms.

**Time display** — `_format_user_time()` (`models/business_hours.py`) formats times on the business hour card and in the shift hour days-and-hours summary and break lines with the request user's time format (company's as fallback, then `P`).

**Duplicate prevention** — `BusinessHourFormView.get()` checks for an existing `BusinessHour` for the active company before rendering; redirects if one exists rather than allowing creation of a second row.

**Performance** — views use `select_related()` / `prefetch_related()` for company and holiday relations to avoid N+1 queries on the card and list pages.

**HTMX return responses** — success handlers call `return_response` containing a script that reloads the detail view panel and shows a Django messages toast; cross-view reloads are orchestrated without full page refreshes.

---

## Roles list and the permission grid

`RoleListView` requires `core.view_role` (it used to require `core.view_teamrole`). The customer, partner and team role forms (`CustomerRoleFormView`, `PartnerRoleFormView`, `TeamRoleFormView`) carry no add-permission decorator: `HorillaSingleFormView.has_permission` decides by mode, so creating needs the add (or add-own) permission and editing needs the change (or change-own) permission.

The Add User to Role dropdown (`AddUsersToRoleForm`) labels each user with their current role, for example `Jane Doe (Sales Manager)`, or `(No role)`. It does this through an optional `get_select2_label(obj, field_name)` classmethod that `HorillaSelect2DataView` uses for the option text, with `data-form-class` on the widget so the request resolves the form. A member opened from the role hierarchy modal replaces `#role-view`, so the Roles navbar is replaced too.

Invalid ids (`231566157`, `b0cc9d2ee`, `2cbbe63e3`): `AddUsersToRoleForm.__init__` and `AddUserToRole.get_initial` ignore a non-numeric `role` or `role_id`, and `AddUsersToRoleForm` and `AddSuperUsersForm` call `guard_model_choice_overflow` from `full_clean` so an out of range role or user id is reported as "Select a valid choice". The role and user permission toggles also catch `ValueError`, `TypeError`, `OverflowError` and `DataError` and answer "Permission not found". `InitializeRoleView` reads `edit_role`, `delete_role`, `parent_role` and `edit_role_id` through `_get_role`, which returns `None` for an empty, non-numeric or out of range id. `BinPolicyView.post` rejects retention days above 36500 ("Enter a valid retention period in days."; the input has `max="36500"`). `UserLoginHistoryTab` raises 404 for an unknown or oversized user id, `LoginHistoryNavbar` falls back to the last visited page for a non-numeric back-link pk, and `LoginHistoryListView` returns no rows for it. `ShiftHourForm` skips narrowing users by company when the initial company is not a number and shows "Invalid company. Please reload and try again." as a form error (the company field is hidden).

Role members tab: `AddUserToRole.form_valid` reloads only the role members list when the request has `source=members`, and `DeleteUserFromRole` refreshes the View Users modal list only for `source=modal` and otherwise reloads just the members list, so the page stays on the same role and tab. The members tab delete button and Add Member button send `source=members`; the modal delete button sends `source=modal`. Other callers keep the full reload.

The role, user and bulk-assign permission pages load one shared script, `static/core/assets/js/permissions.js`. A model's checkbox is ticked only when every permission under it is ticked, and **Select All** only when every model checkbox is ticked; the handlers are delegated, so rows swapped in by a search are covered (bulk rows use the `bulk-` class prefix).

The roles list **View Users** action uses `static/assets/icons/view-users.svg`. The permission checkbox grid wraps long permission names instead of overflowing the cell.

## View and menu permission gates

### Login (`views/core.py` — `LoginUserView`)

`LoginUserView.post`, the admin login form, and `/api/core/token/` share one lockout in `horilla.contrib.core.auth_limits`. Counters live in the Django cache (Redis when `REDIS_URL` is set, so both uvicorn workers see them).

| Limit | Default | What it stops |
|-------|---------|----------------|
| Same username from the same client | 5 failures | Repeated guesses of one account |
| Any username from the same client | 50 failures | Trying many accounts from one address |
| Same username from any client | 20 failures | Guesses of one account from many addresses |

Each window is 15 minutes (`LOGIN_LOCKOUT_SECONDS`). A correct password clears the username counters. If the cache cannot be read, the sign-in is refused.

The client address is `REMOTE_ADDR`. `X-Real-IP` or the rightmost `X-Forwarded-For` hop is used only when that peer is listed in `TRUSTED_PROXIES`. A caller-supplied forwarded-for value does not start a new counter.

### Forgot password (`views/forgot_password.py`)

`ForgotPasswordView.post` always returns the same success partial, whether or not the email/username matches a user. Unknown accounts are logged server-side only — the response never reveals whether the account exists (anti-enumeration).

### Login history (`views/user_login_history.py` + `menu.py`)

`UserLoginHistoryView` is guarded at dispatch level:

```python
@method_decorator(
    permission_required_or_denied(
        ["login_history.view_loginhistory", "login_history.view_own_loginhistory"]
    ),
    name="dispatch",
)
class UserLoginHistoryView(View): ...
```

The corresponding `LoginHistorySettings` My Settings menu entry declares `perm = ["login_history.view_loginhistory", "login_history.view_own_loginhistory"]` so the sidebar link is hidden for users who lack both permissions.

`LoginHistoryDisplayExtension.formatted_datetime()` shows the sign-in time through `format_datetime_value` with the request user, their company and time zone conversion on, so it follows the user's own date-time format and time zone. It falls back to `%d %b %Y, %I:%M %p` when the helper returns nothing.

The user detail page also has a **Login History** tab (`UserLoginHistoryTab`) that loads that user's sign-ins into the tab.

### User API (`api/views.py` — `HorillaUserViewSet`)

The user API follows the company scoping of the other core API endpoints. `IsCompanyMember` is required. The queryset is the active company, or the requester's own company when there is no active company, and it is empty when neither is set. Writes force `company` to the requester's company. A superuser can still see every user and choose the company.

### Settings page permissions

The Settings page itself (`core:settings_view`) is opened from the **Settings** item of the main sidebar, shown only with `core.can_view_horilla_settings` (see [main section menu](../../menu/main_section_menu.md#settings-item-v1200)). The header and the floating button no longer carry it.

| Page | Permission |
|------|------------|
| Roles and Permissions menu item (`GeneralSettings`) | any of `auth.view_permission`, `auth.view_group`, `auth.change_permission`, `auth.change_group` (the same any-of list the role and permission views use). The `has_perm` template tag and `get_settings_menu` accept a list or tuple, see [settings_menu.md](../../menu/settings_menu.md) |
| About System (`VersionInfotemplateView`, menu item `AboutSystemSettings`) | `core.can_view_horilla_about_system` ("Can View About System", on `HorillaAboutSystem`). It used to show for `core.view_recyclebin`, and the view had no check |
| Multiple currency settings (`CompanyMultipleCurrency.post`, Change Default Currency navbar action, and the views that change currencies and rates) | `core.change_multiplecurrency` only. `core.change_company` is no longer needed. The page no longer hides content from view-only users: the enable switch (`_currency_toggle.html`) and default currency select (`_currency_select.html`) show disabled when the user lacks `core.change_multiplecurrency` |
| Dated exchange rates (`DatedConversionRate`, exempt) | follow the Multiple Currency permissions: `view_multiplecurrency` to see them, `change_multiplecurrency` to add, edit or delete. The edit, delete and list views apply no rate-model permission or row filter |
| Import history list (`ImportHistory`, exempt) | `can_view_horilla_import` only, so it is no longer empty for users without `view_importhistory` |
| Shift hours | have their own permissions, separate from business hours: the list and detail need `core.view_shifthour`, the form `core.add_shifthour` / `core.change_shifthour`, the delete view `core.delete_shifthour` (the row and detail Edit and Delete buttons use the same ones). `ShiftHourListView.owner_filtration = False` because shift hours are company configuration, not owned records |
| Working Hours tab (`BusinessHourView`) | opens with `core.view_businesshour` or `core.view_shifthour`, and shows the Business Hours tab only with the first and the Shift Hours tab only with the second. The Company Information tab list (`CompanyInformationTabView`) accepts either as well |
| Recycle bin policy page | the "no expiry" label is greyed out with a Read-only title when the user cannot change the policy (`can_change_recyclebinpolicy`) |

### Holidays (`views/user_holidays.py` + `menu.py`)

`UserHolidayView` is similarly guarded:

```python
@method_decorator(
    permission_required_or_denied(
        ["core.view_holiday", "core.view_own_holiday"]
    ),
    name="dispatch",
)
class UserHolidayView(View): ...
```

`UserHolidayListView.get_queryset` was also fixed: holders of either `view_holiday` **or** `view_own_holiday` now receive the same filtered queryset (user's own holidays plus all-users holidays), instead of the previous branch that silently excluded `view_holiday` holders from the filtered set.

`UserHolidayDetailView` (the My Holidays detail modal, commit `3931013bb`, 2026-12-08) now has the same guard and rule as the list. It is `htmx_required` and `permission_required_or_denied(["core.view_holiday", "core.view_own_holiday"], modal=True)` (permission denied modal otherwise), and its `get_queryset` is limited to `Q(all_users=True) | Q(specific_users=user)` with `.distinct()`. Before, the modal had no check and read the whole table, so anyone who could reach its address could open any holiday by id, including holidays assigned to other users.

`Holiday.save()` runs `full_clean(exclude=["created_by", "updated_by"])` (`125b71ad8`). Those two fields are filled by the base model from the request and allow null but not blank, so a holiday saved without a request (demo data, import) used to be rejected with "This field cannot be blank", and could never be edited either. Every other field and the date and company rules are validated as before.

The `HolidaySettings` My Settings menu entry declares `perm = ["core.view_holiday", "core.view_own_holiday"]` to keep menu visibility consistent with the view guard.

`Holiday.clean()` attaches each message to the field it is about. A recurring holiday must have a frequency, and the weekly, monthly, and yearly options are checked on their own fields. A date range that is already a holiday for the same people is refused (`clash_problem`): all users, or the named users.

### Shift Hours (`views/user_shift_hours.py` + `menu.py`)

`ShiftHourSettings` is a My Settings entry (`order = 5`, title **Shift Hours**, `core:user_shift_hour_view`). It declares `perm = ["core.view_shifthour", "core.view_own_shifthour"]`, so the link shows only to users who hold either one.

`UserShiftHourView` uses `my_settings_list_shell.html` (`view_id = "user-shift-hour-view"`) and, like My Holidays, needs `core.view_shifthour` or `core.view_own_shifthour`. `UserShiftHourListView` lists the shift hours assigned to the current user (`assigned_users`, the model's `OWNER_FIELDS`) for holders of either permission, and nothing for anyone else. `UserShiftHourDetailView` has the same guard (`modal=True`) and the same assigned-users filter. The company Shift Hours form (`forms/shift_hour.py`) checks breaks and a day that is only half filled, and shows each error on that field.

### Recycle bin bulk actions (`views/recycle_bin.py`)

`BulkRestoreRecycleView` (`core.change_recyclebin`) and `BulkDeleteRecycleBinView` (`core.delete_recyclebin`) are `htmx_required` POST views that read the checked rows from the `selected_ids` field. Until `4cda3a2e3` (2026-12-09) they used `json.loads(request.POST.get("selected_ids", "[]"))` and passed the result to `id__in`: a single selected record can arrive as a bare id such as `5`, which `json.loads` turns into an integer, and `id__in` then failed with "'int' object is not iterable"; a body that was not JSON raised too. Both ended in a 500 error.

`_parse_selected_ids(raw)` is now the one reader for both views:

| Input in `selected_ids` | Result |
|-------------------------|--------|
| `[1, 2, 3]` | `[1, 2, 3]` |
| `5` (bare id) | `[5]` (a non-list value is wrapped) |
| missing, empty, or malformed JSON (`TypeError` / `ValueError`) | `[]` |
| `[1, "x", true, 2.5, 99999999999999999999]` | `[1]`: items that are not `int` (booleans excluded) or whose absolute value is above `2**63 - 1` are dropped |

When no usable id is left, the view adds the message "No records selected for restoration." (restore) or "No records selected for deletion." (delete) and answers `204` with `HX-Redirect` to `core:recycle_bin_view`. Otherwise restore calls `restore_recycle_bin_records(request, recycle_objs)` and replies with `ScriptResponse(reload=True, close=True, status=200)` after a "Successfully restored N item(s) from the recycle bin." message (plus "Failed to restore N item(s)." as a warning); delete calls `delete_recycle_bin_records` and answers with `HxTriggerResponse` that clicks `#unselect-all-btn-RecycleBinlist` and closes the modal. The URL names are `core:bulk_recycle_bin_restore` and `core:bulk_recycle_bin_delete`. The single-record views are `RecycleRestoreView` and `RecycleDeleteView` (`recycle_bin_restore`, `recycle_bin_delete`); `RecycleRestoreView` shows "The requested data does not exist." and reloads when the record is gone Recycle bin rows store the model name as text, which is why `mail.0013` re-points `core.exportschedule` rows to `mail.exportschedule` when scheduled exports moved to the mail app.

### Assign permissions to users (`AssignUsersView`)

`views/groups_and_permissions/base.py`, URL `core:assign_users_perm`. `htmx_required` and any of `auth.view_permission`, `auth.view_group`, `auth.change_permission`, `auth.change_group`. `get` renders `permissions/assign_perm_form.html` with `all_models`. `post` (changed in `457fc2d0a`, 2026-12-09):

1. `_valid_ids(values)` keeps only text that is ASCII digits and at most `2**63 - 1` from `request.POST.getlist("users")` and `getlist("permissions")`. Before, a non-numeric value raised `ValueError` in `id__in` and ended in a 500 error.
2. If either list is empty, the form is rendered again with `form.errors` "Please select at least one user." and/or "Please select at least one permission."
3. `users = User.objects.filter(id__in=user_ids, is_superuser=False)` and `permissions = Permission.objects.filter(id__in=permission_ids)`. If `users` is empty the form shows "Selected user(s) not found."; if `permissions` is empty, "Selected permission(s) not found." Both errors can show together. Before, a well formed id that matched nothing (a deleted user or a superuser) still reported "Successfully assigned 1 permission(s) to 0 user(s)."
4. Otherwise every user gets `user_permissions.add(*permissions)` and the success message "Successfully assigned N permission(s) to M user(s)." If some of the ids were valid, those are assigned as before; an HTMX request answers with a script that calls `closeContentModal()` and reloads, others redirect to `core:permission_tab`. An exception adds "Error assigning permissions: ..." and shows the form again.

---

## Field icons and kanban cards

Commit `6cc13311a` (2026-12-08) gives kanban and card cards a bold title and up to three detail rows, each with an icon in a soft circle in place of the "Label:" text. The icons are declared on the model, not in the view: `FIELD_ICONS = {"field_name": "fa-icon"}` next to `CURRENCY_FIELDS`, read by `get_field_icon(model, field_name)` (`generics/methods.py`, returns `""` when none is declared, in which case the label is shown) and the `field_icon` template filter. `HorillaUser.FIELD_ICONS` covers role (`fa-user-shield`), email (`fa-envelope`), contact_number (`fa-phone`), city (`fa-location-dot`), last_login, username (`fa-at`), the name fields, address, language, time zone, currency and the formatting preferences.

| Option | Where | Behaviour |
|--------|-------|-----------|
| `show_subtitle` | kanban and card views, default `True` | `False` drops the subtitle line and details start at the second column (`detail_columns` filter returns `columns[2:]` or `columns[1:]`). Set to `False` for account and opportunity cards and the contact and campaign kanbans (`88c0da0f8`, 2026-12-11) |
| `show_avatar` | default `False` | `True` shows the profile photo or initials; set on the user kanban |
| `height_kanban = "fit"` | kanban | columns fill the window from their top edge down; used by `UserKanbanView` |
| `list_column_visibility = False` | `HorillaKanbanView` | cards use the view's own `columns`, not the user's saved list columns, so a changed default reaches everyone |

`UserKanbanView` (`core/views/users.py`) now has `show_avatar = True`, `height_kanban = "fit"`, `group_by_field = "department"` and `columns = [("Name", "get_full_name"), "role", "email", "contact_number", "city"]`: the full name is the title and the role is the subtitle. The user's chosen card fields are stored per kanban view in `KanbanPreference.card_fields` (see [models.md](models.md#per-user-view-preference-models)). Contacts get `get_full_name` and `get_account_name` (the first linked account), and a `contact_account_relationship.json` demo file links each demo contact to the account named in its description after accounts and contacts load; links to records that were not loaded are dropped by the loader.

## Not Equals operator (filters and rules)

Commit `95a1c786d` (2026-12-08) adds `("ne", _("Not Equals"))` to the operator lists in `generics/filters.py` for number, float, decimal, date, datetime, boolean, choice, foreign key and other fields; before they offered only "Equals". For a choice or foreign key field the picked values are a comma separated list, and "Not Equals" excludes all of them: `~Q(field__in=values)`, and it does nothing when no value is selected. The User Picker rows (`generics/views/helpers/user_picker.py`) apply the same rule through `_is_choice_or_fk`. Automations (`automations/methods.py`), approvals (`process/approvals/utils.py`), reviews (`process/reviews/utils.py`) and workflows (`workflow/methods.py`) evaluate `ne` on date and date-time fields as the opposite of `exact`, with the same date parsing. See [generics filters](../generics/filters.md).

---

## Form queryset mixin (`mixins.py` — `OwnerQuerysetMixin`)

`OwnerQuerysetMixin` (defined in `horilla.contrib.core.mixins`) restricts FK / M2M `User` field choices on any `HorillaModelForm` based on the requesting user's permissions and active company.

### Permission-level queryset

| Condition | Queryset |
|-----------|----------|
| Superuser **or** holds `<app>.change_<model>` / `add_<model>` | All active users |
| Holds `<app>.change_own_<model>` / `add_own_<model>` | Requesting user + recursive subordinates (via `role.subroles`) |
| No matching permission | Requesting user only |

### Company scoping (added)

After the permission-level queryset is built, `OwnerQuerysetMixin` applies a company filter in this priority order:

1. **Edited object's company** — when `instance.pk` exists and the object has a `company` field.
2. **`request.active_company`** — set by `ActiveCompanyMiddleware`.
3. **`request.user.company`** — fallback to the user's own company.

If a company is resolved, `allowed_users = allowed_users.filter(company=company)` is applied, ensuring user-choice dropdowns never cross company boundaries regardless of the user's permission level.

Non-User relation fields whose related model has a `company` field are also filtered by the same resolved company.

### Hidden user fields and owner prefill

- A user field listed in the form's `hidden_fields` (the view hides it and fills it in, for example the owner of a new record) also accepts the current user, who may be outside the active company. `hidden_fields` is read only when it is a list, tuple, set or frozenset; on forms where it is still Django's `BaseForm.hidden_fields` method it is treated as empty. A user field that is shown is unchanged.
- When creating (not editing, form not bound), each field named in the model's `OWNER_FIELDS` is preselected with the current user if the field has no initial value and the user is in its queryset. A multiple-choice owner field gets a list.

---

## Ownership and field-permission helpers (`utils.py`)

Two functions in `horilla.contrib.core.utils` back most row/action permission checks
across list views, detail views, forms, and filterset mixins. Both are called once per
row/action rather than once per page, so both cache their result on the current
request (`get_current_request()`, from `horilla.contrib.utils.middlewares`) instead of
recomputing per call — the same request-cache convention used elsewhere in the
project (e.g. `custom_fields.utils.get_custom_field_definitions`).

### `get_allowed_user_ids(user)`

Returns the set of user PKs `user` is considered an owner for: themselves plus every
user in a subordinate role, resolved by loading the whole role tree for the user's
company in one query and walking it in memory (instead of a query per role). This is
the canonical ownership check consumed by `has_action_permission`'s `owner_field`
branch (see
[action_tags.md](../generics/templatetags/horilla_tags/action_tags.md)),
`OWNER_FIELDS`-based queryset filtration in `HorillaListView.get_queryset()` (see
[views/list.md](../generics/views/list.md)), and several forms/mixins.

Cached per request per `user.pk` on `request._allowed_user_ids_cache`, so a list page
that evaluates several `owner_field` actions across many rows computes the role
hierarchy once instead of once per action per row. Falls back to uncached behavior
outside a request (management commands, tests).

### `get_user_field_permission(user, model, field_name)`

Returns `"readonly"`, `"readwrite"`, or `"hidden"` for a given field, checking
user-level then role-level `FieldPermission` rows before falling back to
`model.default_field_permissions`. Used directly by `field_readonly_hidden_if(model,
field_name)` to build an action's `hidden_if` (e.g. hiding "Change Owner" when
`lead_owner` is readonly for the current user).

Cached per request per `(model, field_name, user.pk)` on
`request._field_permission_cache`, so the same field/model/user combination — evaluated
once per row on a list page — only queries `FieldPermission` once per request.

### `get_field_permissions_for_model(user, model)`

Bulk map of `{field_name: permission_type}` for a model (user rows override role
rows, then `default_field_permissions`). Used by `filter_hidden_fields` /
`get_editable_fields` when list columns, filters, and forms decide which fields
are visible.

Cached per request per `(model, user.pk)` on
`request._field_permissions_for_model_cache`, so repeated `filter_hidden_fields`
calls on the same list page only hit `FieldPermission` twice (user + role) once
per model/user, not once per caller.

Permission success/error messages for field and model permission updates use the
model's **`verbose_name`** / **`verbose_name_raw`** (not the raw model class name)
so admins see labels such as "Lead" instead of `Lead`.

---

## Extension hooks in core views

### Field-permission modal (`views/groups_and_permissions/base.py`)

`ModelFieldsModalView.get_extra_permission_fields(model, existing_permissions)` returns extra entries for the Roles / Users field-permission list for fields that aren't model columns (default `[]`). Each entry is a dict with `name`, `verbose_name`, `field_type`, `current_permission` and `is_mandatory`; `existing_permissions` maps field name to the saved permission. Saving needs no change — `FieldPermission.field_name` is free text and nothing validates it against `_meta`. An `_inherit_view` extension overrides the method (the Custom Fields app lists `cf_*` fields this way).

### Scheduled export (moved to the Mail app)

Scheduled exports live entirely in `horilla.contrib.mail`: the `ExportSchedule` model, its views, URLs and Celery tasks, and the column-picker and file-building code in `mail/export_schedule_provider.py`. Core keeps the generic export engine (`get_export_queryset`, `iter_export_rows`, `stream_export_to_*`) and `ExportView`. Mail adds the Schedule button and the scheduled list to the Export page through the `export_actions` and `export_footer` slots and a `ViewExtension` on `ExportView`.

The schedule modal's column picker and the Celery task that builds the emailed file are plain functions, so there is no view method to override. `ScheduleExportProvider` (`horilla.contrib.mail.export_schedule_provider`) is their extension seam (same pattern as `ExtraFieldsProvider`), resolved through `get_schedule_export_provider()`:

| Method | Default | Used by |
|--------|---------|---------|
| `get_extra_fields(model)` | `[]` | `build_schedule_modules_context` — extra `(label, name)` columns appended to a module's column picker |
| `export_model_data(model, export_format, user=None, queryset=None, selected_fields=None)` | the module's `export_model_data` | `generate_export_files` — an extension can add its columns to the file |

An empty or missing `selected_fields` means "all columns", including extra ones.

What moved in `abf7b33dc` (2026-12-14), and what stayed:

| Piece | Before | Now |
|-------|--------|-----|
| `ExportSchedule` model | `horilla.contrib.core.models` (table `core_exportschedule`) | `horilla.contrib.mail.models.ExportSchedule` (table `mail_exportschedule`); `core.models` no longer imports or exports it and `core/admin.py` no longer registers it |
| Views | `core/views/export_data.py` (`ExportScheduleModalView`, `ExportScheduleCreateView`, `ScheduleExportListView`, `ScheduleExportDeleteView`, `ScheduleExportDetailView`) | `mail/views/export_schedule.py`, same five classes, all still `htmx_required` + `core.can_view_horilla_export` |
| URL names | `core:schedule_modal`, `core:schedule_create`, `core:schedule_export_list`, `core:schedule_export_delete`, `core:schedule_export_detail_view` | `mail:schedule_modal`, `mail:schedule_create`, `mail:schedule_export_list`, `mail:schedule_export_delete` (`<int:pk>`), `mail:schedule_export_detail_view` (`<int:pk>`) |
| Celery tasks | `horilla.contrib.core.tasks.*` (about 560 lines) | `horilla.contrib.mail.tasks.process_scheduled_exports` and helpers (`mail/export_schedule_tasks.py`, imported by `mail/tasks.py` so Celery registers them). `core/tasks.py` keeps only `refresh_exchange_rates` and `run_event_listener` |
| Beat entry | `process-scheduled-exports` in `core/celery_schedules.py` | same entry (every 10 seconds) in `mail/celery_schedules.py`, pointing at `horilla.contrib.mail.tasks.process_scheduled_exports`; core's `HORILLA_BEAT_SCHEDULE` now holds only `refresh-exchange-rates` (hourly) |
| Permission strings | `core.view_exportschedule` ... | `mail.view_exportschedule` ... (codenames unchanged; the content type row was re-labelled from `core` to `mail` in place, so existing role, group, user and field permissions and notifications keep pointing at it) |
| Mail server | one global server for every schedule | each schedule stores `mail_server` (a `HorillaMailConfiguration`) and records `last_status` (`success` or `failed`), `last_error` and `last_attempt` |

Migrations (not tracked by git, add by hand): `mail.0011` adds the model to mail's state on the existing `core_exportschedule` table, `mail.0012` adds `mail_server`, `last_status`, `last_error` and `last_attempt`, `mail.0013` renames the table to `mail_exportschedule`, moves the `django_content_type` row to `mail` and re-points recycle bin rows (they store the model as text) to `mail.exportschedule`, and `mail.0014` assigns a default outgoing server to old schedules. `core.0019_remove_exportschedule` removes the model from core's migration state only (`SeparateDatabaseAndState`), so no table is dropped. Core does not depend on mail: the order comes from `run_before` on `mail.0014`, and without the mail app `core.0019` just drops the model from core's state. Run `migrate` once with `mail.0011` to `0014` and `core.0019` together; core needs `0017` and `0018` first.

How core and mail connect on the Export page (`core/templates/export/export_view.html`):

- The template renders `{% load_registered_html "export_actions" "export" %}` beside the Export button and `{% load_registered_html "export_footer" "export" %}` below the form (see [asset registry](../../registry/asset_registry.md)). `mail/registration.py` registers `inject_html/schedule_button.html` and `inject_html/schedule_section.html` for them.
- When nothing is registered for `export_footer` (the mail app is not installed) the page shows the **Quick Tips** panel instead, and the subtitle no longer mentions scheduling. Core therefore works the same without mail.
- `mail/view_extensions.py` defines `ExportViewExtension` with `_inherit_view = "horilla.contrib.core.views.export_data.ExportView"`; its `get_context_data` adds `scheduled_exports` (the signed-in user's schedules, newest first). `mail/apps.py` lists `view_extensions` in the modules it loads at startup.
- The Schedule button posts (`hx-post`, not `hx-get`) to `mail:schedule_modal` with `hx_include="[name=module], [name=export_format], [name^='expo_']"` (commit `9c78771ea`). With several modules the ticked column list is too long for a URL, so the GET request was refused and the modal never opened. `ExportScheduleModalView.post()` reads the Export page selection from the body; `get()` still opens a saved schedule by `id`, and GET parameters still work for a new one. Both call `render_modal(request, data, schedule_id=None)`. Posting without a module closes the modal with "Please select at least one module".
- The modal lists only usable outgoing servers (`ExportSchedule.is_usable_mail_server`: an active outgoing server that belongs to the schedule's company or to no company), preselects the saved one, else the company primary, else the oldest, and shows the Mail Configuration Required popup when no outgoing server exists. `ExportScheduleCreateView` rejects a missing server or one of another company, and a failed edit keeps editing the same schedule. `ExportSchedule.clean()` requires a usable server; `save()` does not, so the task can still save `last_status` for a legacy schedule that has no server yet.

Module map in the mail app: `export_schedule_provider.py` (`ScheduleExportProvider`, `get_schedule_export_provider`, `build_schedule_modules_context(module_names, saved_fields)`, `generate_export_files(module_names, export_format, user=None, fields_by_model=None)`, `export_model_data`, `get_content_type`), `export_schedule_tasks.py` (`process_scheduled_exports`, `should_run_schedule`, `check_frequency_match` for daily, weekly, monthly and yearly, `execute_scheduled_export(schedule_id)`, `record_export_failure`, `send_export_email`, `cleanup_old_schedules`) and `export_schedule_utils.py` (`ExportMailError`, `get_outgoing_mail_servers`, `get_default_export_mail_server`: company primary, else oldest, else global; `resolve_export_mail_server`: keeps a usable saved server, else the default; `build_mail_server_context`). The email goes out through the schedule's own mail server connection, and a failed run stores `last_status`, `last_error` and `last_attempt` on the schedule.

See [mail.md](../mail/mail.md) for the model fields, the frequency matching and the email sending.

### Export cell values (`views/export_data.py`)

`get_export_cell_value(obj, field_name, field, user)` builds one cell for the Export page and for scheduled exports:

| Field kind | Cell text |
|------------|-----------|
| Choice or country field | `get_<field>_display()` when the model has it |
| `ForeignKey` | `str(related)`, or an empty cell when the key is not set |
| `ManyToManyField` | `", ".join(str(item) for item in value.all())` |
| `datetime` | converted to the user's `time_zone`, then `strftime` with the user's `date_time_format` (default `%Y-%m-%d %H:%M:%S`) |
| `date` | user's `date_format` (default `%Y-%m-%d`) |

Since `f0071cb81` (2026-12-07) a foreign key is exported as `str(value)`, the text the list shows. Before, a related record with a `username` exported the username, so an Owner, Created By or Assigned To column showed `jdoe` instead of `John Doe`. Records without a username export as before. The export from a list view (`generics/views/toolkit/bulk_export.py`, `_get_export_cell_value`) uses the same rule. The same function guards values with `sanitize_export_value` (see Import wizard for the formula quote rule).

The remaining generic export code of this module is unchanged: `is_exportable_field`, `get_export_queryset(user, model)`, `get_model_by_name`, `ExportView`, `iter_export_rows`, `stream_export_to_csv`, `stream_export_to_xlsx`, `stream_export_to_pdf`.

Columns of a list export that are display methods (`status_col`, `related_object_col`, `meeting_link_col`) are resolved by `HorillaBulkExportMixin._match_selected_columns` through an optional model attribute `EXPORT_COLUMN_ALIASES` (display column to plain-text attribute); `Activity` declares `status_col` to `get_status_display`, `related_object_col` to `related_object` and `meeting_link_col` to `get_meeting_url_display`. The column keeps the table's label, a column with no alias that is still an attribute of the model is exported under its own name, table order is kept followed by other selected model fields in model order, and a column is exported once. See [generics bulk export](../generics/views/toolkit/bulk_export.md).

---

## Shift hour form (`forms/shift_hour.py`)

**`ShiftHourForm`** (`HorillaModelForm`) — create/update named shifts (main hours + two optional breaks + assigned users).

| Pattern | Value |
|---------|--------|
| **`field_order`** | Full list through `assigned_users` (used by **`reorder_shift_hour_form_fields`**, not `Meta.fields`) |
| **`Meta.fields`** | `"__all__"` |
| **`keep_on_form`** | `("company",)` — field stays on form; **`ShiftHourFormView.hidden_fields`** still hides it in the UI |
| **Runtime** | `__init__` adds per-day break `TimeField`s, hides blocks by `timing_type` / `break*_mode`, HTMX reload on toggles |

See [generics single-step `HorillaModelForm`](../generics/forms/single_step.md) for automatic `HORILLA_FORM_EXCLUDE`.

---

## Regional formatting

**My Settings → Regional Formatting** (`ReginalFormatingView`, `core:regional_formating`).

Users set date/time/language/currency display preferences on their user record. The page is designed so calendar extension apps can add fields (for example a date system) without forking the template.

| Piece | Role |
|-------|------|
| `RegionalFormattingForm` | `HorillaModelForm` with `fieldsets` for Date Time Format, Language and Time Zone, Currency |
| `formating_view.html` | Loops `form.get_fieldsets()` instead of hard-coded `{{ form.date_format }}` |
| `ReginalFormatingView` | Subclasses [`horilla.views.generic.FormView`](../../views/generic.md) and instantiates via `get_form_class()` so `_inherit_form` applies |

To inject a field after `date_format`:

```python
class RegionalFormattingFormExtension(FormExtension):
    _inherit_form = "horilla.contrib.core.forms.base.RegionalFormattingForm"
    fieldsets_insert = [("date_format", "date_system")]

    class Meta:
        fields_append = ("date_system",)
```

Display of those preferences still goes through `DateTimeFormatter` ([`_inherit_formatter`](../../extension/formatting/inherit.md)).

A company chooses the languages it offers. `limit_language_choices` keeps a user language field to that company's languages (or `settings.ALLOWED_LANGUAGES` when no company is passed). A language already saved on the record stays selectable, so re-saving does not clear it.

A user's preferred currency is limited to currencies of their company. `RegionalFormattingForm` clears the help text of every field.

### Currency management

**Settings → Currency** uses pluggable rate sources (`services/exchange_providers.py`, `services/exchange_rates.py`). A refresh can be scheduled. Each non-default currency keeps a dated rate history (`DatedConversionRate`), starting from its current rate. Admins are notified when a rate moves past the configured threshold. Currency management fields are not on the company create and edit forms.

- `MultipleCurrency.localized_currency_name` and `get_currency_display` return the currency name from the Babel data in the active language (English unchanged; a currency Babel does not know keeps its English name), so the currency settings follow the user's language.
- `MultipleCurrency.clean` rejects a currency the company already has ("This currency has already been added."), using the active company when the form does not set one. The model declares `IMPORT_UNIQUE_FIELDS = ("company_id", "currency")`, so import skips such rows too (see Import wizard).
- `AllRatesToday (ECB)` (`allratestoday`) is a built-in rate source: European Central Bank reference rates from a Frankfurter v1 compatible endpoint, with no key. It is registered with `priority=30` and without `in_auto`, so it appears in the Rate Source dropdown but is never tried by the Automatic option. Tests are in `core/test_exchange_providers.py`.
- The **Dated Exchange Rates** tab and panel render only when the company has more than one currency.
- `CompanyMultipleCurrency` picks the open tab on the server from the `X-Currency-Panel` request header, falling back to the `currencyPanel` cookie and then `settings`, and falls back to the currency list when Dated is not available. Edit, delete and refresh responses click `#tab-currency-view`; opening, editing or deleting a record that was already deleted shows "<Model> matching query does not exist.", closes the modal and refreshes the section.

---

## Import wizard (`views/import_data/`)

Settings → Import Data (`ImportView`, `ImportNavbar`, `ImportTabView`, `ImportDataView`) runs four steps: `ImportStep1View` (upload), `ImportStep2View` (field mapping), `ImportStep3View` (action and review), `ImportStep4View` (run and result). Helper views live in `aux_views.py`. The step views and most helper views need `core.can_view_horilla_import`. The wizard script is `static/core/assets/js/import_wizard.js`; it sets up each step after every HTMX swap and reads its text and URLs from data attributes.

| Piece | Behaviour |
|-------|-----------|
| Upload | A file with no data rows is rejected and the form is re-rendered with `file_error` under the file field; the saved file is removed |
| Mapping | Each field is listed with its file column and match status (`_map_badge.html`: Auto Mapped, Mapped, Not Mapped). Once step 2 has been submitted the saved mappings are final, so a cleared field is not refilled from the automatic guesses (kept as `auto_guess`). Text fields (`CharField`, `TextField`) are not checked for numbers, dates or emails; number, date, email, URL, boolean, foreign key and required checks stay |
| Skip errors | After validation fails, **Skip errors & continue** posts `skip_errors=1`; rows with those errors are skipped at import time and listed in the error report |
| Action step | Create, update, or create and update; the matching fields choice shows only when existing records can be updated |
| Review | Module name, readable matching field names, mapped fields out of those that can be mapped, and unused file columns (`get_field_verbose_names`, `get_unused_columns`, `count_importable_fields` in `base.py`) |
| Run | Integer and Decimal values that cannot be converted use the fallback value; the row fails only when there is no numeric fallback. If the bulk insert or update fails, rows are saved one by one in their own savepoints and only the failing rows are skipped ("Database error"). An import that reads zero rows is recorded as `failed` |
| Unique keys | For create-only and create-or-update, a model that defines `IMPORT_UNIQUE_FIELDS` has duplicate rows skipped, against existing records and earlier rows of the same file ("Record already exists (duplicate entry). Skipped.") |
| Result | Status title and message, created, updated and error counts, rows imported out of the total, the first 3 errors (each cut to 2 lines; the error report keeps the full text), import details and a What next section |
| Discard | `DiscardImportView` (`core:import_discard`, POST, 204) deletes the stored upload and clears `import_data` from the session when the user leaves the wizard. It only deletes files under `imports/` that no import history points to |

`sanitize_export_value` (`utils.py`) no longer prefixes plain signed numbers (`-5`, `+3`, `-1,200.50`) with the formula guard quote; anything that could be a formula is still prefixed.

### Changes in v1.20.0 (week of 2026-12-07): the import reads values like the create form

Commits `b783b1e8e` / `16d6db3a6` (2026-12-07) and `7ded235f9` (2026-12-11). Before them the import read every cell as plain text in one assumed format: a date-time without a zone was stored as UTC, dates such as `25 Oct 2006` were rejected, Excel empty cells were saved as the word `nan`, a CSV saved by Excel lost its first column, and a foreign key column had to hold the record name. The wizard code now has two new modules next to the step views.

| File | Role |
|------|------|
| `views/import_data/parsing.py` | File and cell reading, dates, times, time zones, numbers, booleans |
| `views/import_data/fk_matching.py` | The **Match by** choice and `FkMatcher`, which finds the related record |

#### Reading files and cells (`parsing.py`)

| Helper | Behaviour |
|--------|-----------|
| `is_csv_file(path)` | True when the name ends with `.csv` in any letter case. The upload check in `ImportStep1View` accepts `.csv` and `.xlsx` in any case ("Please upload a CSV or Excel (.xlsx) file"); `.xls` is no longer offered because it could not be read |
| `csv_encoding(full_path)` / `open_csv(full_path)` | Reads the file as `utf-8-sig` (so a BOM is dropped and the first column keeps its name); when that fails the file is read as `cp1252` with `errors="replace"` |
| `clean_cell(value)` | `None`, `NaN` and `NaT` become `""`; a pandas Timestamp becomes `datetime`; a whole float such as `5.0` becomes `5`; strings are stripped. Dates, times and booleans are kept. Excel empty cells are therefore empty, not `nan` |
| `cell_text(value)` | What a user would read: a `datetime` at midnight becomes an ISO date, other datetimes `YYYY-MM-DD HH:MM:SS`, dates and times ISO strings, everything else `str()` stripped |
| `import_timezone(user, company)` | Zone of the user's `time_zone`, then the company's, then the current Django zone |
| `parse_date(raw, user, company)` | Tries the user's `date_format`, then the company's, then `%Y-%m-%d`, `%m/%d/%Y`, `%d/%m/%Y`; a date with a time is accepted and cut to the date. Error: "Invalid date '<text>'. Use your date format or YYYY-MM-DD". Empty cell gives `None` |
| `parse_datetime(raw, user, company, tz)` | Tries `date_time_format` (user, company, then the fallback list that includes ISO `T`, 24 hour and AM/PM forms), then `datetime.fromisoformat`, then the date formats. A naive result is made aware in `tz` when given, else in `import_timezone`; a value that carries its own offset keeps it. Django stores it as UTC |
| `parse_time(raw, user, company)` | User then company `time_format`, then `%H:%M:%S`, `%H:%M`, `%I:%M:%S %p`, `%I:%M %p`, `%H:%M:%S.%f`. Error: "Invalid time '<text>'. Use your time format or HH:MM" |
| `parse_number(raw)` | Returns a `Decimal`. Accepts western `1,234.50`, european `1.234,50` and indian `12,34,567.89`; strips spaces, non-breaking spaces, currency symbols and other surrounding text; `1,234` with a three-digit group is read as thousands, `12,34` as a decimal comma; several dots are accepted only as thousands groups (`1.234.567`); booleans, NaN and infinity raise `ValueError("Invalid number ...")` |
| `parse_boolean(raw)` | `true/1/yes/on/t/y` and `false/0/no/off/f/n`, case-insensitive; empty gives `None`; anything else raises "Invalid boolean value ... Valid values are: true, false, 1, 0, yes, no, on, off" |
| `convert_value(field_type, raw, user, company, nullable, tz)` | Dispatch on `get_internal_type()` for the types in `CONVERTED_TYPES` (the integer family, `DecimalField`, `FloatField`, `BooleanField`, `DateField`, `DateTimeField`, `TimeField`); any other type returns `cell_text(raw)`. An integer must be whole ("Invalid whole number"). An empty boolean is `None` when the field is nullable, else `False` |

#### Time zone of the file (step 3)

`ImportStep3View.file_timezone_context(request, import_data, module, app_label)` supplies `show_file_timezone`, `file_timezone_choices` (`TIMEZONE_CHOICES`) and `selected_file_timezone` (default `UTC`). The question appears only when the model has a mapped `DateTimeField`. Allowed values are `UTC` (default, because files from other systems are usually UTC), `__user__` (the signed-in user's own zone) or any zone in `TIMEZONE_CHOICES`; any other posted value is stored as `UTC`. The zone suggested for "my time zone" is the user's `time_zone`, then the company's, then `UTC`, with the company taken from `get_active_company(request)` (the thread-local company the rest of the app uses, fixed in `7ded235f9`; before it read `request.active_company` and the user's company directly). Step 4 reads `import_data["file_timezone"]`, turns `__user__` into `None` (so `import_timezone` applies) and passes the zone to `convert_value` through `functools.partial(..., tz=file_tz)`; an invalid zone name falls back to UTC.

#### Match by for foreign key columns (`fk_matching.py`)

A foreign key column can hold the record's name, its ID, or another unique value. Step 2 shows a **Match by** select per foreign key field (`match_by_<field>` in the POST body, `match_by_options` in the template context); the value mapping partial (`fk_value_mapping_state` in `aux_views.py`, which reads `match_by_<field>` from the query string) recomputes the column's values when it changes, and the choice is stored as `import_data["fk_match_by"]`.

| Piece | Behaviour |
|-------|-----------|
| Constants | `DISPLAY = "__str__"` (default, labelled Name), `ID = "pk"` (labelled ID); statuses `ok`, `missing`, `ambiguous` |
| `match_by_options(related_model)` | Name and ID, then each field named in the related model's `IMPORT_MATCH_FIELDS` that exists, is concrete, is not the primary key or a relation, and is not just a copy of `str(record)` on a sample of 20 records. A model without `IMPORT_MATCH_FIELDS` offers only Name and ID |
| `valid_match_by(model, value)` | The value when it is one of the offered options, else Name. Posted values are therefore never trusted |
| `FkMatcher(related_model, match_by, choices=None)` | Builds an index on first use. Name keys ignore case, spacing, `_` and `-` (`_name_key`); IDs normalise `5`, `"5"` and `"5.0"` to `5` (`_id_key`); other fields compare text without case or extra spaces. `resolve(file_value)` returns `(pk, status)`; two records that share a key give `ambiguous`; empty text gives `missing` |

Models declare the extra fields next to their other import attributes:

| Model | Attribute |
|-------|-----------|
| `HorillaUser` (`core/models/user.py`) | `IMPORT_MATCH_FIELDS = ("username", "email")` |
| `Account` | `IMPORT_MATCH_FIELDS = ("name")` |
| `Contact`, `Lead` | `IMPORT_MATCH_FIELDS = ("email")` |

`IMPORT_MATCH_FIELDS` is iterated field by field, so it must be a tuple or list. `("name")` is a plain string, and iterating it yields single characters that are not fields, so for Account, Contact and Lead the declared extra option is not offered today and only Name and ID appear; write `("name",)` and `("email",)` to enable them.

Automatic mapping on step 1 (`auto_map_fk_field(field, file_values, match_by)`) uses the matcher, and falls back to approximate name matching (`find_best_fk_match`) only when matching by name finds nothing. An ambiguous value is never auto mapped. Changing Match by on step 2 clears the hand-picked `fk_mappings` of that field and recomputes `auto_fk_mappings`. A file value is keyed with `value_key` (`horilla.utils.text`, see [text utilities](../../utils/text.md)) in `fk_mappings`, `choice_mappings` and the `import_key` template filter (`generics/templatetags/horilla_tags/field_filters.py`), not with `slugify`, so values in Malayalam, Arabic or Chinese no longer collapse into one key, and `1.0` no longer collides with `10`.

At run time (step 4) a value that was not picked by hand is looked up with `FkMatcher`, cached per value, and:

| Outcome | Row result |
|---------|-----------|
| Found | the related record is set |
| No match and the cell has text | error `Foreign key '<label>': No matching record found for '<value>'`, also when the field can be empty (before, it was silently dropped) |
| Two records match | error `... matches more than one record. Match by ID or another unique value` |
| Empty cell, field required, no fallback | `Foreign key '<label>': Required field cannot be empty` |
| Empty cell, field can be empty | allowed, the field is left empty |

#### Permissions, company and mapped fields (step 4)

- `ImportStep4View.post` requires the module to be registered for import (`FEATURE_REGISTRY["import_models"]`, matched by class name and app label) and `<app>.add_<model>`. Import options `2` (update only) and `3` (create or update) also need `<app>.change_<model>`; the review page then renders `error_message` "You do not have permission to change existing records, so you cannot import with the update options. Choose "create only" or ask for the change permission." Before, adding was enough to update.
- `ImportHistory.company` and every created record use `get_active_company(request)`. Update lookups add `filter(company=company)` when the model has a company field, so an update finds only the active company's records even when the manager shows all companies, and `_update_instance` never moves a record to another company (it sets the company only when the record has none).
- Only fields the mapping screen offers can be written. `process_import` drops anything not in the model's fields or in `get_import_excluded_fields(model)` from `field_mappings`, `replace_values`, `fk_mappings` and `choice_mappings`, so a crafted request cannot set `id`, `created_by`, `created_at`, `company` and so on. Step 2 does the same filter against its own field list. `get_import_excluded_fields` is the shared `IMPORT_EXCLUDED_FIELDS` plus the `exclude_fields` option of the `import_data` feature (see [feature registry](../../registry/feature.md#feature-options)).
- Limits: `IMPORT_MAX_FILE_SIZE_MB` (default 10, checked on upload: "The file is larger than N MB. Split it and import it in parts."), `IMPORT_MAX_ROWS` (default 10000, a larger file raises a `ValueError` asking to split it), and `MAX_UNIQUE_VALUES = 2000` distinct values kept per column for the value mapping screen. Read the two settings with `getattr(settings, ..., default)`; they are not defined in `base.py`.

#### Saving and validation

| Topic | Behaviour |
|-------|-----------|
| Saving | Each new record is saved with `obj.save()` inside its own `transaction.atomic()`, like the create form, so signals, audit history and custom `save()` run. A model sets `IMPORT_BULK_CREATE = True` to keep the faster `bulk_create` (and `bulk_update` for updates); if the bulk insert fails the rows are saved one by one and only the failing rows are skipped. Updates use `save(update_fields=...)` grouped by the set of changed fields |
| Form-like checks | `_validation_message(instance, model, field_metadata, relaxed_fields, only_fields)` calls `instance.clean_fields(exclude=...)` for the fields the file provided (length, email, URL, choices). Foreign keys and the system fields (`id`, `company`, `created_by`, `updated_by`, `created_at`, `updated_at`, `is_active`, `additional_info`) are not checked. A failure becomes `Row N: <label>: <message>` |
| Required overrides | `ImportStep4View.get_required_overrides(model)` returns `{}` in core; the Custom Fields extension (`field_management/extensions/custom_fields_import.py`) supplies the company's field-requirement overrides. An override that makes a field optional puts it in `relaxed_fields` (skipped by `clean_fields`) and sets its `blank`/`null` metadata, so the import enforces what the forms enforce |
| Choices | Any field with `choices` is matched against the choice values (not only `CharField`), grouped choices work (`flatchoices`), and an invalid value reports the valid choices |
| Match fields | Text match fields (`CharField`, `EmailField`, `TextField`) are compared without case and surrounding spaces (`Lower` annotation, `_match_value`). In create-only mode a duplicate of an earlier row of the same file is reported ("Duplicate of an earlier row in this file with the same matching values. Skipped in create-only mode.") |
| Blank cells | On update, a blank cell keeps the value the record already has (`skip_fields=blank_cells`), unless a fallback value is set |
| Unreadable numbers and dates | Use the fallback value when one is set; otherwise the row fails with `Field '<label>': Cannot convert '<value>'. <reason>` |
| Registered model decides the app | `get_app_label_for_model` prefers the registered import model, so a class name used in two apps no longer picks the wrong one |

Tests: `core/tests/test_export_models.py` (`ImportModelListTests`) checks which models are registered for import (the team, customer and partner roles are in, Report Folder is out, Report stays in).

---

## Inline company, branch, user and profile details

Company, branch, user and My Profile details use [inline Edit Details](../generics/views/details.md#edit-details-one-record). Sections come from the form's `fieldsets` and render read-only until Edit Details. A save reloads the page so the navbar, name and avatar match the new values.

### Company details tab (`CompanyDetailsTab`)

`HorillaInlineEditMixin` with `CompanyDetailsInlineForm`. Fieldsets are Branch Information, Address and Localization. The object is the active company, or the user's company. `after_save` still sends `company_created` with `is_new=False`. Saving a new company puts it in the header immediately, including when the stage-setup modals are closed.

### Branch detail

`BranchDetailView` is the shell. `BranchDetailNavbar` (`HorillaInlineEditNavMixin`) and the content view render the branch sections or the inline form. Routes: `branch_detail_nav`, `branch_details_content`, `branch_details_edit`.

### User detail and My Profile

`UserDetailView` loads `UserDetailNavbar` and `UserDetailTabView` (Details and Login History). `UserDetailsTab` uses `UserDetailsInlineForm` (Personal Information, Address, Work Info, Localization). Company is read-only in Work Info, and the last login time sits above the sections. `MyProfileView` uses the same form and mixins and always edits the signed-in user. Both keep `can_view_profile` and `can_change_profile`. Inline edit forms mark required field labels with the red asterisk, and saving a branch (`BranchDetailContent.on_saved`) returns `ScriptResponse(reload=True, msgs=True)` so the success toast shows; the Branches page includes `messages.html`.

---

## Smaller behaviours

- `RecycleBin.get_model_display_name()` returns the title-cased `verbose_name` of the deleted record's model (`apps.get_model(self.model_name)`), and keeps the older class-name based result when the model cannot be found (`LookupError`, `ValueError`).
- The kanban group-by choices built in `models/filters.py` skip fields with `editable=False`.
- The change password form lists form and field errors as bullets. Core forms and settings templates (import, permissions, password, dated rates, fiscal year, change company) use the shared error box tag, and the Dated Conversion Rates form marks Start Date and each currency rate as required.

---

## Tests (`core/tests/`)

Commit `955ceee4f` (2026-12-08) moved the seven core test files into a `tests` package (`__init__.py` added), documented every test class and method with a one-line docstring, and fixed three things that depended on file location: `test_onboarding.py` now imports `horilla.contrib.core.models` and `horilla.contrib.core.onboarding` instead of relative modules, the test that scans the project for a second way to read the active company takes the project root four folders above the file, and the holiday tests read `core/load_data` one folder up. The classes that register themselves on definition (`HiddenLink`, `OffLink`, `HelpLink`, `PanelLink`) carry a pylint disable for `unused-variable`.

| File | Test classes |
|------|--------------|
| `tests.py` | `WaitTargetTests`, `WaitForDbCommandTests`, `LoginLogoutPageDefaultsTests`, `StateLabelTests`, `HeaderMenuTests`, `GetActiveCompanyTests`, `ActiveCompanySingleReaderTests`, the shift hour tests (`ShiftHourBreakValidationTests`, `ShiftHourHalfFilledDayTests`, `ShiftHourSameHoursRequiredTests`, `ShiftHourListColumnWidthTests`), the holiday tests (`HolidayValidationTests`, `HolidayFieldHelpTests`, `HolidayRecurrenceTextTests`, `HolidayDateClashTests`, `HolidayDemoDataTests`, `HolidaySearchDropdownTests`, `UserHolidaySearchDropdownTests`, `HolidayImportActionTests`, `HolidayImportWindowTests`) and `AddCustomPermissionsTests` (added by PR 124) |
| `test_auth_limits.py` | `SecretKeyTests`, `ClientAddressTests`, `LoginLockoutTests` |
| `test_availability.py` | `AvailabilityHelperTests`, `AvailabilitySelectTests` |
| `test_export_models.py` | `ExportModelListTests`, `ImportModelListTests` (it no longer imports `ExportSchedule`) |
| `test_onboarding.py` | `RegistryIsIndependentOfAppsTests`, `RegistryCollectionTests`, `TitleDefaultTests`, `PermissionDefaultTests`, `DefaultIsDoneTests`, `CoreStepsTests` |
| `test_protected_media.py` | `ProtectedMediaTests` |

The scheduled export tests are no longer in core: they live in `horilla/contrib/mail/test_export_schedule.py`. Eight other apps made the same move on 2026-12-08 (`3cda0afaf`, `404a46316`); see [coding rules](../../../coding_rule.md#tests-live-in-a-tests-package).

---

## Typical extension tasks

1. **Add a new secured model** — extend `HorillaCoreModel`, add `CompanyFilteredManager`, set `OWNER_FIELDS` / `CURRENCY_FIELDS` as needed, then **`register_model_for_feature`** in your app’s `registration.py`.
2. **Add a settings screen** — `@settings_menu.register` class in your app’s `menu.py` mirroring [Menu/settings_menu.md](Menu/settings_menu.md) patterns.
3. **React to company currency change** — connect receiver to `company_currency_changed` in your `signals.py`.

---

## Related documentation

- Contrib umbrella README: [../README.md](../README.md)
- Cross-app utilities (thread local, queryset helpers): [../utils/utils.md](../utils/utils.md)
- DateTimeFormatter: [../generics/formatting/datetime.md](../generics/formatting/datetime.md)
- Form extensions: [../../extension/forms/inherit.md](../../extension/forms/inherit.md)

## Changes in v1.21.1 (week of 2026-12-28)

- The Shift Hour form narrows `assigned_users` only by a company id within the database integer range; a larger one is reported as an invalid company instead of raising `OverflowError` on SQLite.
- Messages in the core views are translatable: pass values through `%(name)s` placeholders, not f-strings inside `_()`.
