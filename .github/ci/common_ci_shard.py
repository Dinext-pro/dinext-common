"""Run one mandatory Common CI group in a prepared Bench container."""

from collections import defaultdict
import json
import os
from pathlib import Path
import subprocess
import sys

from common_acceptance_fixture import prepare_acceptance_fixture, restore_acceptance_fixture
from common_bench import APP, BENCH, SITE, candidate_sha, restore, verify_disposable_environment
from parallel_ci import BROWSER_GROUPS, allocate
from workflow_acceptance import DEPENDENCIES, ENGINE_SETTING, NATIVE_SPECS, SERVER_TESTS, SPECS
from workflow_acceptance import run_browser, run_server

SUPPORT = Path(__file__).resolve().parent
WEIGHTS = json.loads((SUPPORT / "common-ci-timings.json").read_text())
CONSUMERS = ("project_workload_assignment", "dinext_project_tasks_gantt")


def workflow_server(index, artifacts):
    suites = [f"{app}:{module}" for app in (APP, *CONSUMERS) for module in SERVER_TESTS[app]]
    weights = {suite: WEIGHTS["workflow_server"].get(suite.split(":", 1)[1], 2) + 1.6 for suite in suites}
    grouped = defaultdict(set)
    for suite in allocate(suites, weights, 3)[index]:
        app, module = suite.split(":", 1)
        grouped[app].add(module)
    if not grouped:
        raise RuntimeError("The assigned Workflow server group contains no tests")
    failures = [failure for app, selected in grouped.items()
                for failure in run_server(BENCH, app, artifacts, selected=selected)]
    if failures:
        raise RuntimeError("Failing Workflow server suites: " + ", ".join(failures))


def workflow_browser(bench, index, artifacts):
    suites = [(APP, False, spec) for spec in SPECS[APP]]
    suites += [("project_workload_assignment", False, spec) for spec in SPECS["project_workload_assignment"]]
    suites += [(APP, True, spec) for spec in NATIVE_SPECS[APP]]
    weights = {suite: WEIGHTS["browser"].get(suite[2], 20) for suite in suites}
    grouped = defaultdict(list)
    for app, native, spec in allocate(suites, weights, BROWSER_GROUPS)[index]:
        grouped[app, native].append(spec)
    if not grouped:
        raise RuntimeError("The assigned Cypress group contains no specs")

    bench.run("bench", "set-config", "--global", ENGINE_SETTING, "None")
    for (app, native), selected in grouped.items():
        if native:
            bench.site("set-config", ENGINE_SETTING, "0", "--parse")
        else:
            bench.site("set-config", ENGINE_SETTING, "None")
        bench.site("clear-cache")
        run_browser(BENCH, app, artifacts, native=native, selected=selected)


def main():
    verify_disposable_environment()
    source, suite, index, output = sys.argv[1:]
    source = Path(source).resolve()
    artifacts = Path(output).resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    if suite == "prepare-acceptance":
        prepare_acceptance_fixture(source, artifacts)
        return
    sha = candidate_sha(source)
    profile = "unit" if suite == "unit" else "acceptance"
    tested = {"sha": sha, "suite": suite, "group": int(index)}
    (artifacts / "revisions.json").write_text(
        json.dumps(tested | {"dependencies": DEPENDENCIES}, indent=2) + "\n"
    )
    fixture = os.environ.get("COMMON_CI_ACCEPTANCE_SITE")
    if fixture and profile == "acceptance":
        bench = restore_acceptance_fixture(source, Path(fixture))
    else:
        bench = restore(source, profile)
    if suite == "unit":
        bench.run(
            BENCH / "env/bin/python", SUPPORT / "common_unit_shard.py", SITE, index,
            artifacts / "dinext_common-unit.xml", cwd=BENCH / "sites",
        )
    else:
        run_workflow_group(bench, source, suite, int(index), artifacts)
    (artifacts / "passed.json").write_text(json.dumps(tested) + "\n")


def run_workflow_group(bench, source, suite, index, artifacts):
    bench.run(
        BENCH / "env/bin/python", "-c",
        "from frappe.model.db_query import DatabaseQuery; "
        "assert not hasattr(DatabaseQuery, 'final_permission_query_conditions_version')",
    )
    # In the sequential run, earlier suites complete the synthetic site's
    # setup. Each independent server and browser group needs the same start.
    bench.site("execute", "erpnext.setup.utils.before_tests")
    ready = subprocess.check_output(
        ["bench", "--site", SITE, "execute", "frappe.is_setup_complete"],
        cwd=BENCH, text=True, timeout=30,
    )
    if ready.strip() != "true":
        raise RuntimeError("The synthetic Workflow site did not complete ERPNext setup")

    if suite == "server":
        if index == 0:
            # The read-only source mount has no node_modules. Bench has the same
            # candidate revision checked out with its locked JS dependencies.
            tests = sorted(path.relative_to(source) for path in source.glob("scripts/test_*.mjs"))
            if not tests:
                raise RuntimeError("No Workflow client tests found")
            bench.run("node", "--test", *tests, cwd=BENCH / "apps" / APP)
        workflow_server(index, artifacts)
    elif suite == "browser":
        os.environ["DEV_SERVER"] = "1"
        bench.site("execute", "dinext_common.tests.approval_workspace_ui._guard")
        workflow_browser(bench, index, artifacts)
    else:
        raise ValueError(f"Unknown suite: {suite}")


if __name__ == "__main__":
    main()
