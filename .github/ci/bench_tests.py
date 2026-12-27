"""Build an isolated Bench from public code and run the owning app's tests."""

import json
import os
import re
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

SUPPORT = Path(__file__).resolve().parent
SITE = "ci.test"


def dependency_order(catalog, config):
    active = set()
    order = []

    def add(name):
        if name in order:
            return
        if name in active:
            raise RuntimeError(f"Dependency cycle: {name}")
        active.add(name)
        app = catalog[name]
        for dependency in app.get("dependencies", []) + app.get("test_dependencies", []):
            add(dependency)
        active.remove(name)
        order.append(name)

    add(config["app"])
    for name in config.get("post_install", []):
        add(name)
    if config["mode"] == "platform-smoke":
        add("erpnext")
    return order


class Bench:
    def __init__(self, path, inputs):
        self.path = path
        self.inputs = inputs

    def run(self, *args, cwd=None, timeout=1800):
        print("+", " ".join(map(str, args)), flush=True)
        subprocess.run(args, cwd=cwd or self.path, check=True, timeout=timeout)

    def pinned_checkout(self, name, spec):
        destination = self.inputs / name
        destination.mkdir(parents=True)
        self.run("git", "init", destination, cwd=self.inputs)
        revision = spec.get("ci_sha") or spec["branch"]
        self.run("git", "fetch", "--no-tags", "--depth=1", spec["repository"], revision, cwd=destination)
        self.run("git", "checkout", "--detach", "FETCH_HEAD", cwd=destination)
        self.run("git", "update-ref", "refs/heads/dinext-ci-pinned", "HEAD", cwd=destination)
        return destination

    def prepare_sources(self, source, app, catalog, order, *, settings=None):
        if self.path.exists():
            raise RuntimeError("Each CI run requires a fresh Bench")
        framework = source if app == "frappe" else self.pinned_checkout("frappe", catalog["frappe"])
        self.run("git", "update-ref", "refs/heads/dinext-ci-input", "HEAD", cwd=framework)
        self.run(
            "bench", "init", self.path, "--frappe-path", framework, "--frappe-branch", "dinext-ci-input",
            "--skip-assets", "--skip-redis-config-generation", "--no-backups", "--python", sys.executable,
            cwd=self.path.parent,
        )
        common = self.path / "sites/common_site_config.json"
        config = json.loads(common.read_text())
        config.update({
            "db_host": "127.0.0.1", "db_port": 3306,
            "redis_cache": "redis://127.0.0.1:6379/0", "redis_queue": "redis://127.0.0.1:6379/1",
            "redis_socketio": "redis://127.0.0.1:6379/2", "server_script_enabled": 1,
            "pause_scheduler": 1, "mute_emails": True,
        })
        config.update(settings or {})
        common.write_text(json.dumps(config))
        for name in order:
            if name != "frappe":
                location = source if name == app else self.pinned_checkout(name, catalog[name])
                self.run("bench", "get-app", "--skip-assets", name, location)
        self.run(self.path / "env/bin/python", "-m", "pip", "install", "unittest-xml-reporting~=3.2.0")
        self.run("bench", "setup", "requirements", "--dev")

    def site(self, *args):
        self.run("bench", "--site", SITE, *args)

    def new_site(self):
        self.run(
            "bench", "new-site", SITE, "--db-host", "127.0.0.1", "--no-mariadb-socket",
            "--mariadb-root-password", "ci", "--admin-password", "ci-admin",
        )

    def install(self, order):
        for name in order:
            if name != "frappe":
                self.site("execute", "frappe.cache_manager.clear_global_cache")
                self.site("install-app", name)

    def finish_setup(self, *, app=None):
        self.site("set-config", "allow_tests", "true")
        self.site("migrate")
        self.run("bench", "build", *("--app", app) if app else ())
        self.site("execute", "frappe.ping")

    def seed_unit_site(self):
        self.run(self.path / "env/bin/python", SUPPORT / "site_seed.py", SITE, cwd=self.path / "sites")


def main():
    source = Path(sys.argv[1]).resolve()
    config = json.loads((source / ".github/dinext-ci.json").read_text())
    catalog = json.loads((SUPPORT / "public-apps.json").read_text())
    for name, revision in config.get("dependency_revisions", {}).items():
        if name not in catalog or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError(f"Invalid pinned dependency revision for {name}")
        catalog[name]["ci_sha"] = revision
    app = config["app"]
    work = Path(os.environ["RUNNER_TEMP"])
    bench = Bench(work / "dinext-test-bench", work / "dinext-ci-inputs")
    order = dependency_order(catalog, config)
    bench.prepare_sources(source, app, catalog, order)
    bench.new_site()
    bench.install(order)
    bench.finish_setup()
    if config["mode"] == "platform-smoke":
        print("Platform pair installed and offline smoke passed.", flush=True)
        return

    bench.seed_unit_site()
    report = work / f"{app}-unit.xml"
    arguments = ["run-tests", "--app", app, f"--junit-xml-output={report}"]
    if config.get("skip_test_records"):
        arguments.append("--skip-test-records")
    bench.site(*arguments)
    assert report.is_file(), "Unit runner did not produce a JUnit report"
    tree = ET.parse(report)
    suites = list(tree.iter("testsuite"))
    assert tree.getroot().tag in {"testsuite", "testsuites"}, "Invalid JUnit report root"
    failures = sum(int(s.get("failures", 0)) + int(s.get("errors", 0)) for s in suites)
    total = sum(int(s.get("tests", 0)) for s in suites)
    assert total and not failures, f"Unit tests reported {total} tests with {failures} failures/errors"
    print(f"Unit tests complete: {total} tests.", flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as output:
            print(f"### App tests\n\n`{app}`: {total} tests; failures/errors: {failures}.", file=output)


if __name__ == "__main__":
    main()
