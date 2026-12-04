# WhatsApp (`horilla.contrib.whatsapp`)

Company WhatsApp Business messaging: accounts, live chat on a record's Activity tab, templates, flows, bot rules, and an automation delivery channel.

## Webhooks

`api/webhook_views.py` receives Meta's callbacks. `WhatsAppAccount.verify_webhook_signature` checks the `X-Hub-Signature-256` header against the raw body and the account's app secret. A missing secret, a missing header, or a mismatch is rejected. The signature is `sha256=` plus the HMAC.

## Conversations

`_can_access_conversation` (`views/inbox.py`) follows the related record's view or change access when the conversation is linked. A conversation with no live related record (never linked, or the record was deleted) requires `whatsapp.view_whatsappconversation` or `whatsapp.change_whatsappconversation`. A superuser still passes. It is not open to every signed-in user.

A conversation belongs to a phone number, so it can be linked to a different record (for example a lead with the same number) than the record whose WhatsApp tab the user is on. When the tab is shown, `remember_conversation_grant` stores the conversation id in the session (`whatsapp_conversation_grants`, a `view` list and a `change` list; `change` only when the user may send). `_can_access_conversation(user, conversation, change=False, request=None)` and the websocket consumer accept a conversation granted that way through `session_has_conversation_grant`.

The API viewsets enforce the model's permissions and stay in the requester's company.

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
