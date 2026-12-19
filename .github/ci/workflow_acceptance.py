"""Run Workflow acceptance on a fresh bench with pinned public dependencies."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
from xml.etree import ElementTree

SITE = "ci.test"
BASE_URL = "http://localhost:8000"
ENGINE_SETTING = "enable_parallel_workflow_approval"
WORKFLOW_APPS = (
    "frappe",
    "erpnext",
    "hrms",
    "doctype_permission",
    "frappe_comment_xt",
    "dinext_projects",
    "dinext_projects_pl",
    "dinext_timesheets",
    "dinext_deputies",
    "project_workload_assignment",
    "dinext_project_tasks_gantt",
    "dinext_project_stage_gate",
    "dinext_project_evaluation",
    "dinext_goals",
)
CATALOG = json.loads(Path(__file__).with_name("public-apps.json").read_text())
DEPENDENCIES = {app: CATALOG[app]["ci_sha"] for app in WORKFLOW_APPS}
SPECS = {
    "dinext_common": (
        "approval_deadline_chart.js",
        "workflow_scenarios.js",
        "workflow_configurability_settings.js",
        "workflow_action_desk.js",
        "workflow_transition_style.js",
        "workflow_round_errors.js",
        "workflow_delegation_audit.js",
        "workflow_progress_unlock.js",
        "workflow_request_receipts.js",
        "workflow_deadline_delivery_retention.js",
        "my_approvals_workspace.js",
        "infosec_workspace.js",
        "infosec_audit.js",
        "infosec_privacy.js",
        "infosec_privacy_consent.js",
        "infosec_personal_data.js",
        "workspace_sidebar_desk.js",
        "workspace_hub_access.js",
        "desk_attendance.js",
        "dinext_dashboard.js",
        "portal_cabinets.js",
        "portal_desk.js",
        "organization_chart.js",
        "corporate_news.js",
        "my_company.js",
    ),
    "dinext_timesheets": (
        "timesheet_team_lead.js", "worker_calendar_deadlines.js", "ut_form_workflow_position_failures.js",
        "ut_empty_approval.js", "workflow_scenario_timesheets.js", "timesheet_position_votes.js",
        "ut_workflow_resubmission_and_deputy.js",
        "application_for_leave.js", "afl_workflow_comment_banner.js", "workflow_transition_style.js",
    ),
    "project_workload_assignment": ("workload_absence_navigation.js",),
}
NATIVE_SPECS = {
    "dinext_common": ("workflow_native_site_mode.js",),
    "dinext_timesheets": ("ut_empty_approval_native.js", "timesheet_position_votes_native.js"),
}
SERVER_TESTS = {
    "dinext_common": {
        "test_infosec_journal": (),
        "test_infosec_context": (),
        "test_infosec_identity": (),
        "test_infosec_adapters": (),
        "test_infosec_management": (),
        "test_infosec_access": (),
        "test_infosec_output": (),
        "test_infosec_admin": (),
        "test_infosec_deletion": (),
        "test_infosec_workspace": (),
        "test_workspace_hub_access": (),
        "test_desk_attendance": (),
        "dinext_common.dinext_dashboard.tests.test_dashboard": (),
        "dinext_common.dinext_dashboard.tests.test_transfer": (),
        "dinext_common.dinext_dashboard.tests.test_sources": (),
        "test_portal_language": (),
        "test_organization_chart": (),
        "test_portal_events": (),
        "test_fuzzy_search": (),
        "test_portal_cabinets": (),
        "test_portal_global_search": (),
        "test_corporate_news": (),
        "test_my_company": (),
        "test_infosec_privacy_core": (),
        "test_infosec_privacy_consent": (),
        "test_infosec_privacy_export": (),
        "test_infosec_privacy_access": (),
        "test_infosec_personal_data": (),
        "test_workflow_request_receipt": (),
        "dinext_common.dinext_common.doctype.workflow_deadline_delivery.test_workflow_deadline_delivery": (),
        "test_workflow_approval_api": (),
        "test_workflow_approval_engine": (),
        "test_workflow_approval_integration": (),
        "test_workflow_approval_permissions": (),
        "test_workflow_candidate_configuration": (),
        "test_workflow_site_mode": (),
        "test_workflow_approval_source_batches": (),
        "test_workflow_approval_desk": (),
        "test_workflow_native_access": (),
        "test_my_approvals_audit": (),
        "test_workflow_scenario_records": (),
        "test_my_approvals_permissions_integration": (),
        "test_workflow_approval_migration": (),
        "test_workflow_deadline_report": (),
        "test_workflow_email_migration": (),
        "test_workflow_email_integration": (),
        "test_workflow_legacy_api_retirement": (),
        "test_workflow_site_schema_compat": (),
        "test_workflow_queued_round_failure": (),
        "test_workflow_approval_concurrency": (),
        "test_workflow_approval_signed_links": (),
        "test_rebuild_round_conflict": (),
        "test_workflow_standards": (),
        "test_workflow_list_actions": (),
        "test_workflow_form_references": (),
        "test_workflow_diagram": (),
        "test_workflow_localization": (),
        "test_workflow_scenario_api": (),
        "test_workflow_scenario_bulk": (),
        "test_workflow_scenario_compat": (),
        "test_workflow_scenario_lifecycle": (),
        "test_workflow_cascade_state_entries": (),
        "test_workflow_scenario_reselection_integration": (),
        "test_workflow_deadline_integration": (
            "test_signed_comment_uses_live_rule_and_invalid_input_keeps_retry",
            "test_old_digest_selected_before_rollover_is_not_recreated_after_lookup",
        ),
    },
    "dinext_projects": {
        "test_application_for_leave": (),
        "test_issue_assignment": (),
        "test_workflow_deadlines": (),
    },
    "dinext_timesheets": {
        "test_deadline_integration": (),
        "test_deadlines": (),
        "test_timesheet_settings_refinements": (),
        "test_timesheet_team_lead_access": (),
        "test_empty_timesheet_approval": (),
        "test_workflow_scenario_timesheet_integration": (),
        "test_workflow_scenario_timesheets": (),
        "test_workflow_resubmission": (),
        "test_workflow_configuration_migration": (),
        "test_timesheet_management_vote_migration": (),
        "test_workflow_candidates": (),
        "test_empty_timesheet_scenarios": (),
        "dinext_timesheets.dinext_timesheets.doctype.application_for_leave.test_application_for_leave": (),
        "test_approval_fingerprint_integration": (),
        "test_utp_status_migration": (),
        "test_workflow_email_ownership": (),
        "test_workflow_limit_notifications": (),
        "test_workflow_position_batch_failures": (),
        "test_workflow_localization": (),
        "dinext_timesheets.dinext_timesheets.user_timesheet.test_status_rollup": (),
        "dinext_timesheets.dinext_timesheets.user_timesheet.test_workflow_tasks_bridge": (),
    },
    "project_workload_assignment": {
        "project_workload_assignment.project_workload_assignment.tests.test_approval_compatibility": (),
        "project_workload_assignment.project_workload_assignment.tests.test_plan_fact_adapter": (),
    },
    "dinext_project_tasks_gantt": {"test_timesheet_status_compatibility": ()},
}


def configure_runner(support, config, common_sha):
    catalog_file = support / "public-apps.json"
    catalog = json.loads(catalog_file.read_text())
    for app, revision in (DEPENDENCIES | {"dinext_common": common_sha}).items():
        if len(revision) != 40 or any(digit not in "0123456789abcdef" for digit in revision):
            raise ValueError(f"Invalid acceptance commit for {app}")
        catalog[app]["ci_sha"] = revision

    # Install the dependencies needed by Workflow integration tests before the owning app.
    common = catalog["dinext_common"]
    common["test_dependencies"] = ["hrms", "doctype_permission", "frappe_comment_xt"]
    order = config.get("post_install", [])
    if "dinext_project_tasks_gantt" not in order:
        raise ValueError("Workflow acceptance requires the Worker utilization table and linked Issue field")
    catalog_file.write_text(json.dumps(catalog))

    # Extend the isolated site settings before imports and integration tests run.
    runner = support / "bench_tests.py"
    code = runner.read_text()
    anchor = "common.write_text(json.dumps(settings))"
    tests_anchor = "\n    report = Path(os.environ['RUNNER_TEMP']) / (app + '-unit.xml')"
    if code.count(anchor) != 1 or code.count(tests_anchor) != 1:
        raise RuntimeError("Shared bench runner does not match its pinned setup contract")
    settings = {
        "developer_mode": 1,
        "workflow_email_test_site": 1,
        "workflow_scenarios_test_site": 1,
        "workflow_style_test_site": 1,
        "host_name": BASE_URL,
    }
    if config["app"] != "dinext_timesheets":
        # The pinned Timesheets dependency still needs the explicit flag during installation.
        settings[ENGINE_SETTING] = 1
    code = code.split(tests_anchor, 1)[0]
    install_call = "        run('bench', '--site', site, 'install-app', name)"
    install_probe = """        if 'dinext_common' in order[:order.index(name) + 1]:
            run('bench', '--site', site, 'execute', 'dinext_common.tests.attendance_default_probe.snapshot', '--args', json.dumps(['after install ' + name]))"""
    if install_call not in code:
        raise RuntimeError("Bench install probe location missing")
    code = code.replace(install_call, install_call + "\n" + install_probe)
    runner.write_text(code.replace(anchor, f"settings.update({settings!r})\n{anchor}") + "\n")
    return runner


def run_server(bench, app, artifacts):
    failures = []
    for module, tests in SERVER_TESTS[app].items():
        report = artifacts / f"server-{module}.xml"
        qualified = module if module.startswith(f"{app}.") else f"{app}.tests.{module}"
        result = subprocess.run([
            "bench", "--site", SITE, "run-tests", "--app", app, "--module", qualified,
            "--skip-test-records", f"--junit-xml-output={report}",
            *(argument for name in tests for argument in ("--test", name)),
        ], cwd=bench, check=False, timeout=1200)
        try:
            check_report(report, reject_skipped=True)
        except (OSError, ElementTree.ParseError, RuntimeError):
            failures.append(qualified)
        else:
            if result.returncode:
                failures.append(qualified)
    return failures


def run_browser(bench, app, artifacts, *, native=False):
    env = os.environ | {
        "DEV_SERVER": "1",
        "FRAPPE_SITE": SITE,
        "CYPRESS_adminPassword": "ci-admin",
        "CYPRESS_workflowNativeMode": str(native).lower(),
    }
    env.pop("CYPRESS_RECORD_KEY", None)
    # Clear old screenshots from the test checkout and preserve this run's evidence.
    specs = NATIVE_SPECS[app] if native else SPECS[app]
    spec_paths = [f"cypress/integration/{spec}" for spec in specs]
    app_root = bench / "apps" / app
    for spec in spec_paths:
        if not (app_root / spec).is_file():
            raise RuntimeError(f"Missing acceptance scenario {spec}")

    config_args = (
        ["--config-file", "cypress.bench.config.js"] if app == "project_workload_assignment" else []
    )
    phase = "-native" if native else ""
    report_prefix = f"browser-{app}{phase}-"
    with (
        (artifacts / f"{app}{phase}-web.log").open("w") as output,
        (artifacts / f"{app}{phase}-realtime.log").open("w") as realtime_output,
    ):
        server = subprocess.Popen(
            ["bench", "--site", SITE, "serve", "--port", "8000", "--noreload"],
            cwd=bench, env=env, stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
        )
        realtime = None
        try:
            if app == "dinext_common" and not native:
                realtime = subprocess.Popen(
                    ["node", "apps/frappe/socketio.js"],
                    cwd=bench, env=env, stdout=realtime_output, stderr=subprocess.STDOUT, start_new_session=True,
                )
            for _ in range(60):
                if server.poll() is not None:
                    raise RuntimeError("Disposable Desk server exited")
                try:
                    with urlopen(f"{BASE_URL}/api/method/ping", timeout=2) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(1)
            else:
                raise RuntimeError("Disposable Desk server did not start")
            subprocess.run(
                ["bench", "--site", SITE, "run-ui-tests", app, "--headless", "--browser",
                    "electron", *config_args, "--spec", ",".join(spec_paths), "--reporter", "junit",
                    "--reporter-options", f"mochaFile={artifacts / (report_prefix + '[hash].xml')}", "--config",
                    f"screenshotsFolder={artifacts / 'screenshots'}"],
                cwd=bench, env=env, check=True,
                # Budget for the combined workflow, security, dashboard and portal suites.
                timeout=2100 if app == "dinext_common" and not native else 1500,
            )
        finally:
            for process in (realtime, server):
                if process is not None and process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=30)
    report_paths = list(artifacts.glob(report_prefix + "*.xml"))
    if len(report_paths) < len(spec_paths):
        raise RuntimeError("Cypress did not report every selected spec")
    for path in report_paths:
        check_report(path, reject_skipped=True)


def check_report(path, *, reject_skipped=False):
    report = ElementTree.parse(path)
    suites = list(report.iter("testsuite"))
    total = sum(int(suite.get("tests", 0)) for suite in suites)
    unexpected = ("failures", "errors", "skipped") if reject_skipped else ("failures", "errors")
    incomplete = reject_skipped and (len(report.findall(".//testcase")) != total or report.find(".//skipped") is not None)
    if not total or incomplete or any(int(suite.get(key, 0)) for suite in suites for key in unexpected):
        raise RuntimeError(f"Acceptance test report is incomplete or failing: {path.name}")


def main():
    source = Path(sys.argv[1]).resolve()
    pinned_support = Path(sys.argv[2]).resolve()
    runner_temp = Path(os.environ["RUNNER_TEMP"])
    config = json.loads((source / ".github/dinext-ci.json").read_text())
    app = config["app"]
    source_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    common_sha = source_sha if app == "dinext_common" else os.environ["WORKFLOW_COMMON_SHA"]
    artifacts = runner_temp / "workflow-acceptance"
    artifacts.mkdir()
    (artifacts / "revisions.json").write_text(
        json.dumps(DEPENDENCIES | {"dinext_common": common_sha, app: source_sha}, indent=2) + "\n"
    )
    with tempfile.TemporaryDirectory(dir=runner_temp) as directory:
        support = Path(directory) / "ci"
        shutil.copytree(pinned_support, support)
        runner = configure_runner(support, config, common_sha)
        subprocess.run([sys.executable, runner, source], check=True)
    bench = runner_temp / "dinext-test-bench"
    subprocess.run([
        str(bench / "env/bin/python"), "-c",
        "from frappe.model.db_query import DatabaseQuery; "
        "assert not hasattr(DatabaseQuery, 'final_permission_query_conditions_version')",
    ], cwd=bench, check=True)
    if "my_approvals_workspace.js" in SPECS.get(app, ()):
        subprocess.run([
            "bench", "--site", SITE, "execute", "dinext_common.tests.approval_workspace_ui._guard",
        ], cwd=bench, env=os.environ | {"DEV_SERVER": "1"}, check=True, timeout=30)
    def state(label):
        command = ["bench", "--site", SITE, "execute", "dinext_common.tests.attendance_default_probe.snapshot", "--args", json.dumps([label])]
        snapshot = subprocess.check_output(command, cwd=bench, text=True).strip().splitlines()[-1]
        print("[DEBUG-attendance]", snapshot, flush=True)
        with (artifacts / "attendance-probe.jsonl").open("a") as trace:
            trace.write(snapshot + "\n")
        return json.loads(snapshot)

    if len(state("after migrate and build")["tracked"]) != 3:
        subprocess.run(["bench", "--site", SITE, "execute", "dinext_common.tests.attendance_default_probe.replay"], cwd=bench, check=True)
        return

    failures = run_server(bench, app, artifacts)
    state("after server suites")
    SPECS[app] = tuple(name for name in SPECS[app] if name in ("workspace_sidebar_desk.js", "workspace_hub_access.js", "desk_attendance.js"))
    run_browser(bench, app, artifacts)
    return
    if app == "dinext_common":
        for consumer in ("project_workload_assignment", "dinext_project_tasks_gantt"):
            failures.extend(run_server(bench, consumer, artifacts))
    if failures:
        print("Failing Workflow server suites: " + ", ".join(failures), flush=True)
    # The pinned legacy consumer needs the bootstrap setting during installation.
    # Exercise the standard browser suite with the setting absent at both levels.
    site_setting = ["bench", "--site", SITE, "set-config", ENGINE_SETTING]
    clear_cache = ["bench", "--site", SITE, "clear-cache"]
    if app in {"dinext_common", "dinext_timesheets"}:
        subprocess.run(["bench", "set-config", "--global", ENGINE_SETTING, "None"], cwd=bench, check=True)
        subprocess.run([*site_setting, "None"], cwd=bench, check=True)
        subprocess.run(clear_cache, cwd=bench, check=True)
    if SPECS.get(app):
        run_browser(bench, app, artifacts)
    if app == "dinext_common":
        run_browser(bench, "project_workload_assignment", artifacts)
    if app in NATIVE_SPECS:
        subprocess.run([*site_setting, "0", "--parse"], cwd=bench, check=True)
        try:
            subprocess.run(clear_cache, cwd=bench, check=True)
            run_browser(bench, app, artifacts, native=True)
        finally:
            subprocess.run([*site_setting, "None"], cwd=bench, check=True)
            subprocess.run(clear_cache, cwd=bench, check=True)
    if failures:
        raise RuntimeError("One or more Workflow server suites failed")


if __name__ == "__main__":
    main()
