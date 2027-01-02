"""
Version information for the whatsapp app
"""

from horilla.utils.translation import gettext_lazy as _

__version__ = "1.0.5"
__module_name__ = "Whatsapp"
__description__ = _(
    "WhatsApp Business messaging for records, with company accounts, "
    "live chat on the Activity tab, templates, flows, bot rules, and an "
    "automation delivery channel."
)
__icon__ = "whatsapp/assets/icons/whatsapp.svg"

__1_0_5__ = _(
    "Load Bot Rule shows an error for an invalid or missing "
    "WhatsApp account instead of a server error or a modal that "
    "stays open."
)

__1_0_4__ = _(
    "The WhatsApp tab shows on every record of a model that has one, "
    "and the panel says whether there is no active WhatsApp account or "
    "the record has no phone number. An opportunity chats on the phone "
    "number of its primary contact. An invalid account, flow, module or "
    "branch id shows an error in the template and bot rule forms and "
    "the bot rule builder, instead of a server error. Conversations, "
    "messages and attachments follow the WhatsApp account permission, "
    "and the human handoff of the bot uses it too."
)

__1_0_3__ = _(
    "Agents record and send voice notes from the conversation panel, audio "
    "messages play in the chat, and webm and wav audio is converted to "
    "ogg/opus with ffmpeg. A Load Bot Rule action loads the default bot "
    "rules apps provide, and Leads ships a default rule that creates a lead"
    " for a new WhatsApp number. API clients can no longer create or move "
    "WhatsApp records into another company, and the meeting join link has a"
    " copy button."
)

__1_0_2__ = _(
    "The Bot Rule builder is rebuilt with the Horilla navbar and layout "
    "switch, with stricter account, start node and edge validation. It "
    "opens read-only for users who can view bot rules, the rule's change "
    "permission manages its nodes and edges, and its script has its own "
    "file. Model names are prefixed WhatsApp in permission and settings "
    "lists. A conversation opens and sends from a record's WhatsApp tab "
    "even when it is linked to another record with the same phone number."
)

__1_0_1__ = _(
    "Verify the Meta signature on incoming webhooks. Check access on "
    "conversations that have no linked record. The API enforces model "
    "permissions and company scope. The WhatsApp channel stays available "
    "on automations. Inbox empty states use the shared empty state."
)

__1_0_0__ = _(
    "Add live chat updates, an Activity tab, a connection test and an "
    "automation delivery channel. Template variables can use a record's "
    "related contacts. The bot does not greet a Flow reply, keywords match "
    "whole words, and chat messages send in the background. List pages use "
    "the field-aware search."
)
