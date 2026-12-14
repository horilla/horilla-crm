# Horilla Attachments Views (`horilla_generics/views/attachments.py`)

## Purpose

`attachments.py` renders the **Notes and Attachments** tab as a chat-style stream:

- notes and files for a record, grouped as Pinned, then Today, Yesterday, and older days
- an inline composer on the tab, with an optional title
- in-place edit of one entry
- an Expand button that opens one entry in a detail modal
- pin and unpin
- delete

It uses `HorillaAttachment` and `HorillaContentType` (`horilla.contrib.core.models`). Templates:

- `notes_attachments.html` — the stream
- `forms/notes_attachment_composer.html` — the box at the top
- `forms/notes_attachment_inline_edit.html` — the editor that replaces one entry
- `partials/notes_entry_bubble.html` — one saved entry
- `notes_attachments_detail.html` — the detail modal opened from Expand

### XSS sanitization on save

`HorillaAttachment.save()` sanitizes user-controlled text before persist:

- **`title`** → `sanitize_plain_text()` (no HTML)
- **`description`** → `sanitize_html()` (bleach allowlist)

Helpers live in `horilla.contrib.utils.methods` — see [../../utils/utils.md](../../utils/utils.md). Model `save()` is the durable XSS control for stored attachments.

---

## Module components

Classes in this file:

1. `HorillaNotesAttachementSectionView(DetailView)`
2. `HorillaNotesAttachementDetailView(HorillaModalDetailView)`
3. `HorillaNotesAttachmentCreateView(FormView)`
4. `HorillaNotesAttachmentPinView(View)`
5. `HorillaNotesAttachmentDeleteView(HorillaSingleDeleteView)`

The section view spells `Attachement` the same way the class does. URL names use the `generics` namespace (`generics:notes_attachment_view`, `notes_attachment_create`, `notes_attachment_edit`, `notes_attachment_pin`, `notes_attachment_delete`).

There is no list view inside the tab. The search box (styled like the navbar search) and the All / Notes / Files filter run in the page. Long notes show two lines with a "Show more" toggle.

---

## `HorillaNotesAttachementSectionView`

### Access

- `@htmx_required`
- the record must pass `check_record_access`; otherwise `403.html`

### Template

- `template_name = "notes_attachments.html"`
- `context_object_name = "obj"`

### `get(...)`

1. Load the parent with `get_object()`.
2. Query `HorillaAttachment` with `history_q(self.object, request.user)` (this record plus rows from `get_history_sources()`).
3. Remember the parent for history labels (`remember_history_parent`).
4. Build one card per row, newest first. A row is a **file** when `file` is set, otherwise a **note**. A row from another record (`is_foreign_row`) or a locked parent (`is_record_locked`) cannot be edited, deleted, or pinned.
5. Edit and pin need change access on the parent (the model-level change permission, or `check_record_change_access`). Delete needs the model-level delete permission or `check_child_delete_access`. Who created the entry does not matter.
6. Pinned rows go in a **Pinned** group. The rest are grouped by day: Today, Yesterday, or a date formatted with the user's date format (`get_datetime_formatter()`). The order of the cards is saved in the session (`ordered_ids_horillaattachment`) for the detail modal's previous and next buttons.
7. `can_add_attachment` is true when the user can change the parent. The composer form is then `HorillaAttachmentForm(inline=True)`.

### Context

| Variable | Meaning |
|---|---|
| `obj` | the parent record |
| `attachment_groups` | `[{label, cards, pinned?}, ...]` |
| `attachment_total` | count shown in the badge |
| `can_add_attachment` | whether the composer is rendered |
| `form` / `form_url` / `composer_query` | the inline composer, when adding is allowed |

Each card has `obj`, `foreign`, `can_edit`, `can_delete`, `can_pin`, and `kind` (`note` or `file`).

---

## `HorillaNotesAttachementDetailView`

`@htmx_required` and `LoginRequiredMixin` (added in v1.20.0: the note detail can no longer be opened as a plain page or by an anonymous user). A `HorillaModalDetailView` for `HorillaAttachment` (`generics:notes_attachment_view`, `template_name = "notes_attachments_detail.html"`), opened from the Expand button in a card's hover actions.

- a missing entry returns a script that reloads messages and closes the modal
- the parent record must pass `check_record_access`, otherwise `403.html`
- the context adds `can_change_attachment` and `can_delete_attachment`, worked out from the parent record the same way as the stream

---

## `HorillaNotesAttachmentCreateView`

### Access

- `@htmx_required`
- `LoginRequiredMixin`, `FormView`
- change access on the parent record (`check_related_object_permission`: the model-level change permission or `check_record_change_access`); the creator of an entry does not matter

### Templates

