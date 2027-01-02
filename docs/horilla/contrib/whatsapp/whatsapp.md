# WhatsApp (`horilla.contrib.whatsapp`)

Company WhatsApp Business messaging: accounts, live chat on a record's Activity tab, templates, flows, bot rules, and an automation delivery channel.

## Webhooks

`api/webhook_views.py` receives Meta's callbacks. `WhatsAppAccount.verify_webhook_signature` checks the `X-Hub-Signature-256` header against the raw body and the account's app secret. A missing secret, a missing header, or a mismatch is rejected. The signature is `sha256=` plus the HMAC.

## Conversations

`_can_access_conversation` (`views/inbox.py`) follows the related record's view or change access when the conversation is linked. A conversation with no live related record (never linked, or the record was deleted) requires `whatsapp.view_whatsappaccount` or `whatsapp.change_whatsappaccount`. A superuser still passes. It is not open to every signed-in user.

A conversation belongs to a phone number, so it can be linked to a different record (for example a lead with the same number) than the record whose WhatsApp tab the user is on. When the tab is shown, `remember_conversation_grant` stores the conversation id in the session (`whatsapp_conversation_grants`, a `view` list and a `change` list; `change` only when the user may send). `_can_access_conversation(user, conversation, change=False, request=None)` and the websocket consumer accept a conversation granted that way through `session_has_conversation_grant`.

**WhatsApp tab on every record.** `view_extensions.py` adds the WhatsApp tab to the Activity side menu for every record of a model with a registered tab, not only when the record has a phone number (`_record_has_phone_number` is gone). `conversation_panel.html` explains why chat is unavailable: it first checks for an active WhatsApp account of the company ("No active WhatsApp account for this company."), and only then, when the record has no phone number, shows "This record has no phone number, so WhatsApp is unavailable.". The app names no model: `registration.resolve_record_phone(record)` returns the record's own phone field, otherwise the phone of the related record the model declares in `RECIPIENT_RELATIONS` (an opportunity's `primary_contact`). `_model_has_phone_field` also counts a model whose `RECIPIENT_RELATIONS` record has a phone field, so `Opportunity` gets its tab. `views/inbox.py` `_resolve_phone_number` uses `resolve_record_phone`, so an opportunity's conversation is created for the primary contact's number, and leads and contacts also pick up other phone fields (`mobile`, `phone_number`, ...), not only `contact_number`, `phone` and `secondary_phone`.

**Permissions of supporting models.** `WhatsAppConversation`, `WhatsAppMessage`, `WhatsAppAttachment`, `WhatsAppBotRuleNode`, `WhatsAppBotRuleEdge`, `WhatsAppBotRuleSession` and `WhatsAppScheduledResume` are `@permission_exempt_model`, so they have no permissions of their own and are hidden from Roles and Permissions. The conversation, message and attachment API viewsets set `permission_model = WhatsAppAccount` and follow the WhatsApp Account permissions. A conversation not linked to a record (`views/inbox.py`) and the bot's human handoff (`bot.py`) also check the `WhatsAppAccount` permission instead of the conversation one.

