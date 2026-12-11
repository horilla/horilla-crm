"""
Audio preparation for outbound WhatsApp messages.

Meta only plays a message as a voice note when it is Opus audio in an Ogg
container, and rejects formats such as webm (what browsers record) or wav.
Anything that isn't already one of the formats Meta accepts is converted to
ogg/opus with ffmpeg before it is uploaded.
"""

# Standard library imports
import logging
import os
import shutil
import subprocess
import tempfile

# Third-party imports (Django)
from django.core.files.uploadedfile import SimpleUploadedFile

logger = logging.getLogger(__name__)

# Audio types Meta accepts as-is for an audio message.
META_AUDIO_TYPES = {
    "audio/aac",
    "audio/mp4",
    "audio/mpeg",
    "audio/amr",
    "audio/ogg",
}

CONVERT_TIMEOUT_SECONDS = 60


class AudioConversionError(Exception):
    """The audio could not be converted to a format WhatsApp accepts."""


def _base_type(content_type):
    """The MIME type without parameters, e.g. 'audio/webm;codecs=opus' -> 'audio/webm'."""
    return (content_type or "").split(";")[0].strip().lower()


def is_audio(content_type):
    """True for any audio upload."""
    return _base_type(content_type).startswith("audio/")


def needs_conversion(content_type):
    """True for audio that Meta would reject as it is (webm, wav, ...)."""
    base = _base_type(content_type)
    return base.startswith("audio/") and base not in META_AUDIO_TYPES


def _run_ffmpeg(ffmpeg, source, target, codec_args):
    """Run one ffmpeg conversion; True when it produced a non-empty file."""
    command = [ffmpeg, "-y", "-v", "error", "-i", source, "-vn", *codec_args, target]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=CONVERT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        logger.exception("ffmpeg could not be run")
        return False
    if completed.returncode != 0:
        logger.info("ffmpeg failed: %s", completed.stderr.decode(errors="replace"))
        return False
    return os.path.exists(target) and os.path.getsize(target) > 0


def convert_to_voice_note(uploaded_file, name="voice-note.ogg"):
    """
    Convert an uploaded audio file to ogg/opus and return it as an uploaded
    file. Browser recordings are already opus, so they are only re-wrapped
    (fast, lossless); anything else is re-encoded. Raises AudioConversionError.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AudioConversionError("ffmpeg is not installed on the server.")

    with tempfile.TemporaryDirectory() as workdir:
        source = os.path.join(workdir, "input")
        target = os.path.join(workdir, "output.ogg")
        with open(source, "wb") as handle:
            for chunk in uploaded_file.chunks():
                handle.write(chunk)

        converted = _run_ffmpeg(
            ffmpeg, source, target, ["-c:a", "copy", "-f", "ogg"]
        ) or _run_ffmpeg(
            ffmpeg,
            source,
            target,
            ["-c:a", "libopus", "-b:a", "32k", "-ar", "48000", "-ac", "1", "-f", "ogg"],
        )
        if not converted:
            raise AudioConversionError("The audio could not be converted.")

        with open(target, "rb") as handle:
            data = handle.read()

    return SimpleUploadedFile(name, data, content_type="audio/ogg")
