"""Streamlit integration checks in a temporary data directory."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from data import HERE, TABLES


class PageCases(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.enterContext(patch("events.DB_PATH", root / "offline.sqlite3"))
        self.tables = root / "outputs" / "tables"
        self.tables.mkdir(parents=True)
        original = HERE.parent / "online_retail_project"
        shutil.copyfile(original / "config.json", root / "config.json")
        for spec in TABLES.values():
            shutil.copyfile(original / "outputs" / "tables" / spec["file"], self.tables / spec["file"])
        self.enterContext(patch.dict(os.environ, {"RETAILPILOT_DATA_DIR": str(root)}))
        self.page = AppTest.from_file(str(HERE / "app.py"), default_timeout=20)

    def test_switch_reversal_and_first_month(self):
        page = self.page.run()
        self.assertFalse(page.exception)
        page.selectbox[0].select("2011-08").run()
        self.assertFalse(page.exception)
        self.assertTrue(any("方向反转" in w.value for w in page.warning))
        page.selectbox[0].select("2011-01").run()
        self.assertFalse(page.exception)
        self.assertFalse(any("方向反转" in w.value for w in page.warning))
        self.assertTrue(any("2010-12" in info.value for info in page.info))

    def test_missing_p99_keeps_month_visible(self):
        (self.tables / "b_p99_sensitivity.csv").unlink()
        page = self.page.run()
        self.assertFalse(page.exception)
        self.assertTrue(page.warning)
        self.assertIn("2,769", page.metric[1].value)

    def test_missing_main_stops_results(self):
        (self.tables / "b_monthly.csv").unlink()
        page = self.page.run()
        self.assertFalse(page.exception)
        self.assertTrue(page.error)
        self.assertFalse(page.metric)
