# Kanban and card views of the CRM apps (`FIELD_ICONS`, `show_subtitle`, `columns`)

Leads, accounts, contacts, campaigns and opportunities each have a **kanban** view (`HorillaKanbanView`) and a **card** view (`HorillaCardView`, the tile layout of the list). Both draw a record the same way: a bold **title**, an optional **subtitle**, then a few **detail rows** with a small icon in a soft circle instead of a "Label:" text. This page documents how the CRM apps feed those cards. The generic machinery is described in [kanban.md](../horilla/contrib/generics/views/kanban.md); the card field picker is part of the same generics views.

> Introduced in v1.20.0 (commits `6cc13311a`, `edf5c3d1e`, `88c0da0f8`, `2684a90d7`).

---

## How a card is laid out

The view's `columns` list is read in order:

| Position | Shown as | Notes |
|----------|----------|-------|
| 1st column | **Title** (bold, opens the record) | Hover shows `Label: full value`. |
| 2nd column | **Subtitle** | Only when `show_subtitle` is `True` (the default). |
| The rest (3rd onward with a subtitle, 2nd onward without) | **Detail rows**: icon in a circle, then the value | Hover shows `Label: full value`. A field with **no icon declared** keeps the "Label:" text. |

The template filter `detail_columns` (`horilla/contrib/generics/templatetags/horilla_tags/field_filters.py`) is what picks the rows:

```python
@register.filter
def detail_columns(columns, show_subtitle=True):
    return columns[2:] if show_subtitle else columns[1:]
```

Every CRM kanban and card below sets `show_subtitle = False`, so the detail rows start at the **second** column.

### Class attributes (kanban and card)

| Attribute | Default | Kanban | Card | Meaning |
|-----------|---------|:------:|:----:|---------|
| `show_subtitle` | `True` | yes | yes | `False`: only the title, details start at the 2nd column. |
| `show_avatar` | `False` | yes | yes | `True`: a round avatar (profile photo, or the initials of the title) beside the title. Only the user kanban turns it on; the CRM apps leave it off. |
| `height_kanban` | `None` | yes | n/a | A Tailwind height class, or `"fit"` to make the columns fill the window from their top edge down (a small script in `kanban_view.html`). The user kanban uses `"fit"`. |
| `list_column_visibility` | `False` on kanban | yes | n/a | Kanban views no longer read the per-user **list** column selection; they use the view's own `columns` (or the user's saved kanban card fields, below). |

`HorillaKanbanView` puts `show_avatar` and `show_subtitle` in both the page context and the per-column "load more" context, so cards loaded by infinite scroll look the same as the first page. `HorillaCardView.get_context_data()` adds them to the list context.

---

## Declaring icons on a model (`FIELD_ICONS`)

A model declares an icon per field with a class attribute, next to `CURRENCY_FIELDS`:

```python
class Account(HorillaCoreModel):
    CURRENCY_FIELDS = ["annual_revenue"]

    # Icons shown beside values on kanban and card views
    FIELD_ICONS = {
        "account_owner": "fa-user-tie",
        "contact_number": "fa-phone",
        "annual_revenue": "fa-money-bill-wave",
    }
```

- Keys are the **field name used in the view's `columns`** (the attribute or method name when a column is a `(label, attr)` tuple, for example `"get_account_name"`). Values are Font Awesome class names.
- `get_field_icon(model, field_name)` in `horilla/contrib/generics/methods.py` reads it: `(getattr(model, "FIELD_ICONS", None) or {}).get(field_name, "")`. A model with no `FIELD_ICONS`, or a field with no entry, returns `""` and the card shows the "Label:" text for that row.
- The kanban view stores the icon on each column dict (`"icon": get_field_icon(self.model, field_name)`) while it builds the card rows. The card view uses the template filter `field_icon` (`obj|field_icon:"name"`), which calls the same function with `obj.__class__`.
- Since `edf5c3d1e` every model with a kanban view declares an icon for **every** field a user can pick as a card field, because the picker shows the icon at the end of each row. Declare one for any field you want users to choose.
- The same attribute exists outside the CRM: `HorillaUser` (`role`, `email`, `contact_number`, `city`) and `Activity` (`related_object`, `task_priority`, `due_datetime`, `assigned_to`, `get_start_date`, `get_end_date`, `get_meeting_url_display`, `location`, `call_purpose`, `call_type`, `call_duration_display`).

### Icons per CRM model (final code)

