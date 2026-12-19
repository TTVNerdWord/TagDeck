"""Application-specific errors with messages intended for the UI."""


class TagDeckError(Exception):
    """Base class for expected, user-facing failures."""


class ConfigError(TagDeckError):
    """The configuration file is missing required data or is invalid."""


class TrackerError(TagDeckError):
    """A tracker could not be fetched or understood."""


class AudioError(TagDeckError):
    """An audio file could not be read or written."""


class CoverError(TagDeckError):
    """A configured cover image is missing or not a supported image."""


class PreviewError(TagDeckError):
    """A preview can no longer be used."""


class ConversionError(TagDeckError):
    """Audio conversion could not be started or completed."""


class SendError(TagDeckError):
    """A zip or Taildrop transfer could not be prepared or sent."""
