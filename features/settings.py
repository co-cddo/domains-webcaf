"""Settings for custom error pages and HTTP cookies in disposable Compose browser tests only."""

from webcaf.settings import *  # noqa: F403

DEBUG = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
