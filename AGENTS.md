# AGENTS.md

Instructions for AI coding agents working on Horilla CRM, a Django + HTMX CRM.
People should start with [README.md](README.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

## Setup

Python 3.12 or later; Docker and `.python-version` use 3.13. Run from the repository root:

```bash
pip install -r requirements.txt
python manage.py makemigrations   # see "Migrations" below
python manage.py migrate
python manage.py runserver
```

- No `.env` is needed for development. The database defaults to SQLite, and a secret key is generated into `.secret_key`.
- `.env.example` is written for Docker Compose: its hosts `db` and `redis` do not resolve outside it.
- Redis (default `127.0.0.1:6379`) is needed for WebSockets and Celery, not for the tests.
- `make dev` runs the full stack in Docker: PostgreSQL, Redis, Celery worker and beat.

## Tests

The runner is Django's own (`manage.py test`), not pytest. Targets are dotted module paths, not file paths.

```bash
# One test file
python manage.py test horilla_crm.leads.tests.test_convert_permission

# One test case
python manage.py test horilla_crm.leads.tests.test_convert_permission.LeadConvertPermissionTests.test_convert_permissions_exist

# One app
python manage.py test horilla_crm.leads

# Everything (slow)
python manage.py test
```

Every run first builds a test database, which takes about a minute even for a single test. Run the narrowest target that covers your change.

Put tests in `<app>/tests/` and use absolute imports in them.

## Checks

```bash
python manage.py check
python manage.py makemigrations --check --dry-run

pip install pre-commit                      # not in requirements.txt
pre-commit run --files path/to/changed.py   # black, isort, whitespace, YAML
```

Do not run `pre-commit run --all-files` in a feature change; it can touch unrelated files. No type checker is configured. `.pylintrc` holds the pylint settings.

## Layout

| Path | Contents |
|------|----------|
| `horilla/` | Platform: settings, URLs, and wrappers around Django (`db`, `web`, `urls`, `shortcuts`, `utils`, `auth`) |
| `horilla/contrib/` | Shared apps: `core`, `generics`, `mail`, `activity`, `dashboard`, `reports`, `process`, `workflow`, ... |
| `horilla/extension/` | Lets one app extend another app's models, forms, lists and views |
| `horilla_crm/` | CRM apps: `leads`, `contacts`, `accounts`, `opportunities`, `campaigns`, `forecast`, `scoring_rules` |
| `booking/`, `calls/`, `horilla_jalali/` | Standalone apps built on the platform |
| `templates/`, `static/` | Project-wide templates and assets; apps also have their own |
| `docs/` | Developer docs that mirror the source tree. Read the page for the app you are changing |

Dependencies go one way: `horilla_crm` imports from `horilla`, and `horilla` must not import from `horilla_crm`.

Settings load in this order: `horilla/settings/base.py`, `horilla_apps.py` (CRM apps), `local_settings.py` (per-install overrides).

## Code rules

[docs/coding_rule.md](docs/coding_rule.md) is the full list. The ones most often missed:

- Import from the Horilla wrapper when one exists: `horilla.db`, `horilla.web` (not `django.http`), `horilla.urls`, `horilla.shortcuts`, `horilla.utils.translation`, `horilla.auth.models.User`.
- Group imports under the section comments the guide defines, with `horilla.contrib.*` last in the Horilla block.
- Models extend `HorillaCoreModel`. `objects` is filtered to the active company and `all_objects` is not, so using `all_objects` can expose another company's records.
- Views check login and permissions. Views that return only an HTMX fragment also use `htmx_required`.
- Validate ids from the request before using them in a query. A malformed id must not cause a 500.
- Wrap user-facing text in `_()` or `{% trans %}`. Labels and `verbose_name` are in Title Case.
- Do not add `{% load static %}`, `{% load i18n %}` or `{% load horilla_tags %}`; they are built in.
- Before renaming or removing a model field, check the models that store field names as text (listed in the guide).

## Migrations

`.gitignore` excludes migration files, but published releases include them. If an app's `migrations/` folder has only `__init__.py`, `makemigrations` creates the files; if they are already there, it reports no changes.

- Never edit, renumber or delete an existing migration. Installed systems have already applied it.
- When you change a model, run `makemigrations` and mention the new migration in the pull request, because git will not show it.
- Do not add `sync_db` to the installed apps. It is only for upgrades from v1.9.

## Files to leave alone

- Never commit `.env`, `.secret_key`, `.encryption_key`, `.init_password`, or a database file.
- Skip third-party assets when searching: `static/assets/fontawesome/` and the library folders and `*.min.js` files in `static/assets/js/`. That folder also holds Horilla's own scripts, such as `global.js` and `horilla_charts.js`.
- `*/load_data/*.json` is demo data that the app loads. Some files are over 1 MB, so search them instead of reading them whole.
- Edit `static/`, not `staticfiles/`, which `collectstatic` generates.

## Commits and pull requests

- Branch from `master` and keep the change focused.
- Commit subject: `[TYPE] SECTION: What changed`, for example `[FIX] MAIL: Show an error for an invalid draft id`. Common types are `UPDT`, `FIX`, `ADD`, `SEC` (security) and `REF` (refactor).
- Fill in `.github/pull_request_template.md`, and list the test commands you ran.
- Versions follow [docs/versioning.md](docs/versioning.md). Do not change a `__version__.py` unless asked.
- Report security problems as [SECURITY.md](SECURITY.md) describes, never in a public issue.
