"""Проверка воспроизводимости и целостности результатов учебного эксперимента."""
import csv
import json
import math
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class MonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.out = Path(cls.directory.name) / "experiment"
        subprocess.run([sys.executable, str(ROOT / "monitor.py"), "--out", str(cls.out)],
                       check=True, capture_output=True, text=True)
        cls.result = json.loads((cls.out / "results.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_import_counts(self):
        self.assertEqual(self.result["import"],
                         {"accepted": 2876, "duplicate": 1, "conflict": 1, "invalid": 3})

    def test_all_builtin_checks(self):
        self.assertEqual(len(self.result["checks"]), 9)
        self.assertTrue(all(self.result["checks"].values()))

    def test_expected_metrics(self):
        m = self.result["metrics"]
        self.assertEqual(m["n"], 2876)
        self.assertAlmostEqual(m["total"], 95716.34625, places=6)
        self.assertAlmostEqual(m["it"], 68306.50825, places=6)
        self.assertAlmostEqual(m["pue"], m["total"] / m["it"], places=10)
        self.assertEqual(m["alerts"], 8)

    def test_daily_coverage(self):
        days = {row[0]: row for row in self.result["days"]}
        self.assertEqual(len(days), 30)
        self.assertEqual(days["2026-11-02"][1], 92)
        self.assertEqual(days["2026-11-15"][6], 8)
        self.assertEqual(sum(x[6] for x in days.values()), 8)

    def test_database_integrity(self):
        with sqlite3.connect(self.out / "monitor.sqlite") as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("SELECT count(*) FROM samples").fetchone()[0], 2876)
            self.assertEqual(db.execute("SELECT count(*) FROM rejects").fetchone()[0], 5)
            total, it = db.execute("SELECT sum(total)*.25,sum(it)*.25 FROM samples").fetchone()
            self.assertTrue(math.isclose(total, self.result["metrics"]["total"], abs_tol=1e-7))
            self.assertTrue(math.isclose(it, self.result["metrics"]["it"], abs_tol=1e-7))

    def test_export_consistency(self):
        with (self.out / "daily.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 30)
        self.assertAlmostEqual(sum(float(row["total_kwh"]) for row in rows),
                               self.result["metrics"]["total"], places=6)
        self.assertEqual(sum(int(row["n"]) for row in rows), 2876)

    def test_repeat_import(self):
        subprocess.run([sys.executable, str(ROOT / "monitor.py"), "--out", str(self.out)],
                       check=True, capture_output=True, text=True)
        repeated = json.loads((self.out / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(repeated["import"], {"repeat_file": 1})
        self.assertEqual(repeated["metrics"], self.result["metrics"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
