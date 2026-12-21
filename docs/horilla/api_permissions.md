# API permission hooks (`horilla/api/permissions.py`, `horilla/api/mixins.py`)

`HorillaModelPermissions` checks the model permissions of the ViewSet's queryset model, and `BulkOperationsMixin` scopes the list with `scope_queryset_to_permission`. A model that has **no permissions of its own** (a supporting model marked `@permission_exempt_model`, see [permission_registry.md](registry/permission_registry.md)) would be refused or unscoped by that rule, so a ViewSet can name where its access comes from with one of three class attributes. Set at most one.

| Attribute | Use it for | List | Object |
|---|---|---|---|
| `permission_model` | A supporting model that follows one main model, e.g. WhatsApp conversations, messages and attachments follow `WhatsAppAccount`; call agent mapping follows `CallProvider`; mail attachments follow `HorillaMail` | Empty unless the user is a superuser or holds `view_<model>` of that model | `view`, `change` or `delete` of the permission model, by HTTP method (superusers always pass) |
| `permission_parent_field` | Child rows that belong to a record, e.g. opportunity team members (`"opportunity"`) | Limited to rows whose parent the user may view (`scope_queryset_to_permission` on the parent model); the user needs some `view` (or `change` for writes) access, own or all, on the parent model | Read needs `check_record_access(user, parent)`, write and delete need `check_record_change_access(user, parent)`. `bulk_update` and `bulk_delete` are refused (superuser only), because they skip the per-object check |
| `own_records_field` | Personal rows, e.g. calendar preferences and availability (`"user"`) | Always `queryset.filter(<field>=request.user)`; needs no model permission | Superuser, or the row's `<field>_id` is the user |

Without any of them the model's own permissions and ownership rules apply, as before.

```python
class WhatsAppMessageViewSet(HorillaModelViewSet):
    permission_model = WhatsAppAccount   # messages have no permissions of their own
```

Used by: `calls`, `calendar`, `core` (own rows by `created_by`), `mail`, `reports`, `whatsapp`, `forecast` and `opportunities` API views.
