import json
from pathlib import Path
import tempfile
import unittest

from parallel_ci import allocate, browser_reports, input_key, verify_cases, verify_groups


class ParallelCITest(unittest.TestCase):
    def test_weighted_groups_are_complete_and_balanced(self):
        self.assertIsNotNone(allocate)
        self.assertEqual(allocate(["a", "b", "c", "d"], {"a": 9, "b": 3, "c": 3, "d": 3}, 2),
                         [["a"], ["b", "c", "d"]])
        with self.assertRaises(ValueError):
            allocate(["a", "a"], {}, 2)

    def test_browser_rejects_duplicate_missing_and_skipped_specs(self):
        self.assertIsNotNone(browser_reports)
        with tempfile.TemporaryDirectory() as directory:
            a = Path(directory) / "a.xml"
            b = Path(directory) / "b.xml"
            good = '<testsuites><testsuite file="cypress/integration/a.js" tests="1"><testcase name="visible"/></testsuite></testsuites>'
            a.write_text(good)
            browser_reports([a], ["cypress/integration/a.js"])
            b.write_text(good)
            with self.assertRaises(ValueError):
                browser_reports([a, b], ["cypress/integration/a.js", "cypress/integration/b.js"])
            a.write_text(good.replace('name="visible"/>', 'name="visible"><skipped/></testcase>'))
            with self.assertRaises(ValueError):
                browser_reports([a], ["cypress/integration/a.js"])

    def test_browser_rejects_an_incomplete_spec_report(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "partial.xml"
            report.write_text('<testsuites><testsuite file="cypress/integration/a.js" tests="10">'
                              '<testcase name="visible"/></testsuite></testsuites>')
            with self.assertRaises(ValueError):
                browser_reports([report], ["cypress/integration/a.js"])

    def test_junit_contains_the_selected_server_cases(self):
        self.assertIsNotNone(verify_cases)
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "tests.xml"
            report.write_text('<testsuites><testsuite tests="2"><testcase classname="m.T" name="a"/>'
                              '<testcase classname="m.T" name="b"><skipped/></testcase></testsuite></testsuites>')
            verify_cases(report, ["m.T.a", "m.T.b"])
            with self.assertRaises(ValueError):
                verify_cases(report, ["m.T.a", "m.T.c"])
            with self.assertRaises(ValueError):
                verify_cases(report, ["m.T.a", "m.T.b"], reject_skipped=True)

    def test_checks_each_group_against_the_latest_attempt_for_this_revision(self):
        self.assertIsNotNone(verify_groups)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index in range(2):
                group = root / f"common-ci-unit-{index}-attempt-1"
                group.mkdir()
                (group / "report.xml").write_text('<testsuite tests="1"><testcase name="test"/></testsuite>')
                (group / "passed.json").write_text(json.dumps({"sha": "current", "suite": "unit", "group": index}))
            verify_groups(root, {"unit": 2}, "current")
            retry = root / "common-ci-unit-1-attempt-2"
            retry.mkdir()
            with self.assertRaises(ValueError):
                verify_groups(root, {"unit": 2}, "current")
            (retry / "passed.json").write_text(json.dumps({"sha": "stale", "suite": "unit", "group": 1}))
            with self.assertRaises(ValueError):
                verify_groups(root, {"unit": 2}, "current")

    def test_junit_accepts_a_reported_class_setup_skip_for_its_own_cases(self):
        self.assertIsNotNone(verify_cases)
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "tests.xml"
            report.write_text('<testsuites><testsuite tests="1"><testcase classname="" '
                              'name="setUpClass (m.T)"><skipped/></testcase></testsuite></testsuites>')
            verify_cases(report, ["m.T.a", "m.T.b"])
            with self.assertRaises(ValueError):
                verify_cases(report, ["m.T.a", "m.Other.c"])

    def test_image_key_changes_when_dependencies_change(self):
        self.assertIsNotNone(input_key)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            con = root / "deps.json"
            con.write_text(json.dumps({"app": {"ci_sha": "old"}}))
            previous = input_key(root, ["deps.json"])
            con.write_text(json.dumps({"app": {"ci_sha": "new"}}))
            self.assertNotEqual(previous, input_key(root, ["deps.json"]))
            con.unlink()
            with self.assertRaises(FileNotFoundError):
                input_key(root, ["deps.json"])


if __name__ == "__main__":
    unittest.main()
