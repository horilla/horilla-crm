# Holidays (`horilla.contrib.core` — `Holiday`, My Holidays)

Holidays are not a separate app: the model, the settings screens and the My Settings page live in `horilla.contrib.core` (`models/holidays.py`, `views/user_holidays.py`, URL names in the `core` namespace). This page documents the Holiday model's save and validation rules and the **My Holidays** page, including the changes of v1.20.0 (week of 2026-12-07, commits `125b71ad8` and `3931013bb`). The core agent's pages cover the rest of core.

## `Holiday` model (`core/models/holidays.py`)

`Holiday(HorillaCoreModel)`, `ordering = ["-start_date"]`, `OWNER_FIELDS = ["specific_users"]`.

| Field | Notes |
|-------|-------|
| `name` | `CharField(255)` |
| `start_date`, `end_date` | `DateTimeField` |
| `all_users` | boolean; true = company holiday ("Company Holiday") |
| `specific_users` | M2M to the user model, `related_name="holidays"`; used when `all_users` is false ("Personal Holiday") |
| `is_recurring`, `frequency` | `weekly`, `monthly` or `yearly` |
| weekly | `recurs_every_weeks` (default 1), `weekly_days` (`MultiSelectField` of `DAY_CHOICES`) |
| monthly | `monthly_repeat_type` (`day_of_month` "On Day" / `weekday_of_month` "On the"), `monthly_day_of_month`, `monthly_interval` (default 1), `monthly_day_of_week`, `monthly_week_of_month` |
| yearly | `yearly_repeat_type` (`day_of_month` / `weekday_of_month`), `yearly_month` (`MONTH_CHOICES`), `yearly_day_of_month`, `yearly_day_of_week`, `yearly_week_of_month` |

Limits shared by `clean()` and the form's number inputs: `YEAR_RANGE = (1900, 2100)`, `MAX_DURATION_DAYS = 366`, `WEEKS_INTERVAL_RANGE = (1, 52)`, `MONTHS_INTERVAL_RANGE = (1, 12)`, `DAY_OF_MONTH_RANGE = (1, 31)`, `WEEK_OF_MONTH_RANGE = (1, 5)`.

### `save()` and the Created By / Updated By fix (commit `125b71ad8`)

```python
def save(self, *args, **kwargs):
    self.full_clean(exclude=["created_by", "updated_by"])
    super().save(*args, **kwargs)
    if not self.all_users:
        self.business_hours.clear()
```

`Holiday.save()` runs `full_clean()` before saving. `created_by` and `updated_by` come from `HorillaCoreModel`, which declares them `null=True` but **not** `blank=True`, and fills them in `save()` from the current request's user (`_thread_local.request`). A holiday saved with no request, such as demo data or an import, therefore had neither set, and `full_clean()` rejected it with "This field cannot be blank". Worse, a holiday created that way failed every later save in the same way, so it could not be edited.

Now `full_clean` skips those two fields. Every other field is still validated, including the date and company rules. The base model still sets both fields whenever there is a user, so holidays created from the app are unchanged. After saving, a holiday that is **not** for all users is cleared from every business hour (`business_hours.clear()`), because business hours only take holidays for all users.

### Validation (`clean()`)

All messages are attached to the field they are about (a `ValidationError` dict), so forms show them under the field and the API or admin can tell which field it is.

