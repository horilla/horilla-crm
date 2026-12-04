# Horilla Core app — deep dive index (`horilla.contrib.core`)

The **core** app is the largest contrib module: authentication helpers, **multi-company tenancy**, **roles & permissions**, **menus**, **HorillaContentType**, **signals**, **middleware**, **demo data**, and **REST** surface for branches, currencies, users, etc.

This page is an **index and orientation**. Detailed topics live in focused files under `docs/horilla/contrib/core/`.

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

| Page | Permission |
|------|------------|
| Roles and Permissions menu item (`GeneralSettings`) | any of `auth.view_permission`, `auth.view_group`, `auth.change_permission`, `auth.change_group` (the same any-of list the role and permission views use). The `has_perm` template tag and `get_settings_menu` accept a list or tuple, see [settings_menu.md](../../menu/settings_menu.md) |
| About System (`VersionInfotemplateView`, menu item `AboutSystemSettings`) | `core.can_view_horilla_about_system` ("Can View About System", on `HorillaAboutSystem`). It used to show for `core.view_recyclebin`, and the view had no check |
| Multiple currency settings (`CompanyMultipleCurrency.post`, Change Default Currency navbar action, and the views that change currencies and rates) | `core.change_multiplecurrency` only. `core.change_company` is no longer needed. The page no longer hides content from view-only users: the enable switch (`_currency_toggle.html`) and default currency select (`_currency_select.html`) show disabled when the user lacks `core.change_multiplecurrency` |
| Shift hours | follow the business hour permissions: the list needs `core.view_businesshour`, the delete view `core.delete_businesshour`. `ShiftHourListView.owner_filtration = False` and `ShiftHourDeleteView.check_delete_permission = False` so the shift hour model's own permissions are not also required |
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

The `HolidaySettings` My Settings menu entry declares `perm = ["core.view_holiday", "core.view_own_holiday"]` to keep menu visibility consistent with the view guard.

`Holiday.clean()` attaches each message to the field it is about. A recurring holiday must have a frequency, and the weekly, monthly, and yearly options are checked on their own fields. A date range that is already a holiday for the same people is refused (`clash_problem`): all users, or the named users.

### Shift Hours (`views/user_shift_hours.py` + `menu.py`)

`ShiftHourSettings` is a My Settings entry (`order = 5`, title **Shift Hours**, `core:user_shift_hour_view`). It has no `perm`, so the link shows for a signed-in user.

`UserShiftHourView` uses `my_settings_list_shell.html` (`view_id = "user-shift-hour-view"`). `UserShiftHourListView` lists the shift hours assigned to the current user. The company Shift Hours form (`forms/shift_hour.py`) checks breaks and a day that is only half filled, and shows each error on that field.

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

### Scheduled export (`views/export_data.py`, `tasks.py`)

The schedule modal's column picker and the Celery task that builds the emailed file are plain functions, so there is no view method to override. `ScheduleExportProvider` is their extension seam (same pattern as `ExtraFieldsProvider`), resolved through `get_schedule_export_provider()`:

| Method | Default | Used by |
|--------|---------|---------|
| `get_extra_fields(model)` | `[]` | `build_schedule_modules_context` — extra `(label, name)` columns appended to a module's column picker |
| `export_model_data(model, export_format, user=None, queryset=None, selected_fields=None)` | the task's `export_model_data` | `generate_export_files` — an extension can add its columns to the file |

An empty or missing `selected_fields` means "all columns", including extra ones.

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

- `MultipleCurrency.clean` rejects a currency the company already has ("This currency has already been added."), using the active company when the form does not set one. The model declares `IMPORT_UNIQUE_FIELDS = ("company_id", "currency")`, so import skips such rows too (see Import wizard).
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
