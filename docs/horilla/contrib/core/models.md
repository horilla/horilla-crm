```markdown id="u4k9xp"
# Horilla Model Layer & Core Architecture

## 🎯 Purpose

Horilla extends Django’s ORM with:

- Centralized model imports
- Custom field extensions
- Core reusable base models
- Scalable architecture across apps

---

## 🧠 Project Structure

```

project_root/
│
├── horilla/          # Django PROJECT (settings, urls, db abstraction)
│   └── db/           # ORM abstraction layer
│
├── horilla_core/     # Django APP (core business models)
│
├── manage.py

````

---

## 🧩 1. ORM Abstraction Layer (`horilla.db`)

Horilla centralizes Django database imports under **`horilla.db`** so app code does not scatter `django.db` imports. Use it for models, transactions, and the default DB connection handle.

### ❌ Avoid direct Django usage in app code

```python
from django.db import models
from django.db import transaction
from django.db import connection
```

---

### ✅ Always use

```python id="a1k2xp"
from horilla.db import models
from horilla.db import transaction
from horilla.db import connection
```

`transaction` and `connection` are re-exports of Django’s modules (same API: `transaction.atomic()`, `transaction.on_commit()`, `connection.cursor()`, etc.).

---

## 📍 Entry Point

```python id="b3m8qz"
# horilla/db/__init__.py

from django.db import connection, transaction

from horilla.db import models

__all__ = ["connection", "models", "transaction"]
```

Only **`horilla/db/__init__.py`** should import `connection` and `transaction` from `django.db` directly; all other Horilla apps import from `horilla.db`.

---

## 🔁 Transactions and connections

| Import | Use when |
|--------|----------|
| `from horilla.db import transaction` | Wrap writes in `transaction.atomic()`, schedule `transaction.on_commit()` callbacks |
| `from horilla.db import connection` | Raw SQL, schema introspection, or vendor-specific checks via `connection` |

Example:

```python
from horilla.db import transaction

with transaction.atomic():
    obj.save()
    transaction.on_commit(lambda: notify_async(obj.pk))
```

When a module also needs other `django.db` symbols (e.g. `IntegrityError`, `close_old_connections`), import those from `django.db` only — not `transaction` or `connection`.

### Import placement (file layout)

