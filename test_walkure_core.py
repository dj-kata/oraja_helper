import gzip
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from walkure_core import WalkureCalculator, estimate_player_rating


def model_entry(md5, entry_type="chart"):
    return {
        "entryType": entry_type,
        "name": "test course" if entry_type == "course" else "test chart",
        "difficultyTableLevels": {"dan": "1"} if entry_type == "course" else {"insane": "1"},
        "md5": md5,
        "chartDiscrimination": 1.0,
        "clearDifficulty": {"easy": -1.0, "normal": 0.0, "hard": 1.0, "fullCombo": 2.0},
        "clearDifficultyStarRatings": {"easy": 1.0, "normal": 2.0, "hard": 3.0, "fullCombo": 4.0},
    }


class WalkureMathTest(unittest.TestCase):
    def test_symmetric_extreme_observations_estimate_midpoint(self):
        entry = model_entry("a" * 32)
        observations = [
            {"clearLamp": "failed", "modelEntry": entry},
            {"clearLamp": "fullCombo", "modelEntry": entry},
        ]
        result = estimate_player_rating(observations)
        self.assertAlmostEqual(result["theta"], 0.5, places=5)
        self.assertEqual(result["observationCount"], 2)


class WalkureCourseTest(unittest.TestCase):
    def test_bmz_course_and_chart_lamps_and_wal_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            md5s = [f"{i:032x}" for i in range(1, 5)]
            shas = [f"{i:064x}" for i in range(11, 15)]
            name = "GENOCIDE 2018 発狂初段"
            chain = "".join(md5s)
            model = root / "model.json.gz"
            with gzip.open(model, "wt") as stream:
                json.dump([model_entry(md5s[0]), model_entry(chain, "course")], stream)
            library = root / "library.db"
            with sqlite3.connect(library) as conn:
                conn.executescript("""
                    CREATE TABLE charts (id INTEGER PRIMARY KEY, md5 TEXT, sha256 TEXT);
                    CREATE TABLE courses (id INTEGER, source TEXT, course_key TEXT, title TEXT,
                                          kind TEXT, gauge_constraint TEXT);
                    CREATE TABLE course_entries (course_id INTEGER, position INTEGER,
                                                 md5 TEXT, sha256 TEXT, chart_id INTEGER);
                    INSERT INTO courses VALUES (1, 'table:test', 'test#1', 'GENOCIDE 2018 発狂初段',
                                                'dan', 'lr2');
                """)
                for i, (md5, sha) in enumerate(zip(md5s, shas), 1):
                    conn.execute("INSERT INTO charts VALUES (?, ?, ?)", (i, md5, sha))
                    conn.execute("INSERT INTO course_entries VALUES (1, ?, ?, '', ?)", (i, md5, i))
            score = root / "score.db"
            calculator = WalkureCalculator(model_path=model, cache_dir=root / "cache")
            calculator.report_data_path = root / "report.js"
            conn = sqlite3.connect(score)
            try:
                conn.executescript("""
                    PRAGMA journal_mode=WAL;
                    PRAGMA wal_autocheckpoint=0;
                    CREATE TABLE score_best (chart_sha256 TEXT, clear_type TEXT);
                    CREATE TABLE course_scores (source TEXT, course_key TEXT, title TEXT,
                                                 chart_sha256s_json TEXT, clear_type TEXT, replay_only INTEGER);
                """)
                conn.execute("INSERT INTO score_best VALUES (?, 'Easy')", (shas[0],))
                conn.execute("INSERT INTO course_scores VALUES (?, ?, ?, ?, 'Hard', 1)",
                             ('table:test', 'test#1', name, json.dumps(shas)))
                conn.commit()
                initial = calculator.calculate(score, library, None, player_mode="bmz")
                self.assertEqual(initial["matchedCourseCount"], 0)
                self.assertTrue(calculator.calculate(score, library, None, player_mode="bmz")["cacheHit"])
                db_mtime = score.stat().st_mtime_ns
                conn.execute("INSERT INTO course_scores VALUES (?, ?, ?, ?, 'Normal', 0)",
                             ('table:test', 'test#1', name, json.dumps(shas)))
                conn.commit()
                self.assertEqual(score.stat().st_mtime_ns, db_mtime)
                updated = calculator.calculate(score, library, None, player_mode="bmz")
                self.assertFalse(updated["cacheHit"])
                self.assertEqual(updated["matchedCourseCount"], 1)
                matched = calculator.build_matched_scores(score, library, None, player_mode="bmz")
                self.assertEqual(matched[md5s[0]]["clearLamp"], "easy")
                self.assertEqual(matched[chain]["clearLamp"], "normal")
                self.assertEqual(matched[chain]["modelEntry"]["_rianSha256"],
                                 hashlib.sha256((name + "".join(shas)).encode()).hexdigest())
            finally:
                conn.close()

    def test_genocide_course_md5_chain_maps_to_beatoraja_sha256_chain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            table_dir = root / "table"
            table_dir.mkdir()
            component_md5s = [f"{index:032x}" for index in range(1, 5)]
            component_sha256s = [f"{index:064x}" for index in range(11, 15)]
            chart_md5 = "f" * 32
            chart_sha256s = ["a" * 64, "b" * 64]
            course_model_md5 = "00000000002000000000000000005190" + "".join(component_md5s)
            model_path = root / "model.json.gz"
            with gzip.open(model_path, "wt", encoding="utf-8") as stream:
                json.dump(
                    [model_entry(course_model_md5, "course"), model_entry(chart_md5)],
                    stream,
                )

            table = {
                "name": "NEW GENERATION 発狂難易度表",
                "course": [{
                    "name": "GENOCIDE 2018 発狂初段",
                    "constraint": ["MIRROR", "GAUGE_LR2"],
                    "hash": [{"md5": value} for value in component_md5s],
                }],
            }
            with gzip.open(table_dir / "new-generation.bmt", "wt", encoding="utf-8") as stream:
                json.dump(table, stream, ensure_ascii=False)

            song_db = root / "songdata.db"
            with sqlite3.connect(song_db) as connection:
                connection.execute("CREATE TABLE song (md5 TEXT, sha256 TEXT)")
                connection.executemany(
                    "INSERT INTO song VALUES (?, ?)", zip(component_md5s, component_sha256s)
                )
                connection.executemany(
                    "INSERT INTO song VALUES (?, ?)",
                    [(chart_md5, sha256) for sha256 in chart_sha256s],
                )

            score_db = root / "score.db"
            with sqlite3.connect(score_db) as connection:
                connection.execute("CREATE TABLE score (sha256 TEXT, mode INTEGER, clear INTEGER)")
                connection.execute(
                    "INSERT INTO score VALUES (?, ?, ?)",
                    ("".join(component_sha256s), 10000, 6),
                )
                connection.executemany(
                    "INSERT INTO score VALUES (?, ?, ?)",
                    [(chart_sha256s[0], 0, 1), (chart_sha256s[1], 0, 7)],
                )

            calculator = WalkureCalculator(model_path=model_path, cache_dir=root / "cache")
            matched = calculator.build_matched_scores(score_db, song_db, table_dir)

            self.assertEqual(matched[course_model_md5]["clearLamp"], "hard")
            self.assertEqual(matched[chart_md5]["clearLamp"], "hard")
            expected_course_hash = hashlib.sha256(
                ("GENOCIDE 2018 発狂初段" + "".join(component_sha256s)).encode("utf-8")
            ).hexdigest()
            self.assertEqual(
                matched[course_model_md5]["modelEntry"]["_rianSha256"],
                expected_course_hash,
            )
            self.assertEqual(
                matched[chart_md5]["modelEntry"]["_rianSha256"], chart_sha256s[1]
            )


if __name__ == "__main__":
    unittest.main()