- Dates (`_date_problems`): each year must be within 1900-2100; end date cannot be before the start date; a holiday cannot last more than 366 days. Equal start and end is allowed.
- Recurring: a frequency is required. Weekly needs at least one weekly day and `recurs_every_weeks` between 1 and 52. Monthly with `day_of_month` needs a day 1-31 and, when set, an interval 1-12 (blank means every month); `weekday_of_month` needs a weekday and a week of month 1-5; any other type is "Please select a valid monthly repeat type.". Yearly needs `yearly_month`; with `day_of_month` the day must exist in that month (29 February is accepted, since 2024 is used as the reference leap year; 30 February is not); with `weekday_of_month` a weekday and week 1-5.
- Date clash (`clash_problem(company_id, start_date, end_date, all_users, user_ids=(), exclude_pk=None)`): only checked in `clean()` for `all_users` holidays and only when there is no date problem. Company holidays are unique per local start and end **date** within the company, regardless of name ("`<name>` is already a holiday for all users on these dates."). Personal holidays are unique per date for each user ("`<name>` is already a holiday on these dates for `<users>`."), but the model cannot see the M2M users before save, so the form and the API call `clash_problem` with the users they were given. A company holiday and a personal one may share dates.

`get_recurrence_description()` returns plain words, for example "Every 2 weeks on Saturday and Sunday", "On the 22nd of every month", "On the 2nd Monday of July every year", or "Not a recurring holiday". `holiday_type()` returns "Company Holiday", "Personal Holiday" or "No Users specified".

URL helpers: `get_edit_url` -> `core:holiday_update_form`, `get_detail_url` -> `core:holiday_detail_view`, `get_delete_url` -> `core:holiday_delete_view`, `get_user_detail_url` -> `core:user_holiday_detail`, `get_bh_readonly_detail_url` -> `core:business_hour_holiday_readonly_detail`.

## My Holidays (`core/views/user_holidays.py`)

My Settings page showing the holidays that apply to the signed-in user.

| URL name | Path | View |
|----------|------|------|
| `core:user_holiday_view` | `user-holiday-view/` | `UserHolidayView` (`HorillaView`, template `settings/my_settings_list_shell.html`) |
| `core:user_holiday_nav` | `user-holiday-nav/` | `UserHolidayNavbar` ("My Holidays", "View the holidays that apply to you.") |
| `core:user_holiday_list` | `user-holiday-list/` | `UserHolidayListView` |
| `core:user_holiday_detail` | `user-holiday-detail/<int:pk>/` | `UserHolidayDetailView` |

### One rule for the list and the detail modal (commit `3931013bb`)

The list shows only holidays that apply to the user, and only to a user with `core.view_holiday` or `core.view_own_holiday`. The detail modal used to have **neither** rule: no permission check and a read from the whole holiday table, so anyone who could reach the modal address could open any holiday by its id, including holidays assigned only to other users. It now follows the same rule as the list:

| View | Permission | Queryset |
|------|------------|----------|
| `UserHolidayView` | `permission_required_or_denied(["core.view_holiday", "core.view_own_holiday"], wrapper_id="user-holiday-view")` | n/a |
| `UserHolidayListView` | `get_queryset()` calls `super().get_queryset()` (keeps search, field search and sort), then keeps `Q(all_users=True) \| Q(specific_users=user)` with `.distinct()` when the user has either view permission, else `.none()`. `owner_filtration = False` skips the generic permission-based record filter. With `store_ordered_ids` the ordered pks are stored in the session for the detail modal's navigation | the user's holidays |
| `UserHolidayDetailView` | **new:** `permission_required_or_denied(["core.view_holiday", "core.view_own_holiday"], modal=True)`, so a user without either sees the permission denied modal | **new:** `get_queryset()` = `super().get_queryset().filter(Q(all_users=True) \| Q(specific_users=user)).distinct()` |

A holiday outside that set (for example one assigned only to other users) is therefore not found and cannot be opened by id. All of the views are HTMX only (`htmx_required`) and require login.

List columns: Name, Start Date, End Date, Recurring, Holiday Type (`holiday_type`); clicking the name opens `{get_user_detail_url}?instance_ids=<ordered ids>` in `#detailModalBox`. Detail modal: title "Details", header name with `get_avatar` (ui-avatars image), body Start Date, End Date, Specific Users (`specific_users_enable`, "All users are included" / user pills / "No Users specified") and Recurring (`get_recurrence_description`).