Place **all** `horilla.*` imports (including `horilla.db`) under `# First party imports (Horilla)`, not under `# Third-party imports (Django)`. See [docs/coding_rule.md](../../../coding_rule.md#import-order-and-section-comments).

```python
# Third-party imports (Django)
from django.dispatch import receiver

# First party imports (Horilla)
from horilla.db import models, transaction
from horilla.db.models.signals import post_save
from horilla.contrib.core.models import HorillaCoreModel  # horilla.contrib.* last
```

Signals, views (`load_data.py`, `import_data/step4.py`), CRM modules (`horilla_crm/leads/signals.py`), and inventory helpers (`horilla_inventory/stock/methods.py`) follow this layout.

---

## 📍 Extended Models Module

```python id="c7n1tr"
# horilla/db/models/__init__.py

from django.db.models import *
from django.db import models as _django_models

from horilla.db.models.fields import GenericForeignKey

__all__ = list(_django_models.__all__) + ["GenericForeignKey"]
```

✔ Includes:

* All Django model fields
* Custom `GenericForeignKey`
* Model signals via **`horilla.db.models.signals`** (re-export of `django.db.models.signals`)

---

## 📡 Model signals (`horilla.db.models.signals`)

Prefer Horilla imports for ORM signal receivers (same pattern as `horilla.web`, `horilla.shortcuts`):

```python
from horilla.db.models.signals import post_save, pre_save, post_delete
```

For namespace-style `.connect()` registration:

```python
from horilla.db.models import signals

signals.post_save.connect(my_handler, sender=MyModel)
```

Do **not** import from `django.db.models.signals` in new Horilla app code.

## 🔧 Custom GenericForeignKey

### 🚨 Django Limitation

* Only supports `ContentType`
* Does NOT support proxy models

---

### ✅ Horilla Solution

```python id="d4v8nx"
class GenericForeignKey(DjangoGenericForeignKey):
```

### ✔ Enhancements

* Supports proxy models
* Custom `verbose_name`
* Relaxed validation:

```python id="e2m7ka"
issubclass(model, ContentType)
```

---

## 🧩 2. Proxy ContentType Support

```python id="f7n2yk"
class HorillaContentType(ContentType):
    class Meta:
        proxy = True
```

✔ Works seamlessly with custom `GenericForeignKey`

---

## 🧪 Example Usage

```python id="g8x4pq"
content_type = models.ForeignKey(HorillaContentType, ...)
object_id = models.PositiveIntegerField(...)
related_object = models.GenericForeignKey("content_type", "object_id")
```

---

# 🧩 3. Core Models Layer (`horilla_core` app)

## 📍 Central Model Export

```python id="h1z8rw"
# horilla_core/models/__init__.py
```

### 🎯 Purpose

Provides a **single import point** for all core models.

---

### ❌ Avoid scattered imports

```python
from horilla_core.models.company import Company
```

---

### ✅ Use centralized import

```python id="i5k2zs"
from horilla_core.models import Company
```

---

### 📦 Includes Models Like:

* Company
* HorillaUser
* Department, Role
* Activity, RecentlyViewed
* Attachments
* Filters & UI configs
* Business hours & holidays
* Finance models
* Import/Export
* Recycle bin
* System settings
* Visibility controls

---

# 🧩 4. Core Base Models

## 🏢 Company Model

### Features:

* Company details (name, email, website)
* Address & location
* Financial data
* Localization settings
* HQ management (only one HQ)

---

### ⚙️ Smart HQ Logic

```python id="j3n8qp"
if not Company.objects.exclude(pk=self.pk).filter(hq=True).exists():
    self.hq = True
elif self.hq:
    Company.objects.exclude(pk=self.pk).filter(hq=True).update(hq=False)
```

---

## 🔍 CompanyFilteredManager

### Purpose:

Filters queryset automatically based on:

* Active company in request
* Session flag (`show_all_companies`)

---

```python id="k9m2wr"
objects = CompanyFilteredManager()
```

✔ Enables multi-company behavior globally

An authenticated request with no company (and `show_all_companies` off) gets an empty queryset. An unexpected error in `get_queryset` does the same. A request with no user still returns the unfiltered queryset, so startup and management commands keep working.

---

## 🧱 HorillaCoreModel (Base Model)

```python id="l4x7ns"
class HorillaCoreModel(models.Model):
```

### Features:

* Common fields:

  * company
  * created_at / updated_at
  * created_by / updated_by
* Audit logging
* Active flag
* JSON additional info

---

### ⚙️ Auto Field Handling

```python id="m8q2pt"
def save(self, *args, **kwargs):
```

✔ Automatically sets:

* User tracking
* Timestamps
* Company context

---

### 🕓 Audit History

```python id="n2k9yb"
@property
def histories(self)
```

✔ Returns object history

---

### 🔗 Full History Tracking

```python
@property
def full_histories(self)
```

✔ Tracks:

* Own changes
* Related FK / OneToOne reverse objects (`_meta.related_objects`)
* Related GenericForeignKey objects (and string GFK: `related_model_name` + `related_object_id`)

✔ Performance:

* Does **not** call `get_for_model()` for every installed model (that caused ~N ContentType SELECTs on history tabs)
* Resolves ContentTypes only for models that actually have related rows, via `HorillaContentType.objects.get_for_models(...)`
* Caches the GFK-candidate model list in-process (`get_history_gfk_models`)

---

## Per-user view preference models

Added in v1.20.0 (`edf5c3d1e`, 2026-12-10). The list column, detail field, split view, kanban and group by settings each repeated the same fields, and the split view and group by only worked by borrowing rows of the detail field and kanban tables. Each setting now has its own table behind one shared abstract base.

| Model | File | Stores | Unique key |
|-------|------|--------|------------|
| `UserViewPreference` (abstract) | `models/user_preference.py` | `user` (FK to `AUTH_USER_MODEL`, `on_delete=CASCADE`, `related_name="%(class)s_set"`), `model_name`, `app_label`, `all_objects = models.Manager()` | |
| `ListColumnVisibility` | `models/visibility.py` | `url_name`, `visible_fields`, `context`, `removed_custom_fields` | `user, app_label, model_name, context, url_name` |
| `DetailFieldVisibility` | `models/visibility.py` | `url_name` (default `""`), `header_fields`, `details_fields` (`[[verbose_name, field_name], ...]`) | `user, app_label, model_name, url_name` |
| `SplitViewFieldVisibility` | `models/visibility.py` | `details_fields` of the split view's detail panel; replaces the `DetailFieldVisibility` rows with `url_name="split_view"` | `user, app_label, model_name` |
| `KanbanPreference` (was `KanbanGroupBy`) | `models/filters.py` | `field_name` (group field, blank when the user only changed card fields), `card_fields` (`{"ViewClassName": [[verbose_name, field_name], ...]}`, one entry per kanban view class, so each tab of the Activities page has its own); `view_type` was removed | `model_name, app_label, user` |
| `GroupByPreference` | `models/filters.py` | `field_name`: the Group By fields in order, comma separated (the first is the group, the rest are sub-groups) | `model_name, app_label, user` |

Behaviour worth knowing:

- Because the user foreign key is now `CASCADE`, a user with saved views can be deleted (before it was `PROTECT`).
- `GroupByFieldsMixin` (`models/group_by_mixin.py`, shared by `KanbanPreference` and `GroupByPreference`) decides which fields can be grouped by: `get_model_groupby_fields(exclude_fields=None, include_fields=None, user=None)` offers `CharField`s with choices and `ForeignKey`s that are `editable`, always leaves out `country`, leaves out `company` unless `show_all_companies` is on in the session, and with a `user` drops fields hidden by field permissions (`filter_hidden_fields`). `clean()` validates every comma separated name in `field_name` against those choices (using the user of the thread-local request). `save()` runs `clean()` and deletes the user's existing row for the same model and app first, so a save replaces the previous choice.
- `KanbanPreference.save()` keeps the saved `card_fields` when only the group field changes (it copies them from the user's previous row when `card_fields` is empty).
- Field permissions: when a field is hidden for a user, the signal that already cleaned `ListColumnVisibility` and `DetailFieldVisibility` also removes it from `SplitViewFieldVisibility.details_fields` (it matches the field name and `get_<field>_display`).
- Migrations: `core.0017_user_view_preferences` (step 1) creates `SplitViewFieldVisibility` and `GroupByPreference`, renames `KanbanGroupBy` to `KanbanPreference`, adds `card_fields` and copies the old `split_view` and `group_by` rows into the new tables, deleting nothing. `core.0018_cleanup_user_view_preferences` (step 2, its own transaction because PostgreSQL refuses to alter a table written to in the same transaction) deletes the copied rows, drops `view_type` from the unique key and removes the column; reversing it restores the old rows. `core.0019_remove_exportschedule` needs both first.
- The models are registered in the admin and with `@permission_exempt_model`.

The kanban card field picker, the group by endpoint and the shared `FieldSelectorView` are generics views, see [generics docs](../generics/generics_app.md).

---

## Model class attributes read by generic features

Besides fields, a model can declare plain class attributes that generic features read. Core and the apps use these:

| Attribute | Example | Meaning |
|-----------|---------|---------|
| `OWNER_FIELDS` | `Holiday.OWNER_FIELDS = ["specific_users"]` | Fields that decide "own" access |
| `IMPORT_UNIQUE_FIELDS` | `MultipleCurrency.IMPORT_UNIQUE_FIELDS = ("company_id", "currency")` | A data import skips a row whose combination already exists |
| `IMPORT_MATCH_FIELDS` | `HorillaUser.IMPORT_MATCH_FIELDS = ("username", "email")` | Extra fields a foreign key column of an import file can be matched by |
| `IMPORT_BULK_CREATE` | not set in core | `True` keeps the fast bulk insert in the import instead of one `save()` per row |
| `FIELD_ICONS` | `HorillaUser.FIELD_ICONS = {"email": "fa-envelope", ...}` | Font Awesome icon per field on kanban and card views |
| `EXPORT_COLUMN_ALIASES` | `Activity` | Plain-text attribute to export for a display-method column |

See [core app: import wizard](core_app.md#import-wizard-viewsimport_data) and [field icons](core_app.md#field-icons-and-kanban-cards). A one-item tuple needs a trailing comma (`("email",)`).

---

# ⚠️ Important Guidelines

## ❌ Avoid

```python id="a0h4dg"
from django.db import models
from django.db import transaction
from django.db import connection
from django.contrib.contenttypes.fields import GenericForeignKey
```

---

## ✅ Always use

```python id="p6t8zx"
from horilla.db import models
from horilla.db import transaction
from horilla.db import connection
```

```python id="q1w4er"
from horilla_core.models import Company
```

---

# 🧩 Benefits

* 🔄 Centralized ORM control
* 🧼 Clean import structure
* 🔧 Extendable fields
* 🧠 AI-friendly architecture
* 🏢 Built-in multi-company support
* 📊 Integrated audit logging
* 🚀 Supports advanced relationships

---

# 📌 Summary

| Feature           | Django   | Horilla     |
| ----------------- | -------- | ----------- |
| Model import      | Direct   | Centralized (`horilla.db.models`) |
| Transactions      | `django.db.transaction` | `horilla.db.transaction` (re-export) |
| DB connection     | `django.db.connection` | `horilla.db.connection` (re-export) |
| GenericForeignKey | Limited  | Extended    |
| Proxy ContentType | ❌        | ✅           |
| Base model        | Manual   | Built-in    |
| Multi-company     | Custom   | Built-in    |
| Audit history     | External | Integrated  |

---

# 🏁 Conclusion

Horilla’s architecture separates:

* **Project layer (`horilla`)** → infrastructure & abstraction
* **App layer (`horilla_core`)** → business logic & models

This ensures:

* Clean separation of concerns
* High scalability
* Easy customization

---