- create: `forms/notes_attachment_composer.html`
- edit (`pk` in the URL): `forms/notes_attachment_inline_edit.html`
- `form_class = HorillaAttachmentForm`, `inline=True`
- an edit form uses `auto_id = edit_<pk>_%s` so its fields do not clash with the composer

### Create vs edit

Create reads `model_name` and `object_id` from the query string. Edit loads `HorillaAttachment` by `pk`. A missing row returns a script that reloads messages and closes the modal.

**Related record is required on create.** `dispatch` first checks `model_name and object_id`: when either is missing it queues "Invalid related object." and returns `ScriptResponse(reload=True, msgs=True, close=True)`. Before this check was added, a create request without them skipped the related-record permission check and then failed in `form_valid` (it reads `model_name.lower()`) with a 500. The lookup also starts with `related_model = None` and treats `HorillaContentType.DoesNotExist`, `ObjectDoesNotExist` (a missing related record of any model), `AttributeError` (a content type with no model class) and `ValueError` as "Invalid related object." (the old handler named `related_model.DoesNotExist`, which raised `NameError` when `related_model` was never set).

`GET` with `pk` and `view` cancels an in-place edit and renders `partials/notes_entry_bubble.html` unchanged.

### `form_valid`

On create, sets `created_by`, `object_id`, `content_type`, and `company = get_active_company(request)`, then returns a script that clicks `#tab-notes-attachments` so the stream reloads.

On edit, saves and returns only `partials/notes_entry_bubble.html` for that entry, so the stream keeps its scroll position.

Query string for the composer:

```text
?model_name=lead&object_id=42&inline=1
```

`model_name` is resolved with `HorillaContentType.objects.get(model=model_name.lower())`.

---

## Uploaded file checks (`HorillaAttachmentForm.clean_file`)

The form used to accept any file under any name, so a text file renamed `.xlsx` was stored as a spreadsheet and opened as a broken file, and nothing limited size or type. `clean_file` (in `forms/generics.py`, see [generics.md](../forms/generics.md#uploaded-file-checks)) now rejects:

| Check | Error |
|-------|-------|
| size over 25 MB (`ATTACHMENT_MAX_SIZE`) | "File is too large. Maximum size is 25 MB." |
| extension not in `pdf, doc, docx, xls, xlsx, ppt, pptx, txt, csv, zip, png, jpg, jpeg, gif, webp` | "This file type is not allowed." |
| content does not match the extension | "The file content does not match its extension." |

Only a fresh upload (`UploadedFile`) is checked. Saving an entry whose stored file is unchanged, or clearing the file (`False`), skips the check, so older entries still save. The errors show next to the file input in the composer and the inline editor.

---

## `HorillaNotesAttachmentPinView`

`POST` `generics:notes_attachment_pin` flips `is_pinned` and reloads the notes tab.

The user must be able to change the parent (model-level change permission or `check_record_change_access`), and the parent must not be locked. Anyone else gets an error script and no change.

---

## `HorillaNotesAttachmentDeleteView`

Inherits `HorillaSingleDeleteView` with `check_delete_permission = False`. `dispatch` allows the delete when the user is a superuser, or has change access on the parent (model-level change permission or `check_record_change_access`). `get_post_delete_response()` returns `HxTriggerResponse(extra="closeContentModal();")`.

---

## End-to-end

1. The detail tab includes the section view for the record.
2. The section renders the composer (when `can_add_attachment`) and the grouped stream.
3. Saving the composer posts to `generics:notes_attachment_create` and reloads the tab.
4. Edit replaces that entry in place. Pin reloads the tab so the Pinned group updates. Delete closes the confirm modal.

---

## Practical notes

- A locked parent and a row that belongs to another record cannot be edited, pinned, or deleted. The row still shows, with a source label when it comes from `get_history_sources()`.
- Change and delete follow the parent record, not a separate attachment permission on the section view; an entry's creator is not checked.
- A note's title is optional (`HorillaAttachment.title` is nullable). The form stores no title when it is left blank, and a note without a title needs text or a file. `show_title` is true only for a typed title, so titles that older versions built from the note stay hidden. `store_title()` escapes markup so a title holding `<img ...>` stays text.
- Uploaded files are served by `protected_media` with `xframe_options_sameorigin`, so Horilla's own pages can frame them for the PDF first-page hover preview.
- The stream uses theme utility classes and colour tokens in light and dark mode instead of fixed hex colours. Create and edit still refuse a user who cannot change that parent.
- All of these views require HTMX (`htmx_required`).


---

## Changes in v1.20.0 (week of 2026-12-07)

- Uploaded files are checked for size, extension and real content (`clean_file`).
- A create request without `model_name` or `object_id` answers "Invalid related object." and closes the modal; the permission check can no longer be skipped by leaving them out.
- The note detail view requires login and HTMX (`9e3badd1c`).
