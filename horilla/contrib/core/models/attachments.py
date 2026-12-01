"""
This module defines the HorillaAttachment model,
"""

# Standard library imports
import logging
from html import unescape

from django.utils.html import escape, strip_tags
from django.utils.text import Truncator

# First party imports (Horilla)
from horilla.contrib.utils.methods import sanitize_html
from horilla.db import models
from horilla.urls import reverse_lazy
from horilla.utils.translation import gettext_lazy as _
from horilla.utils.upload import upload_path

# Local imports
from .base import HorillaContentType, HorillaCoreModel

logger = logging.getLogger(__name__)


class HorillaAttachment(HorillaCoreModel):
    """
    Model representing a generic attachment in the Horilla system.

    This model allows attaching files or notes to any model instance using
    Django's GenericForeignKey mechanism.
    """

    title = models.CharField(
        max_length=255, null=True, blank=True, verbose_name=_("Title")
    )
    content_type = models.ForeignKey(
        HorillaContentType,
        on_delete=models.CASCADE,
        verbose_name=_("Related Object Type"),
        help_text=_("The type of object this attachment is related to."),
    )
    object_id = models.PositiveIntegerField(
        verbose_name=_("Related Object ID"),
        help_text=_("The ID of the object this attachment is related to."),
    )
    related_object = models.GenericForeignKey("content_type", "object_id")
    file = models.FileField(
        _("File"),
        upload_to=upload_path,
        null=True,
        blank=True,
        help_text=_("Optional file attached to this record."),
    )
    description = models.TextField(
        _("Notes"),
        blank=True,
        null=True,
        help_text=_("Optional description or notes about the attachment."),
    )
    is_pinned = models.BooleanField(
        _("Pinned"),
        default=False,
        help_text=_("Pinned entries are shown first in the notes stream."),
    )

    class Meta:
        """
        Metadata for HorillaAttachment model.
        """

        verbose_name = _("Attachment")
        verbose_name_plural = _("Attachments")

    # Invisible tail added to a typed title that happens to equal the start of
    # its note, so it is not mistaken for the title older versions built.
    TITLE_MARK = "\u200b"

    @staticmethod
    def derive_title(description="", filename=""):
        """First words of the note, else the file name. Older versions saved this as the title."""
        text = " ".join(unescape(strip_tags(description or "")).split())
        if text:
            return Truncator(text).chars(60)
        return (filename or "").rsplit("/", 1)[-1]

    @staticmethod
    def store_title(title):
        """
        Title as it is stored: plain text with every markup character escaped.

        The note text keeps markup typed as text the same way, so a title can
        hold ``<img ...>`` as visible characters and never as an element.
        Escaping is stable when repeated, and the result always fits the column.
        """
        raw = unescape((title or "").strip())
        stored = escape(raw)
        while len(stored) > 254 and raw:
            raw = raw[:-1]
            stored = escape(raw)
        return stored

    @property
    def show_title(self):
        """
        True when the title was typed.

        Titles older versions built from the note (equal to its first words,
        saved without the mark) stay hidden, so existing notes do not repeat
        their text in a title strip.
        """
        if not (self.title or "").strip():
            return False
        derived = self.derive_title(
            self.description, self.file.name if self.file else ""
        )
        return self.title != self.store_title(derived)

    @property
    def title_html(self):
        """The title as safe HTML. It is escaped again here, so any row is safe to print."""
        return self.store_title((self.title or "").replace(self.TITLE_MARK, ""))

    @property
    def title_text(self):
        """The title as typed, for form inputs (the stored copy is escaped)."""
        return unescape((self.title or "").replace(self.TITLE_MARK, ""))

    @classmethod
    def history_create_label(cls, changes):
        """Wording for the History tab's creation entry: a note or an attachment."""
        values = (changes or {}).get("file")
        has_file = (
            isinstance(values, (list, tuple))
            and len(values) > 1
            and values[1] not in (None, "", "None")
        )
        return _("Attachment added") if has_file else _("Note added")

    @property
    def file_basename(self):
        """File name without its storage path."""
        return self.file.name.rsplit("/", 1)[-1] if self.file else ""

    @property
    def is_pdf(self):
        """True when the browser can show the file as a PDF."""
        return self.file_basename.lower().endswith(".pdf")

    @property
    def file_extension(self):
        """Upper-case extension without the dot, for the file type label."""
        name = self.file_basename
        return name.rsplit(".", 1)[-1].upper() if "." in name else ""

    @property
    def is_image(self):
        """True when the attached file is an image the browser can preview."""
        return self.file_basename.lower().endswith(
            (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
        )

    def history_source_col(self):
        """ "Related To" cell: Self for the listed record's own rows, else a link to the source record."""
        from horilla.contrib.generics.history import history_source_pill

        return history_source_pill(self)

    def clean(self):
        """Sanitize rich-text notes and escape the plain-text title to prevent XSS."""
        if self.description:
            self.description = sanitize_html(self.description)
        if self.title:
            stored = self.store_title(self.title.replace(self.TITLE_MARK, ""))
            derived = self.derive_title(
                self.description, self.file.name if self.file else ""
            )
            if stored and stored == self.store_title(derived):
                stored += self.TITLE_MARK
            self.title = stored or None

    def save(self, *args, **kwargs):
        """Ensure clean() runs on every save path, including admin and API."""
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        """
        Returns a human-readable string representation of the attachment.
        """
        if (self.title or "").strip():
            return self.title_text
        return self.file_basename or str(_("Note"))

    def get_detail_view_url(self):
        """
        Returns the URL for viewing the details of this attachment.

        Returns:
            str: URL for the detail view of the attachment.
        """
        return reverse_lazy("generics:notes_attachment_view", kwargs={"pk": self.pk})

    def get_edit_url(self):
        """
        Returns the URL for editing this attachment.

        Returns:
            str: URL for the edit view of the attachment.
        """
        return reverse_lazy("generics:notes_attachment_edit", kwargs={"pk": self.pk})

    def get_delete_url(self):
        """
        Returns the URL for deleting this attachment.

        Returns:
            str: URL for the delete view of the attachment.
        """
        return reverse_lazy("generics:notes_attachment_delete", kwargs={"pk": self.pk})