| Model | `FIELD_ICONS` |
|-------|---------------|
| `Lead` (`leads/models/base.py`) | `email` fa-envelope, `contact_number` fa-phone, `lead_source` fa-bullseye, `industry` fa-industry, `annual_revenue` fa-money-bill-wave, `lead_status` fa-flag, `title` fa-id-badge, `first_name` / `last_name` fa-user, `lead_owner` fa-user-tie, `fax` fa-fax, `lead_company` fa-building, `no_of_employees` fa-users, `country` fa-flag, `state` fa-location-dot, `city` fa-city, `zip_code` fa-location-dot, `requirements` fa-clipboard-list, `lead_score` fa-star |
| `Account` (`accounts/models.py`) | `account_owner` fa-user-tie, `contact_number` fa-phone, `account_source` fa-bullseye, `industry` fa-industry, `annual_revenue` fa-money-bill-wave, `name` fa-building, `account_number` fa-hashtag, `account_type` fa-tag, `site` fa-location-dot, `billing_city` / `shipping_city` fa-city, `billing_state` / `shipping_state` fa-location-dot, `billing_district` / `shipping_district` fa-map, `billing_zip` / `shipping_zip` fa-location-dot, `is_customer_portal` fa-door-open, `customer_priority` fa-flag, `parent_account` fa-sitemap, `is_partner` fa-handshake, `description` fa-align-left, `number_of_employees` fa-users, `fax` fa-fax, `website` fa-globe, `operating_hours` fa-clock, `ownership` fa-briefcase, `rating` and `account_score` fa-star |
| `Contact` (`contacts/models.py`) | `get_account_name` fa-building, `email` fa-envelope, `contact_number` fa-phone, `birth_date` fa-cake-candles, `contact_owner` fa-user-tie, `title` fa-id-badge, `first_name` / `last_name` fa-user, `secondary_contact_number` and `assistant_contact_number` fa-phone-volume, `address_country` fa-flag, `address_state` fa-location-dot, `address_city` fa-city, `address_zip` fa-location-dot, `parent_contact` fa-sitemap, `contact_source` fa-bullseye, `description` fa-align-left, `assistant` fa-user-group, `languages` fa-language, `is_primary` and `contact_score` fa-star |
| `Campaign` (`campaigns/models.py`) | `campaign_type` fa-tag, `status` fa-flag, `start_date` fa-calendar-day, `end_date` fa-calendar-check, `expected_revenue` fa-money-bill-wave, `budget_cost` and `actual_cost` fa-wallet, `campaign_name` fa-bullhorn, `campaign_owner` fa-user-tie, `expected_response` fa-percent, `number_sent` fa-paper-plane, `description` fa-align-left, `parent_campaign` fa-sitemap, `leads_in_campaign` fa-user-plus, `converted_leads_in_campaign` fa-user-check, `contacts_in_campaign` fa-address-book, `opportunities_in_campaign` fa-briefcase, `won_opportunities_in_campaign` fa-trophy, `value_opportunities` fa-money-bill-wave, `value_won_opportunities` fa-sack-dollar, `responses_in_campaign` fa-comments |
| `Opportunity` (`opportunities/models.py`) | `account` fa-building, `amount` fa-money-bill-wave, `owner` fa-user-tie, `close_date` fa-calendar-check, `expected_revenue` fa-chart-line, `stage` fa-flag, `opportunity_type` fa-tag, `primary_campaign_source` fa-bullhorn, `name` fa-handshake, `email` fa-envelope, `quantity` fa-boxes-stacked, `probability` fa-percent, `description` fa-align-left, `next_step` fa-forward, `opportunity_score` fa-star, `lead_source` fa-bullseye, `forecast_category` fa-chart-pie, `delivery_installation_status` fa-truck, `main_competitors` fa-people-arrows, `order_number` fa-hashtag, `tracking_number` fa-barcode |

(The first five or six entries of each model came with `6cc13311a`; the rest were added by `edf5c3d1e` for the card field picker.)

---

## What each CRM view shows (final code)

| View (class, `view_id`) | Group by | `columns` (title first) | Detail rows |
|-------------------------|----------|-------------------------|-------------|
| `LeadKanbanView` (`Lead_Kanban`) | `lead_status` | `title`, `email`, `contact_number`, `annual_revenue` | email, phone, annual revenue |
| `LeadCardView` (`leads-card`) | n/a | `title`, `email`, `lead_status`, `lead_source` | email, status, source |
| `AccountsKanbanView` | `account_type` | `name`, `contact_number`, `industry`, `annual_revenue` | phone, industry, annual revenue |
| `AccountCardView` (`account-card`) | n/a | `name`, `account_number`, `account_owner`, `account_type`, `annual_revenue` | number, owner, type, revenue |
| `ContactKanbanView` | `contact_source` | `("Name", "get_full_name")`, `("Account", "get_account_name")`, `email`, `contact_number` | account, email, phone |
| `ContactCardView` (`contact-card`) | n/a | `first_name`, `title`, `email`, `contact_number`, `birth_date` | job title, email, phone, birth date |
| `CampaignKanbanView` | `status` | `campaign_name`, `campaign_type`, `start_date`, `expected_revenue` | type, start date, expected revenue |
| `CampaignCardView` (`campaign-card`) | n/a | `campaign_name`, `campaign_owner`, `campaign_type`, `status`, `expected_revenue` | owner, type, status, revenue |
| `OpportunityKanbanView` | `stage` | `name`, `account`, `amount`, `close_date` | account, amount, close date |
| `OpportunityCardView` (`opportunity-card`) | n/a | `name`, `owner`, `close_date`, `expected_revenue`, `stage` | owner, close date, revenue, stage |

