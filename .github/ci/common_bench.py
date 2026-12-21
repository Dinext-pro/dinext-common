"""Prepare and restore a disposable Common Bench prefix for one CI profile."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from bench_tests import Bench, SITE, SUPPORT, dependency_order
from parallel_ci import input_key

APP = "dinext_common"
BENCH = Path("/home/frappe/frappe-bench")
INPUTS = BENCH.parent / "ci-inputs"
SNAPSHOT = BENCH.parent / "ci-prefix.sql.gz"
METADATA = BENCH.parent / "ci-prefix.json"
SETTINGS = {
    "developer_mode": 1,
    "workflow_email_test_site": 1,
    "workflow_scenarios_test_site": 1,
    "workflow_style_test_site": 1,
    "host_name": "http://localhost:8000",
    "enable_parallel_workflow_approval": 1,
}


def source_inputs(source, profile):
    catalog = json.loads((SUPPORT / "public-apps.json").read_text())
    config = json.loads((source / ".github/dinext-ci.json").read_text())
    if config["app"] != APP or config["mode"] != "frappe-app" or profile not in {"unit", "acceptance"}:
        raise ValueError("Unsupported Common Bench profile")
    order = dependency_order(catalog, config)
    for app in set(order) | {"frappe"}:
        entry = catalog[app]
        if not re.fullmatch(r"https://github\.com/Dinext-pro/[A-Za-z0-9_.-]+\.git", entry["repository"]):
            raise ValueError(f"Unexpected dependency repository for {app}")
        if not re.fullmatch(r"[a-f0-9]{40}", entry.get("ci_sha", "")):
            raise ValueError(f"Missing pinned revision for {app}")
    return catalog, order


def verify_disposable_environment():
    if not os.getenv("CI") or os.getenv("DINEXT_DEPLOY_ENABLED") != "false":
        raise RuntimeError("The Bench snapshot commands require an isolated CI job")


def prepare(source, profile):
    catalog, order = source_inputs(source, profile)
    bench = Bench(BENCH, INPUTS)
    bench.prepare_sources(source, APP, catalog, order, settings=SETTINGS if profile == "acceptance" else None)
    bench.new_site()
    bench.install(order[:order.index(APP)])
    bench.run("bench", "build", "--apps", ",".join(app for app in ("frappe", *order) if app != APP))
    if profile == "acceptance":
        bench.run(
            "yarn", "add", "cypress@13.17.0", "@4tw/cypress-drag-drop@^2", "cypress-real-events",
            "@testing-library/cypress@^10", "@testing-library/dom@8.17.1", "@cypress/code-coverage@^3",
            "--no-lockfile", cwd=BENCH / "apps/frappe",
        )
        bench.run(BENCH / "apps/frappe/node_modules/.bin/cypress", "verify")
    bench.site("backup")
    backups = list((BENCH / "sites" / SITE / "private/backups").glob("*-database.sql.gz"))
    if len(backups) != 1:
        raise RuntimeError("Expected one synthetic site database backup")
    backups[0].replace(SNAPSHOT)
    METADATA.write_text(json.dumps({"key": input_key(source), "profile": profile, "order": order}) + "\n")
    shutil.rmtree(INPUTS)
    # Keep installed dependencies and the Cypress binary, without their package download caches.
    shutil.rmtree("/tmp/ci-package-downloads")
    # Warm jobs build Common. HRMS serves the Vite bundles already built above.
    hrms = BENCH / "apps/hrms"
    for bundle in ("frontend", "roster"):
        modules = hrms / bundle / "node_modules"
        if (hrms / "hrms/public" / bundle / "index.html").is_file() and modules.is_dir():
            shutil.rmtree(modules)


def candidate_sha(source):
    sha = subprocess.check_output(
        ["git", "-c", f"safe.directory={source}", "-C", str(source), "rev-parse", "HEAD"], text=True,
    ).strip()
    expected = os.environ.get("GITHUB_SHA")
    if expected and sha != expected:
        raise RuntimeError("Candidate checkout differs from the GitHub test revision")
    return sha


def restore(source, profile):
    _, order = source_inputs(source, profile)
    metadata = json.loads(METADATA.read_text())
    if metadata != {"key": input_key(source), "profile": profile, "order": order}:
        raise RuntimeError("Incompatible Common Bench snapshot")
    bench = Bench(BENCH, INPUTS)
    checkout = BENCH / "apps" / APP
    sha = candidate_sha(source)
    bench.run("git", "-c", f"safe.directory={source}", "fetch", "--no-tags", "--depth=1", source, "HEAD", cwd=checkout)
    bench.run("git", "checkout", "--detach", sha, cwd=checkout)
    bench.site("restore", SNAPSHOT, "--db-root-password", "ci", "--force")
    bench.install(order[order.index(APP):])
    bench.finish_setup(app=APP)
    if profile == "unit":
        bench.seed_unit_site()
    return bench


def main():
    verify_disposable_environment()
    operation, source, profile = sys.argv[1:]
    if operation == "prepare":
        prepare(Path(source).resolve(), profile)
    elif operation == "restore":
        restore(Path(source).resolve(), profile)
    else:
        raise SystemExit("Expected prepare or restore")


if __name__ == "__main__":
    main()
