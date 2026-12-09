"""Walkure Offline compatible recommendation calculation for beatoraja and BMZ Player.

The IRT formula and bundled model are ported from walkure-offline.  The
calculator deliberately has no GUI dependencies so it can run on a worker
thread and be covered by small unit tests.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path


STAR_RATING_MAPPING = [
    -1.733416, -1.267753, -1.005333, -0.773576, -0.492296,
    -0.295568, -0.117352, -0.024362, 0.131138, 0.250968,
    0.347091, 0.570961, 0.705563, 0.844181, 0.975833,
    1.091015, 1.253882, 1.379527, 1.630195, 1.742435,
    1.901627, 2.338225, 2.641079, 2.961704, 3.991477,
]

LAMPS = ("easy", "normal", "hard", "fullCombo")
LAMP_ORDINAL = {"failed": 1, "easy": 2, "normal": 3, "hard": 4, "fullCombo": 5}
LAMP_LABELS = {
    "failed": "FAILED",
    "easy": "EASY",
    "normal": "NORMAL",
    "hard": "HARD",
    "fullCombo": "FULL COMBO",
}
THETA_MIN = -20.0
THETA_MAX = 20.0
BISECTION_EPSILON = 1.0e-6
MODEL_FILENAME = "walkure-recommendation-model.json.gz"
CACHE_SCHEMA = 5
BMZ_LAMPS = {
    "Failed": "failed", "AssistEasy": "failed", "LightAssistEasy": "failed",
    "Easy": "easy", "Normal": "normal", "Hard": "hard", "ExHard": "hard",
    "FullCombo": "fullCombo", "Perfect": "fullCombo", "Max": "fullCombo",
}
COURSE_NAME_RE = re.compile(
    r"^GENOCIDE 2018 (?:発狂(?:初段|二段|三段|四段|五段|六段|七段|八段|九段|十段|皆伝)|overjoy)$",
    re.IGNORECASE,
)


def application_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    module_path = Path(__file__).resolve()
    if any(part.endswith(".zip") for part in module_path.parts):
        return Path(sys.executable).resolve().parent
    return module_path.parent


def normalize_beatoraja_lamp(clear_value) -> str | None:
    try:
        clear_value = int(clear_value)
    except (TypeError, ValueError):
        return None
    if clear_value in (1, 2, 3):
        return "failed"
    if clear_value == 4:
        return "easy"
    if clear_value == 5:
        return "normal"
    if clear_value in (6, 7):
        return "hard"
    if clear_value in (8, 9, 10):
        return "fullCombo"
    return None


def sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-value) if not math.isinf(value) else 0.0
        return 1.0 / (1.0 + z)
    z = math.exp(value) if not math.isinf(value) else 0.0
    return z / (1.0 + z)


def interpolate_piecewise_linear(value: float, xs: list[float], ys: list[float]) -> float:
    left = 0
    if value >= xs[-1]:
        left = len(xs) - 2
    elif value > xs[0]:
        for index in range(len(xs) - 1):
            if value <= xs[index + 1]:
                left = index
                break
    x0, x1 = xs[left], xs[left + 1]
    y0, y1 = ys[left], ys[left + 1]
    return y0 + ((y1 - y0) * (value - x0)) / (x1 - x0)


def _likelihood_derivative(theta: float, observations: list[dict]) -> float:
    total = 0.0
    for observation in observations:
        entry = observation["modelEntry"]
        ordinal = LAMP_ORDINAL[observation["clearLamp"]]
        thresholds = [-math.inf] + [entry["clearDifficulty"][lamp] for lamp in LAMPS] + [math.inf]
        upper = sigmoid(entry["chartDiscrimination"] * (theta - thresholds[ordinal]))
        lower = sigmoid(entry["chartDiscrimination"] * (theta - thresholds[ordinal - 1]))
        probability = lower - upper
        if probability <= 0.0:
            probability = sys.float_info.min
        upper_slope = entry["chartDiscrimination"] * upper * (1.0 - upper)
        lower_slope = entry["chartDiscrimination"] * lower * (1.0 - lower)
        total += (lower_slope - upper_slope) / probability
    return total


def estimate_player_rating(observations: list[dict]) -> dict:
    if not observations:
        raise ValueError("リコメンドモデルに一致するスコアがありません。")
    if (
        _likelihood_derivative(THETA_MAX, observations) > 0.0
        or _likelihood_derivative(THETA_MIN, observations) < 0.0
    ):
        raise ValueError("現在のランプ分布からリコメンド値を推定できません。")

    lower, upper = THETA_MIN, THETA_MAX
    while upper - lower > BISECTION_EPSILON:
        midpoint = (lower + upper) / 2.0
        if _likelihood_derivative(midpoint, observations) > 0.0:
            lower = midpoint
        else:
            upper = midpoint

    star = interpolate_piecewise_linear(upper, STAR_RATING_MAPPING, list(range(1, 26)))
    return {
        "theta": upper,
        "playerStarRating": float(f"{star:.2f}"),
        "observationCount": len(observations),
    }


def calculate_clear_probability(entry: dict, theta: float, target_lamp: str) -> float:
    if entry["clearDifficultyStarRatings"][target_lamp] is None:
        return 0.0
    difficulty = entry["clearDifficulty"][target_lamp]
    return sigmoid(entry["chartDiscrimination"] * (theta - difficulty))


def _entry_summary(entry: dict) -> dict:
    name = entry["name"]
    if entry["entryType"] == "course" and name.startswith("GENOSIDE 2018 段位認定 "):
        # The model preserves walkure.net's historical spelling.  The course
        # installed in NEW GENERATION is named "GENOCIDE 2018 ...".
        name = "GENOCIDE 2018 " + name.removeprefix("GENOSIDE 2018 段位認定 ")
    return {
        "entryType": entry["entryType"],
        "name": name,
        "md5": entry["md5"],
        "sha256": entry.get("_rianSha256"),
        "difficultyTableLevels": entry.get("difficultyTableLevels", {}),
    }


def build_recommendations(entries: list[dict], matched_scores: dict[str, dict], theta: float) -> list[dict]:
    recommendations = []
    for entry in entries:
        current_lamp = matched_scores.get(entry["md5"], {}).get("clearLamp")
        current_ordinal = LAMP_ORDINAL.get(current_lamp, 0)
        target_lamps = LAMPS[1:] if entry["entryType"] == "course" else LAMPS
        for target_lamp in target_lamps:
            if LAMP_ORDINAL[target_lamp] <= current_ordinal:
                continue
            probability = calculate_clear_probability(entry, theta, target_lamp)
            if probability >= 0.2:
                recommendations.append({
                    "chartEntry": _entry_summary(entry),
                    "currentClearLamp": current_lamp,
                    "targetClearLamp": target_lamp,
                    "clearDifficultyStarRating": entry["clearDifficultyStarRatings"][target_lamp],
                    "recommendationProbabilityPercent": float(f"{probability * 100.0:.2f}"),
                })
    recommendations.sort(
        key=lambda row: (-row["recommendationProbabilityPercent"], row["chartEntry"]["name"])
    )
    return recommendations


def build_reverse_recommendations(
    entries: list[dict], matched_scores: dict[str, dict], theta: float
) -> list[dict]:
    recommendations = []
    for entry in entries:
        clear_lamp = matched_scores.get(entry["md5"], {}).get("clearLamp")
        target_lamps = LAMPS[1:] if entry["entryType"] == "course" else LAMPS
        if clear_lamp not in target_lamps:
            continue
        probability = calculate_clear_probability(entry, theta, clear_lamp)
        if probability < 0.5:
            recommendations.append({
                "chartEntry": _entry_summary(entry),
                "clearLamp": clear_lamp,
                "clearDifficultyStarRating": entry["clearDifficultyStarRatings"][clear_lamp],
                "chartDiscrimination": entry["chartDiscrimination"],
                "recommendationProbabilityPercent": float(f"{probability * 100.0:.2f}"),
            })
    recommendations.sort(
        key=lambda row: (row["recommendationProbabilityPercent"], row["chartEntry"]["name"])
    )
    return recommendations


class WalkureCalculator:
    def __init__(self, model_path: str | os.PathLike | None = None, cache_dir: str = ".cache"):
        self.base_dir = application_base_dir()
        self.model_path = Path(model_path) if model_path else self.base_dir / "static" / MODEL_FILENAME
        self.cache_dir = Path(cache_dir)
        if not self.cache_dir.is_absolute():
            self.cache_dir = self.base_dir / self.cache_dir
        self.cache_path = self.cache_dir / "walkure_report.json"
        self.report_data_path = self.base_dir / "walkure_recommendations_data.js"
        self.report_html_path = self.base_dir / "walkure_recommendations.html"
        self._entries = None
        self._entries_by_md5 = None
        self._song_mapping_key = None
        self._md5_to_sha256s = None

    def load_model(self) -> list[dict]:
        if self._entries is not None:
            return self._entries
        if not self.model_path.exists():
            raise FileNotFoundError(f"Walkureモデルが見つかりません: {self.model_path}")
        with gzip.open(self.model_path, "rt", encoding="utf-8") as stream:
            entries = json.load(stream)
        if not isinstance(entries, list):
            raise ValueError("Walkureモデルの形式が不正です。")
        normalized = []
        for raw in entries:
            entry = dict(raw)
            entry["md5"] = str(entry["md5"]).lower()
            normalized.append(entry)
        self._entries = normalized
        self._entries_by_md5 = {entry["md5"]: entry for entry in normalized}
        return self._entries

    @staticmethod
    def _readonly_connection(path: Path):
        return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)

    @staticmethod
    def _file_signature(path: Path):
        stat = path.stat()
        return [str(path.resolve()), stat.st_size, stat.st_mtime_ns]

    @classmethod
    def sqlite_signature(cls, path):
        path = Path(path)
        signature = cls._file_signature(path)
        try:
            wal_signature = cls._file_signature(path.with_name(path.name + "-wal"))
        except FileNotFoundError:
            wal_signature = None
        return [signature, wal_signature]

    def source_key(self, score_db_path, songdata_db_path, table_dir, player_mode="beatoraja") -> dict:
        score_path = Path(score_db_path)
        song_path = Path(songdata_db_path)
        table_signatures = []
        if player_mode == "beatoraja":
            for path in sorted(Path(table_dir).glob("*.bmt")):
                table_signatures.append(self._file_signature(path))
        return {
            "schema": CACHE_SCHEMA,
            "playerMode": player_mode,
            "score": self.sqlite_signature(score_path),
            "songdata": self.sqlite_signature(song_path),
            "tables": table_signatures,
            "model": self._file_signature(self.model_path),
        }

    def load_cached_report(self, source_key):
        try:
            with self.cache_path.open("r", encoding="utf-8") as stream:
                payload = json.load(stream)
            if payload.get("sourceKey") != source_key:
                return None
            report = payload.get("report")
            if isinstance(report, dict):
                self.write_report_data(report)
                return report
        except (OSError, ValueError, TypeError):
            pass
        return None

    def save_cached_report(self, source_key: dict, report: dict):
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.cache_path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump({"sourceKey": source_key, "report": report}, stream, ensure_ascii=False)
        os.replace(temporary, self.cache_path)

    def write_report_data(self, report: dict):
        payload = json.dumps(report, ensure_ascii=False).replace("</script", "<\\/script")
        temporary = self.report_data_path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            stream.write("window.__ORAJA_HELPER_WALKURE__ = ")
            stream.write(payload)
            stream.write(";\n")
        os.replace(temporary, self.report_data_path)

    def _required_md5s(self) -> set[str]:
        required = set()
        for entry in self.load_model():
            if entry["entryType"] == "chart":
                required.add(entry["md5"])
            elif len(entry["md5"]) >= 128:
                chain = entry["md5"][-128:]
                required.update(chain[index:index + 32] for index in range(0, 128, 32))
        return required

    def _load_md5_to_sha256s(self, songdata_db_path: Path, player_mode) -> dict[str, set[str]]:
        signature = (player_mode, self.sqlite_signature(songdata_db_path))
        if self._song_mapping_key == signature and self._md5_to_sha256s is not None:
            return self._md5_to_sha256s

        required = sorted(self._required_md5s())
        mapping = {}
        table = "charts" if player_mode == "bmz" else "song"
        md5_column = "md5" if player_mode == "bmz" else "lower(md5)"
        with closing(self._readonly_connection(songdata_db_path)) as connection:
            for offset in range(0, len(required), 500):
                values = required[offset:offset + 500]
                placeholders = ",".join("?" for _ in values)
                rows = connection.execute(
                    f"SELECT lower(md5), lower(sha256) FROM {table} WHERE {md5_column} IN ({placeholders})",
                    values,
                )
                for md5, sha256 in rows:
                    if md5 and sha256:
                        mapping.setdefault(md5, set()).add(sha256)
        self._song_mapping_key = signature
        self._md5_to_sha256s = mapping
        return mapping

    @staticmethod
    def _load_best_score_lamps(score_db_path: Path) -> dict[str, str]:
        lamps = {}
        with closing(WalkureCalculator._readonly_connection(score_db_path)) as connection:
            for hash_value, clear_value in connection.execute("SELECT lower(sha256), clear FROM score"):
                lamp = normalize_beatoraja_lamp(clear_value)
                if not hash_value or not lamp:
                    continue
                previous = lamps.get(hash_value)
                if LAMP_ORDINAL[lamp] > LAMP_ORDINAL.get(previous, 0):
                    lamps[hash_value] = lamp
        return lamps

    @staticmethod
    def _load_genocide_courses(table_dir: Path) -> dict[str, dict]:
        courses = {}
        if not table_dir.exists():
            return courses
        for path in table_dir.glob("*.bmt"):
            try:
                with gzip.open(path, "rt", encoding="utf-8") as stream:
                    table = json.load(stream)
            except (OSError, ValueError, UnicodeError):
                continue
            if "NEW GENERATION" not in str(table.get("name", "")).upper():
                continue
            for course in table.get("course", []):
                name = str(course.get("name", "")).strip()
                if not COURSE_NAME_RE.fullmatch(name):
                    continue
                if "GAUGE_LR2" not in course.get("constraint", []):
                    continue
                hashes = [str(item.get("md5", "")).lower() for item in course.get("hash", [])]
                if len(hashes) == 4 and all(len(value) == 32 for value in hashes):
                    courses["".join(hashes)] = {"name": name, "md5s": hashes}
        return courses

    @staticmethod
    def _record_lamp(lamps, key, lamp):
        if lamp and LAMP_ORDINAL[lamp] > LAMP_ORDINAL.get(lamps.get(key), 0):
            lamps[key] = lamp

    def _load_bmz_scores_and_courses(self, score_path, library_path, sha_to_md5):
        courses = {}
        registered = {}
        with closing(self._readonly_connection(library_path)) as conn:
            if conn.execute("PRAGMA table_info(course_entries)").fetchall():
                rows = conn.execute("""
                    SELECT c.source, c.course_key, c.title,
                           lower(e.md5), lower(coalesce(nullif(e.sha256, ''), ch.sha256))
                    FROM courses c JOIN course_entries e ON e.course_id = c.id
                    LEFT JOIN charts ch ON ch.id = e.chart_id
                    WHERE c.kind = 'dan' AND c.gauge_constraint = 'lr2'
                    ORDER BY c.id, e.position
                """)
                for source, key, name, md5, sha in rows:
                    if COURSE_NAME_RE.fullmatch(name):
                        registered.setdefault((source, key, name), []).append((md5 or sha_to_md5.get(sha), sha))
        identities = {}
        for (source, key, name), charts in registered.items():
            md5s, shas = zip(*charts)
            if len(md5s) == 4 and all(md5s):
                chain = "".join(md5s)
                identities[source, key, name] = chain
                courses[chain] = {"name": name, "md5s": md5s, "sha256s": shas}

        lamps = {}
        with closing(self._readonly_connection(score_path)) as conn:
            for sha, clear in conn.execute("SELECT lower(chart_sha256), clear_type FROM score_best"):
                self._record_lamp(lamps, sha, BMZ_LAMPS.get(clear))
            columns = {row[1] for row in conn.execute("PRAGMA table_info(course_scores)")}
            if columns and identities:
                replay_filter = "WHERE replay_only = 0" if "replay_only" in columns else ""
                rows = conn.execute(f"""
                    SELECT source, course_key, title, chart_sha256s_json, clear_type
                    FROM course_scores {replay_filter}
                """)
                for source, key, name, raw_hashes, clear in rows:
                    expected = identities.get((source, key, name))
                    if expected is None:
                        continue
                    try:
                        shas = json.loads(raw_hashes)
                    except (TypeError, ValueError):
                        continue
                    if (
                        not isinstance(shas, list) or len(shas) != 4
                        or not all(isinstance(sha, str) for sha in shas)
                    ):
                        continue
                    shas = [sha.lower() for sha in shas]
                    md5s = [sha_to_md5.get(sha) for sha in shas]
                    if all(md5s) and "".join(md5s) == expected:
                        self._record_lamp(lamps, "".join(shas), BMZ_LAMPS.get(clear))
        return lamps, courses

    def build_matched_scores(self, score_db_path, songdata_db_path, table_dir, *,
                             player_mode="beatoraja") -> dict[str, dict]:
        entries = self.load_model()
        md5_to_shas = self._load_md5_to_sha256s(Path(songdata_db_path), player_mode)
        sha_to_md5 = {
            sha256: md5
            for md5, sha256s in md5_to_shas.items()
            for sha256 in sha256s
        }
        if player_mode == "bmz":
            score_lamps, genocide_courses = self._load_bmz_scores_and_courses(
                Path(score_db_path), Path(songdata_db_path), sha_to_md5
            )
        else:
            score_lamps = self._load_best_score_lamps(Path(score_db_path))
            genocide_courses = self._load_genocide_courses(Path(table_dir))
        course_lamps = {}
        course_score_hashes = {}
        for score_hash, lamp in score_lamps.items():
            if len(score_hash) != 256:
                continue
            component_md5s = [
                sha_to_md5.get(score_hash[offset:offset + 64])
                for offset in range(0, 256, 64)
            ]
            if not all(component_md5s):
                continue
            md5_chain = "".join(component_md5s)
            if md5_chain not in genocide_courses:
                continue
            previous = course_lamps.get(md5_chain)
            if LAMP_ORDINAL[lamp] > LAMP_ORDINAL.get(previous, 0):
                course_lamps[md5_chain] = lamp
                course_score_hashes[md5_chain] = score_hash

        course_rian_hashes = {}
        for md5_chain, course in genocide_courses.items():
            score_hash = course_score_hashes.get(md5_chain)
            if score_hash is None:
                installed = course.get("sha256s", (None,) * 4)
                component_shas = [
                    sha or min(md5_to_shas.get(md5, ()), default=None)
                    for md5, sha in zip(course["md5s"], installed)
                ]
                if all(component_shas):
                    score_hash = "".join(component_shas)
            if score_hash:
                course_rian_hashes[md5_chain] = hashlib.sha256(
                    (course["name"] + score_hash).encode("utf-8")
                ).hexdigest()
        matched = {}

        for entry in entries:
            model_md5 = entry["md5"]
            lamp = None
            if entry["entryType"] == "chart":
                chart_shas = sorted(md5_to_shas.get(model_md5, ()))
                preferred_sha = chart_shas[0] if chart_shas else None
                for score_key in chart_shas:
                    candidate = score_lamps.get(score_key)
                    if candidate and LAMP_ORDINAL[candidate] > LAMP_ORDINAL.get(lamp, 0):
                        lamp = candidate
                        preferred_sha = score_key
                entry["_rianSha256"] = preferred_sha
            elif len(model_md5) >= 128:
                course_md5_chain = model_md5[-128:]
                lamp = course_lamps.get(course_md5_chain)
                entry["_rianSha256"] = course_rian_hashes.get(course_md5_chain)
            if lamp:
                matched[model_md5] = {"clearLamp": lamp, "modelEntry": entry}
        return matched

    def calculate(self, score_db_path, songdata_db_path, table_dir, use_cache: bool = True, *,
                  player_mode="beatoraja") -> dict:
        source_key = self.source_key(score_db_path, songdata_db_path, table_dir, player_mode)
        if use_cache:
            cached = self.load_cached_report(source_key)
            if cached is not None:
                cached["cacheHit"] = True
                return cached

        started_at = time.monotonic()
        entries = self.load_model()
        matched = self.build_matched_scores(
            score_db_path, songdata_db_path, table_dir, player_mode=player_mode,
        )
        observations = list(matched.values())
        player_rating = estimate_player_rating(observations)
        report = {
            "generatedAt": int(time.time()),
            "playerRating": player_rating,
            "recommendation": build_recommendations(entries, matched, player_rating["theta"]),
            "reverseRecommendation": build_reverse_recommendations(
                entries, matched, player_rating["theta"]
            ),
            "matchedScoreCount": len(matched),
            "matchedCourseCount": sum(
                1 for value in matched.values() if value["modelEntry"]["entryType"] == "course"
            ),
            "calculationSeconds": time.monotonic() - started_at,
            "cacheHit": False,
        }
        self.save_cached_report(source_key, report)
        self.write_report_data(report)
        return report

