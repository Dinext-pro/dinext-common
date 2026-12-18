"""One-off Portal acceptance, restricted to the disposable Actions runner."""

import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import frappe

SITE = "employee-event-upgrade.test"
BASE = "0d7d825c10237b7bc75ea778099c8cb936ab9fa0"
CANDIDATE = "246b35bc745a0a26255cb6a022d53b14914c2e5d"

CONTEXT = """
import hashlib, json, os
from pathlib import Path
import frappe, dinext_common
from dinext_common.dinext_dashboard import layouts
assert Path(dinext_common.__file__).resolve().parent.parent == Path(os.environ["PYTHONPATH"])
frappe.init(site="employee-event-upgrade.test", sites_path=".")
frappe.connect()
workspace = "My Company"
legacy = "Portal Employee Event Settings"
personal = "event-settings@example.invalid"
anniversary = "company-anniversaries"
colleagues = "legacy-colleagues"
patch = "dinext_common.portal.retire_employee_event_settings"
locks = [name for name in frappe.get_all("Role Profile", pluck="name")
    if frappe.get_doc("Role Profile", name).is_locked]
assert not locks, locks
"""
SEED = CONTEXT + """
assert frappe.db.exists("DocType", legacy)
settings = frappe.get_single(legacy)
settings.birthday_enabled = 0
settings.birthday_days = 30
settings.anniversary_enabled = 1
settings.anniversary_days = 21
settings.set("anniversary_roles", [{"role":"Employee"}])
settings.new_colleague_enabled = 1
settings.new_colleague_days = 7
settings.set("new_colleague_roles", [{"role":"Employee"}])
settings.save(ignore_permissions=True)
layouts.write(workspace, layouts.PUBLIC, {
    anniversary: {"roles": ["Blogger"], "x": 4},
    colleagues: {"kind": "portal_new_colleagues", "w": 3, "disabled": True},
}, restrictions={"lock_add": 1})
layouts.write(workspace, personal, {"personal-colleagues": {"kind": "portal_new_colleagues", "w": 5}})
frappe.db.commit()
frappe.destroy()
"""
VERIFY = CONTEXT + """
assert not frappe.db.exists("DocType", legacy)
assert frappe.db.count("Patch Log", {"patch": patch}) == 1
shared = layouts.get_layout(workspace, layouts.PUBLIC)
individual = layouts.get_layout(workspace, personal)
assert shared.lock_add
base = layouts.changes(shared)
assert base[anniversary]["x"] == 4
s = base[anniversary]["_shared_settings"]
assert s["roles"] == ["Employee"] and s["legacy_roles"] == ["Blogger"] and not s["disabled"]
assert base[colleagues]["w"] == 3 and base[colleagues]["_shared_settings"]["disabled"]
assert "personal-colleagues" not in base
mine = layouts.changes(individual)["personal-colleagues"]
assert mine["w"] == 5 and not mine["_shared_settings"]["disabled"]
assert json.loads(mine["_shared_settings"]["options"])["days"] == 7
assert "[DAYS]" == str(json.loads(s["options"])["days"])
snapshot = json.dumps([json.loads(doc.definition) for doc in (shared, individual)], sort_keys=True)
print("employee-event-layout:" + hashlib.sha256(snapshot.encode()).hexdigest(), flush=True)
frappe.destroy()
"""
EDIT = CONTEXT + """
from dinext_common.dinext_dashboard import api
page = api.get_dashboard(workspace, shared=1)
api.save_layout(workspace, page["revision"], {anniversary: {"options": json.dumps({"days": 63})}}, shared=1)
frappe.db.commit()
frappe.destroy()
"""

def prepare_checkout(folder):
	def git(*args, data=None):
		return subprocess.run(["git", *args], cwd=folder, input=data, stdout=subprocess.PIPE, check=True).stdout

	git("init", "-q")
	git("remote", "add", "origin", "https://github.com/Dinext-pro/dinext-common.git")
	git("fetch", "--quiet", "--no-tags", "--depth=1", "origin", CANDIDATE)
	git("checkout", "-q", "--detach", CANDIDATE)
	assert git("rev-parse", "HEAD").decode().strip() == CANDIDATE


@unittest.skipUnless(
	os.getenv("GITHUB_ACTIONS") == "true"
	and os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
	and os.getenv("GITHUB_REPOSITORY") == "Dinext-pro/dinext-common"
	and os.getenv("GITHUB_REF") == "refs/heads/feature/event-widget-upgrade-check-20261218",
	"Reserved for the isolated manual Portal upgrade check",
)
class TestPortalUpgrade(unittest.TestCase):
	def test_saved_overrides_survive_two_migrations(self):
		self.assertEqual(frappe.local.site, "ci.test")
		with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as work:
			self.exercise_upgrade(Path(work))

	def exercise_upgrade(self, work):
		runner_sites = Path(os.environ["RUNNER_TEMP"]) / "dinext-test-bench" / "sites"
		sites = work / "sites"
		sites.mkdir()
		(work / "logs").mkdir()
		config = json.loads((runner_sites / "common_site_config.json").read_text())
		config["bench_id"] = f"portal-upgrade-{work.name}"
		(sites / "common_site_config.json").write_text(json.dumps(config))
		shutil.copyfile(runner_sites / "apps.txt", sites / "apps.txt")
		(sites / "assets").symlink_to(runner_sites / "assets", target_is_directory=True)

		source = Path(__file__).resolve().parents[2]
		apps = [name for name in frappe.get_installed_apps() if name != "frappe"]
		self.assertIn("dinext_common", apps)

		def run(*args, root=source, capture=False):
			return subprocess.run(
				[sys.executable, *args], check=True, cwd=sites, text=True,
				env={**os.environ, "PYTHONPATH": str(root)}, timeout=900,
				stdout=subprocess.PIPE if capture else None,
			).stdout

		bench = ["-m", "frappe.utils.bench_helper", "frappe"]
		target = [*bench, "--site", SITE]

		def migrate(root):
			run(*target, "migrate", root=root)
			# Role Profile imports queue updates and lock the profile until the worker runs.
			# This bench id belongs solely to the disposable upgrade site.
			run(*bench, "worker", "--queue", "default", "--burst", root=root)

		with tempfile.TemporaryDirectory(dir=work) as tmp:
			prepare_checkout(tmp)
			run(*bench, "new-site", SITE, "--db-host", "127.0.0.1", "--no-mariadb-socket",
				"--mariadb-root-password", "ci", "--admin-password", secrets.token_urlsafe())
			for name in apps:
				run(*target, "execute", "frappe.cache_manager.clear_global_cache")
				run(*target, "install-app", name)
			migrate(source)
			run("-c", SEED)
			migrate(tmp)
			run("-c", VERIFY.replace("[DAYS]", "21"), root=tmp, capture=True)
			run("-c", EDIT, root=tmp)
			first = run("-c", VERIFY.replace("[DAYS]", "63"), root=tmp, capture=True)
			migrate(tmp)
			second = run("-c", VERIFY.replace("[DAYS]", "63"), root=tmp, capture=True)
			marker = "employee-event-layout:"
			pairs = [
				next(line for line in output.splitlines() if line.startswith(marker))
				for output in (first, second)
			]
			self.assertEqual(*pairs)
			print("Employee event upgrade verified", CANDIDATE, pairs[0], flush=True)
			with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as results:
				results.write(f"\n### Employee events migration\n\nTwo migrations passed on {CANDIDATE}. {pairs[0]}\n")
