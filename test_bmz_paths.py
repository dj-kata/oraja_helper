"""Exercise the Windows installer layouts using temporary, isolated BMZ data."""

from contextlib import chdir, closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from bmz_paths import bmz_database_paths, detect_installer_data_dir
from config import Config
from dataclass import DataBaseAccessor
from settings import SettingsWindow


def create_bmz_data(root, profile="player_2"):
    """Use the subset of BMZ's library and score schemas consumed by the helper."""
    folder = root / "profiles" / profile
    folder.mkdir(parents=True)
    (root / "config.toml").write_text(f'active_profile = "{profile}"', encoding="utf-8")
    with closing(sqlite3.connect(root / "library.db")) as db:
        db.executescript("""
            CREATE TABLE charts(id, sha256, md5, title, length_ms);
            INSERT INTO charts VALUES(1, 'sha', 'md5', 'Test chart', 90000);
            CREATE TABLE difficulty_tables(id, name, symbol);
            INSERT INTO difficulty_tables VALUES(1, 'Test table', '★');
            CREATE TABLE difficulty_table_entries(table_id, sha256, md5, title, level);
            INSERT INTO difficulty_table_entries VALUES(1, 'sha', 'md5', 'Test chart', '12');
        """)
    with closing(sqlite3.connect(folder / "score.db")) as db:
        db.executescript("""
            CREATE TABLE score_history(
                id INTEGER PRIMARY KEY, chart_sha256, played_at, clear_type, total_notes,
                ex_score, bp, arrange, arrange_2p, applied_double_option,
                fast_pgreat, slow_pgreat, fast_great, slow_great, fast_good, slow_good,
                fast_bad, slow_bad, fast_poor, slow_poor, fast_empty_poor, slow_empty_poor,
                old_ex_score, old_bp, old_clear_type
            );
        """)


def add_score(path, score):
    with closing(sqlite3.connect(path)) as db:
        db.execute("""
            INSERT INTO score_history VALUES(
                NULL, 'sha', ?, 'Hard', 100, ?, 2, 'Normal', NULL, NULL,
                95, 0, 3, 0, 0, 0, 0, 0, 2, 0, 0, 0, NULL, NULL, NULL
            )
        """, (int(time.time()), score))
        db.commit()


class BmzPathsTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "ユーザー A"
        self.home.mkdir()
        self.enterContext(chdir(self.home))
        self.roaming = self.home / "AppData" / "Roaming" / "BMZ Player"
        self.local = self.home / "AppData" / "Local"
        self.adjacent = self.local / "Programs" / "BMZ Player" / "data"
        self.enterContext(patch.dict(os.environ, {
            "LOCALAPPDATA": str(self.local), "APPDATA": str(self.roaming.parent),
            "BMZ_DATA_DIR": "",
        }))
        self.registry = MagicMock()
        self.registry.OpenKey.side_effect = FileNotFoundError
        self.enterContext(patch.dict("sys.modules", winreg=self.registry))
        self.config = Config()
        self.config.player_mode = "bmz"
        self.config.bmz_installer = True

    def test_roaming_then_migration_on_next_launch(self):
        create_bmz_data(self.roaming)
        self.config.bmz_path = "portable"
        self.config.select_player_path()
        self.assertEqual(self.config.oraja_path, str(self.roaming))
        self.config.save_config()
        create_bmz_data(self.adjacent, "migrated")
        restarted = Config()
        self.assertEqual(restarted.bmz_path, "portable")
        self.assertEqual(restarted.bmz_installer_data_path, "")
        self.assertEqual(restarted.oraja_path, str(self.adjacent))
        self.assertEqual(bmz_database_paths(restarted), (
            str(self.adjacent / "library.db"),
            str(self.adjacent / "profiles" / "migrated" / "score.db"),
        ))

    def test_custom_install_location_and_override(self):
        custom = self.home / "My Games" / "BMZ"
        create_bmz_data(custom / "data")
        create_bmz_data(self.adjacent)
        (custom / "bmz-player.exe").touch()
        self.registry.OpenKey.side_effect = None
        self.registry.QueryValueEx.return_value = (str(custom), 1)
        self.assertEqual(detect_installer_data_dir(), str(custom / "data"))
        os.environ["BMZ_DATA_DIR"] = str(self.home / "different data")
        self.assertEqual(detect_installer_data_dir(), os.environ["BMZ_DATA_DIR"])
        os.environ["BMZ_DATA_DIR"] = "relative"
        self.assertEqual(detect_installer_data_dir(), "")

    def test_no_fallback_to_old_data_or_working_directory(self):
        create_bmz_data(self.home / "data")
        self.config.select_player_path()
        self.assertEqual(bmz_database_paths(self.config), ("", ""))
        create_bmz_data(self.roaming)
        self.adjacent.mkdir(parents=True)
        self.config.select_player_path()
        acc = DataBaseAccessor()
        acc.set_config(self.config)
        self.assertFalse(acc.is_valid())
        self.assertEqual(acc.difftable.table_names, [])
        self.assertEqual(list(self.adjacent.iterdir()), [])
        self.assertIn("library.db", SettingsWindow._installer_problem(self.config))

    def test_invalid_installer_database_does_not_break_startup(self):
        create_bmz_data(self.roaming)
        self.config.select_player_path()
        acc = DataBaseAccessor()
        for name in ("profiles/player_2/score.db", "library.db"):
            with self.subTest(name=name), self.assertLogs("bmz_paths", level="WARNING"):
                path = self.roaming / name
                path.write_bytes(b"incomplete")
                acc.set_config(self.config)
                self.assertFalse(acc.is_valid())
                self.assertTrue(SettingsWindow._installer_problem(self.config))
                self.assertEqual(path.read_bytes(), b"incomplete")

    def test_legacy_portable_and_beatoraja(self):
        portable = self.home / "Portable BMZ"
        create_bmz_data(portable / "data")
        create_bmz_data(self.roaming)
        Path("config.json").write_text(json.dumps({
            "player_mode": "bmz", "oraja_path": str(portable), "beatoraja_path": "oraja",
        }), encoding="utf-8")
        config = Config()
        self.assertFalse(config.bmz_installer)
        acc = DataBaseAccessor()
        acc.set_config(config)
        self.assertTrue(acc.is_valid())
        self.assertEqual(acc.db_library, str(portable / "data" / "library.db"))
        config.player_mode = "beatoraja"
        config.select_player_path()
        config.save_config()
        self.assertEqual(Config().oraja_path, "oraja")
        self.assertEqual(Config().bmz_path, str(portable))

    def test_active_profile_missing_or_invalid_never_reads_other_scores(self):
        create_bmz_data(self.roaming, "default")
        self.config.select_player_path()
        toml = self.roaming / "config.toml"
        for value in ('"other"', '"../default"', '""', '42', '"broken'):
            with self.subTest(value=value):
                toml.write_text(f"active_profile = {value}", encoding="utf-8")
                self.assertTrue(SettingsWindow._installer_problem(self.config))
        toml.unlink()
        self.assertEqual(SettingsWindow._installer_problem(self.config), "")

    def test_installer_settings_history_and_monitoring(self):
        # Exercise real Tk callbacks and variables without requiring a display.
        import tkinter as tk
        interp = tk.Tcl()
        self.enterContext(patch.object(tk, "_default_root", interp))
        self.enterContext(patch("settings.tk.Toplevel"))
        self.enterContext(patch("settings.tk.Canvas"))
        self.enterContext(patch("settings.ttk"))
        errors = self.enterContext(patch("settings.messagebox"))
        create_bmz_data(self.roaming)
        create_bmz_data(self.adjacent, "other")
        score = self.roaming / "profiles" / "player_2" / "score.db"
        add_score(score, 170)
        config = Config()
        config.bmz_path = "portable"
        config.beatoraja_path = "oraja"
        window = SettingsWindow(MagicMock(), config)
        window.player_mode_var.set("bmz_installer")
        window.on_player_mode_changed()
        self.assertEqual(window.oraja_path_var.get(), str(self.adjacent))
        self.assertEqual(window.difftable.table_names, ["Test table"])
        with patch("settings.filedialog.askdirectory", return_value=str(self.roaming)):
            window.change_oraja_path()
        window.load_oraja_log()
        window.on_save()
        errors.showerror.assert_not_called()
        errors.showwarning.assert_not_called()
        saved = Config()
        self.assertEqual(saved.player_mode, "bmz")
        self.assertEqual(saved.bmz_installer_data_path, str(self.roaming))
        self.assertEqual(saved.bmz_path, "portable")
        self.assertEqual(saved.beatoraja_path, "oraja")
        acc = DataBaseAccessor()
        acc.set_config(saved)
        self.assertEqual(acc.db_score, str(score))
        self.assertEqual(acc.db_songdata, str(self.roaming / "library.db"))
        self.assertEqual(acc.manage_results.all_results[0].difficulties, ["★12"])
        self.assertFalse(acc.reload_db())
        add_score(score, 193)
        self.assertTrue(acc.reload_db())
        self.assertEqual(acc.read_one_result(), 1)
        self.assertEqual([r.score for r in acc.manage_results.all_results], [170, 193])
        window = SettingsWindow(MagicMock(), saved)
        self.assertEqual(window.player_mode_var.get(), "bmz_installer")
        window.detect_bmz_path()
        window.on_save()
        self.assertEqual(Config().oraja_path, str(self.adjacent))
        self.assertEqual(Config().bmz_installer_data_path, "")


if __name__ == "__main__":
    unittest.main()
