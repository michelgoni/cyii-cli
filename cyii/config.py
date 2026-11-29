"""Filesystem locations, private-file permissions and defaults."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "cyii"
SESSION_FILENAME = "session.json"

DATA_DIRNAME = "cyii-data"
DB_FILENAME = "cyii.db"
INVOICES_DIRNAME = "invoices"

DIR_MODE = 0o700
FILE_MODE = 0o600

# Chrome on macOS: a stock Python user agent is refused by the portal's WAF.
DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class ConfigError(RuntimeError):
    """Raised when a private file cannot be trusted."""


def config_dir() -> Path:
    """Directory that holds the session file, private to the user."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / APP_NAME
    return Path.home() / ".config" / APP_NAME


def session_path() -> Path:
    return config_dir() / SESSION_FILENAME


def data_dir() -> Path:
    """Directory that holds the archive: the database and the invoice PDFs."""
    return Path.home() / DATA_DIRNAME


def db_path() -> Path:
    return data_dir() / DB_FILENAME


def invoices_dir() -> Path:
    return data_dir() / INVOICES_DIRNAME


def ensure_private_dir(path: Path) -> Path:
    """Create ``path`` with mode 0700 and tighten it if it is more open."""
    path.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
    if (path.stat().st_mode & 0o777) != DIR_MODE:
        os.chmod(path, DIR_MODE)
    return path


def require_private_file(path: Path) -> None:
    """Refuse to use ``path`` unless it is a regular file with mode 0600."""
    check_file_mode(path.stat().st_mode, path)


def check_file_mode(mode: int, path: Path) -> None:
    """Refuse a file mode that is not exactly 0600 (group/other access)."""
    if (mode & 0o777) != FILE_MODE:
        raise ConfigError(
            f"{path} has mode {mode & 0o777:04o}, expected {FILE_MODE:04o}; "
            f"refusing to use it (run: chmod 600 {path})"
        )
