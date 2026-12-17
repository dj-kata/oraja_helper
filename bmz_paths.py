"""Locate BMZ Player's existing Windows data without creating or moving any files."""

from contextlib import closing
import logging
import os
from pathlib import Path
import re
import sqlite3
import tomllib

# BMZ Player's Inno Setup AppId; the per-user installer may be pointed elsewhere.
_UNINSTALL_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    r"\D519C28F-4D6B-4E80-B38A-83DFBD0E7C15_is1"
)


def _registered_install_dir() -> Path | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY) as key:
            root = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
        if root.is_absolute() and (root / "bmz-player.exe").is_file():
            return root
    except (ImportError, OSError, TypeError, ValueError):
        pass
    return None


def detect_installer_data_dir() -> str:
    """Mirror bmz-player/src/paths.rs, looking only for existing data.

    v0.5.2 normally uses Roaming. Newer versions may migrate it into the
    installation. An existing adjacent data directory wins even if incomplete:
    falling back to another copy could display a stale profile's scores.
    """
    override = os.environ.get("BMZ_DATA_DIR")
    if override:
        # A relative override depends on BMZ's working directory, not ours.
        return override if Path(override).is_absolute() else ""

    root = _registered_install_dir()
    local = os.environ.get("LOCALAPPDATA")
    if not root and local and Path(local).is_absolute():
        root = Path(local) / "Programs" / "BMZ Player"
    if root and (root / "data").exists():
        return str(root / "data")

    roaming = os.environ.get("APPDATA")
    if roaming and Path(roaming).is_absolute():
        data = Path(roaming) / "BMZ Player"
        if data.is_dir():
            return str(data)
    return ""


def bmz_data_dir(config) -> Path | None:
    """Installer selection holds a data directory; portable holds the exe directory."""
    if not config.oraja_path:
        return None  # Never pick up ./data from the helper's working directory.
    root = Path(config.oraja_path)
    return root if getattr(config, "bmz_installer", False) else root / "data"


def _usable_db(path: Path, query: str) -> str:
    """Don't feed an unrelated or uninitialized SQLite file to the DB monitor."""
    if path.is_file():
        try:
            uri = f"{path.resolve().as_uri()}?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
                db.execute(query)
        except (OSError, sqlite3.Error):
            logging.getLogger(__name__).warning("BMZのDBを開けません: %s", path, exc_info=True)
            return ""
    # Keep the expected path if BMZ has not created the database yet.
    return str(path)


def bmz_library_path(config) -> str:
    data = bmz_data_dir(config)
    if not data:
        return ""
    path = data / "library.db"
    if getattr(config, "bmz_installer", False):
        return _usable_db(path, "SELECT 1 FROM charts, difficulty_tables, difficulty_table_entries LIMIT 0")
    return str(path)


def bmz_database_paths(config) -> tuple[str, str]:
    """Return library.db and the selected profile's score.db from the same root."""
    data = bmz_data_dir(config)
    if data is None:
        return "", ""
    library = bmz_library_path(config)
    try:
        with (data / "config.toml").open("rb") as stream:
            profile = tomllib.load(stream).get("active_profile", "default")
    except FileNotFoundError:
        profile = "default"
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        logging.getLogger(__name__).warning("BMZのconfig.tomlを読み込めません")
        return library, ""

    # Same profile ID rules as BMZ's validate_profile_id; never use another profile.
    if not isinstance(profile, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", profile):
        logging.getLogger(__name__).warning("BMZのactive_profileが不正です")
        return library, ""
    score = data / "profiles" / profile / "score.db"
    if getattr(config, "bmz_installer", False):
        return library, _usable_db(score, "SELECT id FROM score_history LIMIT 0")
    return library, str(score)
