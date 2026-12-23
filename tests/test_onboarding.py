import csv
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from onboarding import ingest, parse, write_report

HEADER = b"account_code,plan,timezone,channel,enabled\n"
VALID = b"LAB-001,standard,UTC,portal,true\n"

class ImportTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
    def tearDown(self):
        self.db.close()

    def test_schema(self):
        with self.assertRaises(ValueError):
            parse(b"account_code,plan\nLAB-001,standard\n")
    def test_row_width(self):
        candidates, issues = parse(HEADER + b"LAB-001,standard,UTC,true\n")
        self.assertFalse(candidates)
        self.assertEqual(issues[0][-1], "column_count")
    def test_invalid_code_is_not_echoed(self):
        _, issues = parse(HEADER + b"bad,standard,UTC,portal,true\n")
        self.assertEqual(issues[0], (2, "", "invalid_account_code"))
    def test_basic_portal_rejected(self):
        self.assertEqual(parse(HEADER + b"LAB-001,basic,UTC,portal,true\n")[1][0][-1], "channel_not_allowed_for_plan")
    def test_duplicate_normalization(self):
        summary = ingest(self.db, HEADER + VALID + b" lab-001 ,STANDARD,UTC,PORTAL,TRUE\n")
        self.assertEqual((summary["inserted"], summary["issues"]), (1, 1))
        self.assertEqual(self.db.execute("SELECT reason FROM issues").fetchone()[0], "duplicate_row")
    def test_conflict_quarantines_both(self):
        summary = ingest(self.db, HEADER + VALID + b"LAB-001,premium,UTC,portal,true\n")
        self.assertEqual((summary["inserted"], summary["issues"]), (0, 2))
    def test_exact_replay(self):
        summary = ingest(self.db, HEADER + VALID)
        replay = ingest(self.db, HEADER + VALID)
        self.assertFalse(summary["replay"])
        self.assertTrue(replay["replay"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM imports").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM settings").fetchone()[0], 1)
    def test_cross_batch_same_settings(self):
        ingest(self.db, HEADER + VALID)
        changed = ingest(self.db, HEADER + b"lab-001,STANDARD,UTC,PORTAL,TRUE\n")
        self.assertEqual((changed["inserted"], changed["unchanged"]), (0, 1))
        self.assertFalse(changed["replay"])
    def test_cross_batch_changed_configuration_not_overwritten(self):
        ingest(self.db, HEADER + VALID)
        changed = ingest(self.db, HEADER + b"LAB-001,premium,UTC,portal,true\n")
        self.assertEqual((changed["inserted"], changed["issues"]), (0, 1))
        self.assertEqual(self.db.execute("SELECT plan FROM settings").fetchone()[0], "standard")
    def test_reports_match_summary(self):
        summary = ingest(self.db, HEADER + VALID + b"LAB-002,basic,UTC,portal,true\n")
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            write_report(self.db, summary, output)
            self.assertEqual(json.loads((output/"summary.json").read_text())["issues"], 1)
            with (output/"support_issues.csv").open() as f:
                self.assertEqual(len(list(csv.DictReader(f))), 1)
    def test_cli_fixture_and_replay(self):
        script = Path(__file__).resolve().parents[1] / "onboarding.py"
        fixture = script.parent / "data/configs.csv"
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "settings.sqlite"
            out = Path(folder) / "out"
            args = [sys.executable, str(script), "--input", str(fixture), "--db", str(db), "--output", str(out)]
            first = json.loads(subprocess.check_output(args, text=True))
            replay = json.loads(subprocess.check_output(args, text=True))
            self.assertEqual((first["rows"], first["inserted"], first["issues"]), (9, 3, 6))
            self.assertTrue(replay["replay"])
            self.assertTrue((out/"support_issues.csv").is_file())
    def test_bad_csv_no_db(self):
        script = Path(__file__).resolve().parents[1] / "onboarding.py"
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder/"bad.csv"
            source.write_text("wrong\n")
            db = folder/"settings.sqlite"
            result = subprocess.run([sys.executable, str(script), "--input", str(source), "--db", str(db), "--output", str(folder/"out")], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(db.exists())
