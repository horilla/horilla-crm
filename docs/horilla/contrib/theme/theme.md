# Horilla Theme App

This app manages dynamic color themes in Horilla and applies them per company.

## What This App Does

- Stores complete Tailwind color palettes in the database.
- Lets each company select a theme.
- Applies selected colors dynamically in UI templates.
- Injects theme config scripts/styles into `index.html` and `login.html`.
- Seeds built-in themes after initial migration.

## App Startup (`apps.py`)

`ThemeConfig` extends `AppLauncher` and auto-imports:

- `menu`
- `signals`
- `registration`

This ensures menu registration, signal handlers, and HTML asset registration are loaded when the server starts.

## Settings Menu Registration (`menu.py`)

`ThemeSettings` is registered with `@settings_menu.register` to show Theme Manager in Settings.

- Title: uses `ThemeConfig.verbose_name` (Theme Manager)
- Icon: `/theme/assets/icons/theme.svg`
- Item URL: `theme:color_theme_view`
- Permission: `theme.view_companytheme`

## Permissions (`views.py`)

The Theme page follows the Company Theme permissions only; no permission on `HorillaColorTheme` is needed.

| Part | Permission |
|------|------------|
| Theme menu entry and `ThemeView` | `theme.view_companytheme` |
| `ChangeThemeView` (choose a theme) | `theme.change_companytheme` (`add_companytheme` is no longer accepted) |
| `SetDefaultThemeView` (Set as Default) | `theme.change_companytheme` (no longer `add_horillacolortheme`). The default is global, so it also sets the login page theme for every company |

`theme_cards.html` shows the choose form and the Set as Default button only with `change_companytheme`.

## Theme id validation and error responses (changed in v1.20.0, commit `45751c9d8`)

`ChangeThemeView` (`theme:change_theme`, `change-theme/`) and `SetDefaultThemeView` (`theme:set_default_theme`, `set-default/`) both read `theme_id` from the POST body. They used to pass it straight to `get_object_or_404`, so a non-numeric value raised `ValueError` and an unknown theme raised `Http404` that the catch-all `except Exception` turned into a 500-style error message. The error text also did not show at once.

Order of checks in both views (each failure calls `_error_response(request, message, status)`):

| Check | Message |
|-------|---------|
| `theme_id` missing or empty | "Theme ID is required" (400) |
| `theme_id` not a plain ASCII integer that fits the id column: `theme_id.isascii() and theme_id.isdigit() and int(theme_id) <= 2**63 - 1` fails (letters, signs, spaces, non-ASCII digits, huge numbers) | "Invalid theme ID" (400) |
| no active company (`get_active_company`) | "No active company found" (400) |
| `get_object_or_404(HorillaColorTheme, pk=theme_id)` raises `Http404` (valid number, no such theme) | "Theme not found" (404) |
| any other exception | the exception text (`ChangeThemeView`) or "An error occurred while setting the default theme: <error>" (`SetDefaultThemeView`) (500) |

`Http404` is now imported from `horilla.web` and caught before the generic handler, so a missing theme is no longer reported as a generic error.

**Error response.** Both views' `_error_response` now do `messages.error(request, message)` and return `ScriptResponse(reload=True, msgs=True)`, which reloads the content **and the messages area**. Before, `ChangeThemeView` reloaded the content only, and `SetDefaultThemeView` re-rendered the theme cards with an error status, which HTMX does not swap, so the message appeared only after a manual page reload. The `status` value passed to `_error_response` is not used by the response any more; it only documents the failure class.

Example: posting `theme_id=abc` or `theme_id=99999999999999999999` shows "Invalid theme ID"; posting `theme_id=424242` with no such theme shows "Theme not found".

## Theme Models (`models.py`)

### `HorillaColorTheme`

Stores a full color system:

- Primary: `primary_50` ... `primary_900`
- Dark: `dark_25` ... `dark_600`
- Secondary: `secondary_50` ... `secondary_900`
- Surface: `surface` (supports `#RRGGBB` or `#RRGGBBAA`)

Also includes:

- `is_default` to mark login/default theme.
- Atomic save logic to enforce only one default theme.
- `get_default_theme()` helper for fallback.

### `CompanyTheme`

Stores selected theme per company using FK to `HorillaColorTheme`.

- `get_theme_for_company(company)` returns:
  - company theme, if set
  - otherwise default fallback theme

## HTML Injection Registration (`registration.py`)

Registers template fragments into `head_end` slot:

- `inject_html/tailwind_dynamic_config.html` (main app pages)
- `inject_html/tailwind_dynamic_config_login.html` (login page only)
- `inject_html/tailwind_dynamic_config_mobile.html` (phone layout, `page="mobile"`):
  the first of the two for a signed-in user, the second on the phone's login page

## Dynamic Tailwind Injection

### Main App (`tailwind_dynamic_config.html`)

- Reads active company theme from request context:
  `request.active_company.companytheme_set.first.theme`
- Builds `window.tailwind.config.theme.colors` dynamically.
- Sets CSS variables for app-specific UI parts (split-view, timeline, calendar, etc.).
- Sets `--theme-accent` and `--theme-accent-hover` (primary 600 and 700) for
  stylesheets that Tailwind does not build. Use them with a fallback:
  `var(--theme-accent, #e54f38)`.
- Applies SVG filter/hue adjustment based on selected primary color.

### Login (`tailwind_dynamic_config_login.html`)

- First checks `localStorage.lastActiveTheme` (set during logout).
- Falls back to default theme provided by login context signal.
- Injects same dynamic Tailwind color map for login page.

## Template Integration Points

### `templates/index.html`

Uses registered head-end templates:

```django
{% load_registered_html "head_end" as head_end_html %}
{% for tpl in head_end_html %} {% include tpl %} {% endfor %}
```

### `templates/login.html`

Uses page-scoped head-end templates:

```django
{% load_registered_html "head_end" "login" as head_end_html %}
{% for tpl in head_end_html %} {% include tpl %} {% endfor %}
```

## Signals (`signals.py`)

### Built-in themes seeding

- `create_default_themes` exists to seed `THEMES_DATA` when the theme app’s **initial** migration runs; the **`@receiver(post_migrate, ...)` decorator is currently commented out** in `signals.py`.
- Use the management command **`create_default_themes`** (`horilla/contrib/theme/management/commands/create_default_themes.py`) to seed palettes in environments where automatic post-migrate seeding is not wired.

### `pre_logout_signal` -> save active theme to localStorage payload

- Reads current company theme.
- Returns `("lastActiveTheme", theme_data_dict)` for frontend persistence.

### `pre_login_render_signal` -> add login theme context

- Adds `context["theme"] = HorillaColorTheme.get_default_theme()`.
- Lets login page render with default/custom configured theme.

## Dark theme

`static/assets/css/dark.css` applies the active theme colours to outline buttons and badges, as well as filled primary controls.

## Data Source for Built-in Themes

`utils.py` contains `THEMES_DATA`, a list of predefined palettes used for initial seeding.

## Typical Flow

1. Server starts -> app auto-imports `menu`, `signals`, `registration`.
2. After first migrate **or** running **`create_default_themes`** → default `HorillaColorTheme` rows exist.
3. User opens app -> company theme is injected into Tailwind config.
4. User logs out -> active theme stored as `lastActiveTheme`.
5. Login page loads -> theme restored from localStorage or default theme.
