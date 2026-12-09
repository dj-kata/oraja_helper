import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from config import Config
from dataclass import ManageResults


class TweetSummaryTest(unittest.TestCase):
    def test_walkure_rating_follows_uptime_and_respects_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            config_path.write_text("{}", encoding="utf-8")
            with patch.object(ManageResults, "load"), patch.object(ManageResults, "save"):
                results = ManageResults()
            results.set_config(Config(config_path))

            with patch("dataclass.webbrowser.open") as browser:
                for rating, enabled in ((18.0, True), (None, True), (18.0, False)):
                    with self.subTest(rating=rating, enabled=enabled):
                        self.assertEqual(results.config.enable_tweet_walkure_rating, enabled)
                        results.tweet_summary(walkure_rating=rating)
                        url = browser.call_args.args[0]
                        lines = parse_qs(urlsplit(url).query)["text"][0].splitlines()
                        uptime = next(i for i, line in enumerate(lines) if line.startswith("uptime: "))
                        self.assertEqual(
                            lines[uptime + 1],
                            "発狂BMS: ★18.00" if rating is not None and enabled else "#oraja_helper",
                        )
                        if rating is None:
                            results.config.enable_tweet_walkure_rating = False
                            results.config.save_config()
                            results.config = Config(config_path)
