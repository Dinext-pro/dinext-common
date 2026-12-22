"""Run one Common server group through the pinned Frappe test runner."""

import json
from pathlib import Path
import sys

import frappe
from frappe import test_runner
from frappe.parallel_test_runner import get_all_tests

from parallel_ci import allocate, verify_cases

APP = "dinext_common"


def test_ids(suite):
    if not hasattr(suite, "id"):
        for test in suite:
            yield from test_ids(test)
    else:
        yield suite.id()


def main():
    site, index, destination = sys.argv[1:]
    directory = Path(__file__).resolve().parent
    weights = json.loads((directory / "common-ci-timings.json").read_text())["unit"]
    frappe.init(site)
    frappe.flags.skip_test_records = False
    app_root = Path(frappe.get_app_path(APP)).parent
    files = [str((Path(path) / filename).relative_to(app_root)) for path, filename in get_all_tests(APP)]
    selected = set(allocate(files, weights, 4)[int(index)])
    if not selected:
        raise RuntimeError("The assigned server group contains no Common test files")

    add_test = test_runner._add_test
    expected = []

    def collect_selected(app, path, filename, verbose, suite=None):
        # Frappe constructs test records before running the full suite. Keep the
        # same imports and fixture order for each fresh database.
        from unittest import TestSuite

        module_suite = TestSuite()
        add_test(app, path, filename, verbose, module_suite)
        if str((Path(path) / filename).relative_to(app_root)) in selected:
            expected.extend(test_ids(module_suite))
            suite.addTest(module_suite)

    test_runner._add_test = collect_selected
    try:
        result = test_runner.main(site=site, app=APP, junit_xml_output=destination)
    finally:
        test_runner._add_test = add_test
    if not result.wasSuccessful():
        raise SystemExit(1)
    verify_cases(Path(destination), expected)


if __name__ == "__main__":
    main()