The API viewsets enforce the model's permissions and stay in the requester's company. Since v1.20.0 the serializers also refuse a client-supplied `company`, see [API: company is set by the server](#api-company-is-set-by-the-server).

## Voice notes in the inbox (v1.20.0, commit `ca8933114`)

Agents can record and send voice notes from the conversation panel, and audio messages play inside the chat.

**Recorder (`static/whatsapp/assets/js/whatsapp_panel.js`, `templates/whatsapp_inbox/conversation_panel.html`).** The script is now registered once through `WhatsappConfig.js_files = "whatsapp/assets/js/whatsapp_panel.js"` and sets each panel up through `initPanel(root)`, instead of loading on every render. The panel has a record/stop toggle (`#whatsapp-record-toggle`), a cancel button (`#whatsapp-record-cancel`) and a timer (`#whatsapp-record-timer`, `#whatsapp-record-time`). Recording uses `MediaRecorder` with the first supported type of `audio/ogg;codecs=opus`, `audio/webm;codecs=opus`, `audio/webm`, `audio/mp4` (the browser default when none is supported). When recording stops, the blob is wrapped in a `File` named `voice-note.<ogg|m4a|webm>` and placed into the normal attachment input (`#whatsapp-attachment-input`), so a voice note travels through the same send form as any attachment. Without `navigator.mediaDevices` or `MediaRecorder` an alert with the button's `data-error-unsupported` text is shown.

**Conversion (`audio.py`).** Meta only plays a message as a voice note when it is Opus in an Ogg container, and rejects formats such as webm or wav.

| Function | Behaviour |
|----------|-----------|
| `is_audio(content_type)` | true for any `audio/*` (parameters such as `;codecs=opus` are stripped) |
| `needs_conversion(content_type)` | true for audio not in `META_AUDIO_TYPES` = `audio/aac`, `audio/mp4`, `audio/mpeg`, `audio/amr`, `audio/ogg` |
| `convert_to_voice_note(uploaded_file, name="voice-note.ogg")` | finds `ffmpeg` with `shutil.which`; raises `AudioConversionError("ffmpeg is not installed on the server.")` if absent. Writes the upload to a temp directory, first tries a lossless re-wrap (`-c:a copy -f ogg`, enough for browser opus recordings), then re-encodes (`-c:a libopus -b:a 32k -ar 48000 -ac 1 -f ogg`). Each ffmpeg call times out after `CONVERT_TIMEOUT_SECONDS = 60`. Failing both raises `AudioConversionError("The audio could not be converted.")`. Returns a `SimpleUploadedFile` with content type `audio/ogg` |

`WhatsAppSendMessageView.form_valid` (`views/inbox.py`): if the attachment `needs_conversion`, it is converted; on `AudioConversionError` the user sees "This audio could not be prepared for WhatsApp. Try again." and the response is an empty **400**. The message type is then `audio` for audio attachments, `document` for other attachments and `text` without one (previously `document` or `text` only). `message_item.html` renders an audio attachment (`attachment.mime_type` starting with `audio/`) with an `<audio controls preload="none">` player and a download link fallback.

**Deployment note:** ffmpeg must be installed on the server for browser recordings (webm) to be sent.

## Load Bot Rule: default bot rules shipped by apps (v1.20.0, commit `ca8933114`)

`load_bot_rule.py` lets users load ready-made bot rules from the Bot Rules page. This app never names a specific model: any app lists JSON files in a `bot_rule_files` attribute on its `AppConfig` (the same idea as `automation_files` for Automations); Leads sets `bot_rule_files = ["load_bot_rule/bot_rule.json"]` in `horilla_crm/leads/apps.py`.

**JSON format.** A list of entries with `"model": "whatsapp.whatsappbotrule"` (other models are ignored), `fields` (`name`, `description`, `trigger_type` default `inbound_message`, `trigger_keywords`, `retrigger_cooldown_value` default 5, `retrigger_cooldown_unit` default `minutes`, `is_active` default true), `nodes` (`node_key`, `node_type`, `config`, `order`, `is_start`) and `edges` (`source`, `target`, `handle`, using node keys). A node `config` may carry `"content_type": {"app_label": ..., "model": ...}`, which `_resolve_config` swaps for `content_type_id` (a `HorillaContentType` lookup); if that model is not installed the whole rule is not loaded. `_iter_default_bot_rules()` reads every installed app's files, logging and skipping unreadable ones.

| Piece | Detail |
|-------|--------|
| Navbar action | `WhatsAppBotRuleNavbar` sets `enable_actions = True` and an `actions` menu with only **Load Bot Rule** (`#whatsapp-bot-rule-load`, `hx-get` to `whatsapp:load_bot_rule`, target `#modalBox`), shown with `whatsapp.add_whatsappbotrule`. The empty-list button of `WhatsAppBotRuleListView` (`no_record_add_button`) now also opens this modal, titled "Load Bot Rule", instead of the create form |
| `LoadBotRuleModalView` (`whatsapp:load_bot_rule`, `whatsapp-load-bot-rule/`) | HTMX only, needs `whatsapp.add_whatsappbotrule`. Template `whatsapp_bot_rule/load_bot_rule.html`. Context `bot_rules` (name, description, module = the app's `verbose_name`/label) and `accounts` (the active company's accounts) |
| `CreateSelectedBotRulesView` (`whatsapp:create_selected_bot_rules`, `whatsapp-create-selected-bot-rules/`) | HTMX only, `whatsapp.add_whatsappbotrule`. POST `account` and repeated `selected_bot_rules` (rule names). No valid account in the active company: "Please select a WhatsApp account." and a close script with status 400. A rule whose name already exists on the account is **skipped**. Messages: "Bot rules loaded successfully.", "%(created)s bot rule(s) loaded. %(skipped)s already exist and were skipped.", "All selected bot rules already exist." or "No bot rules were processed."; plus a warning "Turn on the bot for this account, or the loaded rules will not run." when something was created and `account.bot_enabled` is false. Responds with a reload-and-close script |
| `_create_rule` | All or nothing inside `transaction.atomic()`: the rule (account, company = active company or the account's, created/updated by the user), then its nodes, then its edges (`source_handle` from `handle`). Returns False without creating anything when a node's model is not installed |

**Default rule shipped by Leads: "Create Lead From New WhatsApp Number"** (`horilla_crm/leads/load_bot_rule/bot_rule.json`; trigger `inbound_message`, cooldown 0 minutes, active). On every inbound message the flow runs `search_record` nodes on `contact_number = {{conversation.contact_number}}`: `find-lead` (start node), then `find-contact`, then `find-account`. Each `found` branch goes to the `finish` (`end`) node; the last `not_found` goes to `create-lead` (`create_record` on `leads.lead`, mapping `title` = "WhatsApp Lead {{conversation.contact_number}}", `last_name`, `contact_number` from the conversation) which links the new lead to the conversation, then `welcome` (`message`: "Welcome! Thanks for contacting us. Our team will get back to you shortly.") and `finish`.

**Phone matching (`engine/nodes/record_actions.py`).** `_digits_only_phone_filters` now strips the separators `+`, space, `-`, `(`, `)`, `.`, `/` (`_PHONE_SEPARATORS`) with nested `Replace`, and compares the last `_PHONE_MATCH_DIGITS = 10` digits with `__endswith`: a search value longer than 10 digits uses its last 10, exactly 10 digits is used as is, and a shorter value is compared for equality (too short to match on a national number safely). So `7558020259` matches a stored `+91 7558020259` or `917558020259`.

**Diagram (`bot_rule_builder.js`).** An edge that jumps over columns (target more than `SKIP_EDGE_MIN_GAP = 200` px from its source) now leaves from the bottom of its source, and the target node moves to its own row when it has a parent more than one column back, so the edge is no longer hidden behind other nodes; its label sits at 25% of the curve instead of 50%.

**Meeting join link.** `generics/templates/partials/meeting_join_link.html` (used for meeting links on records) gets a copy button beside Join with title "Copy meeting URL": it copies `meeting_url` with `navigator.clipboard.writeText` (secure contexts) or a textarea and `execCommand('copy')`, and shows "Copied" for 1.5 seconds.

## API: company is set by the server

(v1.20.0, commit `173f5e0ab`) The WhatsApp API serializers used `fields = "__all__"`, so `company` was a writable foreign key: an authenticated user with WhatsApp permissions could send another company's id on create or change it on update, breaking company data separation. All six serializers in `api/serializers.py` — `WhatsAppAccountSerializer`, `WhatsAppTemplateSerializer`, `WhatsAppFlowSerializer`, `WhatsAppConversationSerializer`, `WhatsAppMessageSerializer`, `WhatsAppAttachmentSerializer` — now list `CompanyScopedSerializerMixin` (`horilla.api.mixins`) before `ModelSerializer`. Its `validate()` sets `attrs["company"]` to `get_active_company(request)` (or removes `company` when there is no active company), so a submitted company is ignored on create and update, matching the non-API create form flow.

`WhatsAppAccountSerializer.validate` calls `super().validate(attrs)` first, so the "one primary account per company" check (`is_primary`, error "Another primary WhatsApp account already exists.") runs against the server-derived company and not a value sent by the client. The same serializer still requires an app secret (`app_secret`) and keeps `access_token` write-only.

## Inbox and automations

Empty inbox states (no account, no messages) use `components/empty_state.html`. The WhatsApp delivery channel stays available on automations.

## Model names

The models carry a "WhatsApp" prefix in `verbose_name` and `verbose_name_plural` (WhatsApp Account, Conversation, Template, Flow, Message, Attachment, Bot Rule) so they are clear in permission and settings lists.

## Bot Rule builder

`views/flow_builder.py` serves the builder for one `WhatsAppBotRule`. The page (`WhatsAppBotRuleBuilderView`) uses the Horilla navbar with a Nodes / Diagram layout switch (the plain List layout is dropped); both layouts load `WhatsAppBotRuleBuilderContentView`, with `?layout=diagram` for the diagram. The builder script is `static/whatsapp/assets/js/bot_rule_builder.js`, loaded from the builder template.

| Action | Permission |
|--------|-----------|
| Open the builder (page, navbar, content) | `whatsapp.view_whatsappbotrule`; users with only this get a read-only builder (`can_change` is false in the content context) and no Add Node button |
| Add, edit or delete nodes and edges, and the row helper views (key/value, options, branches, rules, field mapping) | `whatsapp.change_whatsappbotrule` |

Nodes and edges have no permissions of their own: the node and edge delete views set `check_delete_permission = False` and rely on the rule's change permission.

Validation: the account form requires phone number id, display phone number, business account id, access token, webhook verify token and app secret; on edit the stored secrets stay required but a blank submit keeps the stored value. A rule has one start node: once it has one, the Start checkbox is removed from the node form for other nodes. An edge is rejected when it would create a loop (target already leads back to the source, or is the source).

## Changes in v1.21.1 (week of 2026-12-28)

- Load Bot Rule treats a non-numeric or oversized account id as no account: it shows "Please select a valid WhatsApp account." and answers 200, so HTMX closes the modal and shows the toast.
