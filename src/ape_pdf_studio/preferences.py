"""Shared per-user preferences for the desktop and command-line entry points."""
from PySide6.QtCore import QSettings

from .core.localization import DEFAULT_LANGUAGE, normalize_language


def application_settings():
    # Keep the original preference namespace across the product rename.
    return QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope, "APEX", "PDF Studio")


def saved_language(settings, default=DEFAULT_LANGUAGE):
    return normalize_language(settings.value("ui/language", default))