All ten set `show_subtitle = False`. The kanban views got it in `6cc13311a`; `88c0da0f8` added it to the account, contact, campaign and opportunity **card** views (the commit subject names fewer views than its diff touches; the final code above is what is verified). The lead card view got it in `6cc13311a`. `LeadKanbanView` also sets `group_expand_fields = ("lead_status",)` and `OpportunityKanbanView` sets `group_expand_fields = ("stage",)`, so empty stages still show as columns (see [opportunity_stages.md](opportunities/opportunity_stages.md)).

Before v1.20.0 the kanban columns were longer (for example the account kanban listed `account_number`, `account_owner`, `account_type`, `account_source`, `annual_revenue`; the lead kanban listed `first_name`, `lead_source`, `industry`). The card views other than the lead card keep their previous column lists, so check `columns` in code if you change one.

### Contact helpers used as columns

`Contact` (`contacts/models.py`) gained two plain methods so the kanban can show a full name and an account without a field:

| Method | Returns |
|--------|---------|
| `get_full_name()` | `str(self)`, which is `"<first_name> <last_name>"` with blanks stripped. |
| `get_account_name()` | `self.account_relationships.select_related("account").first().account.name`, or `""` when the contact has no `ContactAccountRelationship`. `.first()` of an unordered queryset is the lowest primary key, so it is the **first linked account** (oldest link). |

`FIELD_ICONS` is keyed by the method name (`"get_account_name"`), which is why the icon declaration works for computed columns too. `get_account_name` costs one query per contact on a page (a `select_related` per row, not a prefetch).

---

## Users can pick their own card fields

`edf5c3d1e` added a **Kanban Card Fields** action to the kanban settings (gear) menu (the other actions were renamed **List Fields**, **Split View Fields**, **Kanban Group By**). A user chooses up to **5 body fields** after a **Header** and a **Sub Title** pill; fields hidden by [field permissions](../horilla/contrib/core/core_app.md) are not offered.

- The selection is saved on the user's `KanbanPreference` row (`card_fields`, a JSON object `{kanban view class name: [[label, field_name], ...]}`), one entry per kanban **view class**, so every tab of a tabbed page (Activities) has its own. Custom fields are not offered (`include_custom_fields = False`): card values are read straight off the record.
- `HorillaKanbanView._get_columns()` returns that saved selection (filtered through `filter_hidden_fields` for the viewer) and falls back to the view's own `columns` when the user saved nothing. **Reset** removes the view's entry (and deletes the row when no group field is saved either).
- The picker route is `generics:kanban_card_field_selector` (`KanbanCardFieldSelectorView` in `generics/views/helpers/detail_field.py`). A view can hide fields from it with `exclude_kanban_card_fields` or `exclude_columns`.
- Dates and times on cards use the viewer's formats (`_card_value` uses `format_datetime_value`).

So the table above is the **default**; a saved user selection wins. A user who picks fields sees the icon from `FIELD_ICONS` at the end of each picker row, and a field without an icon is shown with its label instead.

---

## Demo data: contacts linked to accounts

The **Account** row of the contact kanban card shows `get_account_name`. Before `2684a90d7` the demo data created contacts but no `ContactAccountRelationship`, so the row showed an en dash on every card of a fresh demo database.

- New fixture `horilla_crm/contacts/load_data/contact_account_relationship.json`: **1,715** rows (`contacts.contactaccountrelationship`, `role: null`), one per demo contact whose description names an account ("VP of Operations at Curewell Co Medical Centre"), matched by name inside the same company. Of the 2,000 largest demo set, the rest were converted from leads and name no account, so they stay unlinked.
- Registered in `ContactsConfig.demo_data` (`contacts/apps.py`) as a separate block: file `(18, "load_data/contact_account_relationship.json")`, `key: "contact_account_links"`, `order: 8` (after the accounts and contacts), `configurable: False` (no record count of its own).
- A link whose contact or account was not loaded (for example a smaller demo account count) is dropped by the loader, so it never points at a missing record.
- Existing databases are unchanged; the links exist only when the demo data is loaded. See [demo_data.md](demo_data.md).

---

## Adding a card to another model (checklist)

1. Add `FIELD_ICONS = {...}` on the model (every field a user may pick).
2. Set `columns` on the kanban/card view: title first, then the rows you want.
3. Set `show_subtitle = False` unless the second column is a real subtitle.
4. Use `("Label", "method_name")` for computed columns and add the method name to `FIELD_ICONS` if you want an icon.
5. Optionally `show_avatar = True` (the title's first letters or `item.profile` are used) and `height_kanban = "fit"`.

## Related documentation

- [Kanban generics](../horilla/contrib/generics/views/kanban.md)
- [Lead stages](leads/lead_stages.md) (kanban and detail pipeline)
- [Opportunity stages](opportunities/opportunity_stages.md)
- [Demo data of the CRM apps](demo_data.md)
