# Permission Registry (`permission_registry.py`)

## Purpose

`horilla/registry/permission_registry.py` maintains a set of model names that are exempt from permission checks.

The set is:

```python
PERMISSION_EXEMPT_MODELS
```

It includes built-in defaults like `Session`, `Group`, `Permission`, etc.

The module also holds `PERMISSION_PROTECTED_APPS` (`auth`, `contenttypes`, `sessions`, `admin`, `django_summernote`, `auditlog`): apps from Django or a third-party package whose permission rows are never removed after migrate, even when one of their models is exempt.

## API

### `@permission_exempt_model`

Decorator that adds `cls.__name__` into `PERMISSION_EXEMPT_MODELS` and sets `cls._meta.default_permissions = ()`. The model is hidden from the Roles and Permissions list and gets no permission rows at all: Django creates no add, change, delete or view permission (so no migration is generated for it), and Horilla's own and export permissions are not created either. Permission rows left from earlier versions are deleted after every `migrate` (see [Custom permissions on migrate](../contrib/core/core_app.md#custom-permissions-on-migrate-signalspy)).

A screen or API that used to check an exempt model's permission follows the permission of the main model it belongs to instead (for example dated exchange rates follow `MultipleCurrency`, report folders follow `Report`, OpportunitySplit settings follow `OpportunitySettings`, WhatsApp conversations, messages and attachments follow `WhatsAppAccount`, workflow and cadence child rows follow `WorkflowRule` and `Cadence`). Custom calendars need no permission; the views limit them to the user's own rows.

## Usage example

```python
from horilla.registry.permission_registry import permission_exempt_model


@permission_exempt_model
class ReviewCondition(HorillaCoreModel):
    ...
```

After class definition, `"ReviewCondition"` is in `PERMISSION_EXEMPT_MODELS`.

### `is_permission_exempt(model)`

Returns `True` if `model` must be excluded from permission listings and bulk actions: its `__name__` is in `PERMISSION_EXEMPT_MODELS`, or it is a model extension class (has `_inherit_model`). Permission listing and bulk-action views use this helper instead of testing set membership directly.

### `supports_own_permissions(model)`

Returns `True` when the "own" permissions (`view_own`, `change_own`, `add_own`, `delete_own`, `export_own`) mean something for `model`: it has `OWNER_FIELDS`, or defines one of the hooks `is_owned_by`, `view_access_parent` or `granted_access_filter`. The `post_migrate` receiver creates own permissions only for these models, so a supporting model without an owner no longer gets permissions nobody can use. A model with `default_permissions = ()` gets no standard or export permissions and keeps only the ones it declares in `Meta.permissions`.
