import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dataclass import ManageResults, OneResult


class ReceiptTest(unittest.TestCase):
    def test_repeated_result_keeps_new_clear_and_single_play(self):
        with patch.object(ManageResults, "load"), patch.object(ManageResults, "save"):
            results = ManageResults()
        results.config = SimpleNamespace(autoload_offset=24)
        fields = dict(
            title="Endeavor [DELAY-E]", difficulties=["sl10"], sha256="a" * 64,
            score=3387, score_rate="76.22", bp=79, lamp=5,
            judge=[1600, 187, 100, 50, 29, 0], notes=1966,
            date=int(results.start_time.timestamp()),
        )
        results.add_result(OneResult(**fields, pre_lamp=1, pre_score=3000, pre_bp=90))
        # A second pipe event sees the first copy as its previous best.
        results.add_result(
            OneResult(**fields, pre_lamp=5, pre_score=3387, pre_bp=79),
            replace_duplicate=True,
        )
        results.update_stats()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "updates.xml"
            results.write_updates_xml(output)
            root = ET.parse(output).getroot()
        self.assertEqual(root.findtext("playcount"), "1")
        self.assertEqual(root.findtext("Result/lamp"), "5")
        self.assertEqual(root.findtext("Result/pre_lamp"), "1")
        self.assertEqual(root.findtext("Result/diff_score"), "+387")
        self.assertEqual(root.findtext("Result/diff_bp"), "-11")
