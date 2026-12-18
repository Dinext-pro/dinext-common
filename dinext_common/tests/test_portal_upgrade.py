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

SITE = "portal-upgrade.test"
BASE = "9610b8640f03f18eda202d10eda832930a39210c"
CANDIDATES = {
	93: "f5a5648013eb177584a96125960e11dfa9c1400c",
	95: "b328e6c8d7f8425d52a98eefc5b338b70d2fcfbe",
	96: "493738b3fc85dcc79e1cd9c1c9956eba98b33e04",
	97: "0a2ac6d21333940b458f68e570049ac70d473664",
	98: "7f0dd1bb62df4932eaef3d36054668100885347b",
}
EXPECTED_TREE = "0d684f852f144b9646a0c9e1c4806ebc0ca865ac"

CONTEXT = """
import hashlib, json, os
from pathlib import Path
import frappe, dinext_common
from dinext_common.dinext_dashboard import layouts
from dinext_common.portal.cabinets.registry import CABINET, provider
assert Path(dinext_common.__file__).resolve().parent.parent == Path(os.environ["PYTHONPATH"])
frappe.init(site="portal-upgrade.test", sites_path=".")
frappe.connect()
key = "cabinet-catalog"
personal = "reader@example.invalid"
patch = "dinext_common.portal.cabinets.retain_catalog_links"
choices = {"action": "catalog", "catalog_workspace": "Settings"}
stock = [item["id"] for item in provider()["pages"][CABINET]["widgets"]]
pending_profiles = [name for name in frappe.get_all("Role Profile", pluck="name")
    if frappe.get_doc("Role Profile", name).is_locked]
assert not pending_profiles, f"Role Profile updates did not finish: {pending_profiles}"
"""
SEED = CONTEXT + """
assert key in stock
assert not frappe.db.exists("Patch Log", {"patch": patch})
assert not frappe.db.exists("DocType", "Desk Workspace Visit")
layouts.write(CABINET, layouts.PUBLIC, {key: {"options": json.dumps(choices)}}, restrictions={"lock_add": 1})
layouts.write(CABINET, personal, {key: {"title": "Personal requests"}})
frappe.db.commit()
frappe.destroy()
"""
VERIFY = CONTEXT + """
assert key not in stock
assert frappe.db.count("Patch Log", {"patch": patch}) == 1
shared = layouts.get_layout(CABINET, layouts.PUBLIC)
individual = layouts.get_layout(CABINET, personal)
assert shared.lock_add
link = layouts.changes(shared)[key]
assert link["kind"] == "portal_action" and json.loads(link["options"]) == choices
assert layouts.changes(individual)[key] == {"title": "Personal requests"}
assert frappe.db.get_value("Workspace", "Corporate Portal", "parent_page") == "Settings"
for report in ("Desk Attendance", "Workspace Popularity"):
    assert frappe.db.get_value("Report", report, "report_type") == "Script Report"
events = frappe.get_single("Portal Employee Event Settings")
assert not events.birthday_enabled and not events.anniversary_enabled
assert not frappe.get_single("Desk Attendance Settings").enabled
assert frappe.db.count("Desk Workspace Visit") == 0
snapshot = json.dumps([json.loads(doc.definition) for doc in (shared, individual)], sort_keys=True)
print("portal-layout:" + hashlib.sha256(snapshot.encode()).hexdigest(), flush=True)
frappe.destroy()
"""


def prepare_checkout(folder):
	def git(*args, data=None):
		return subprocess.run(["git", *args], cwd=folder, input=data, stdout=subprocess.PIPE, check=True).stdout

	git("init", "-q")
	git("remote", "add", "origin", "https://github.com/Dinext-pro/dinext-common.git")
	git("fetch", "--quiet", "--no-tags", "--depth=1", "origin", BASE, *CANDIDATES.values())
	git("checkout", "-q", "--detach", BASE)
	for sha in CANDIDATES.values():
		diff = git("diff", "--binary", BASE, sha, "--", "dinext_common")
		git("apply", "--3way", "--index", data=diff)
	if git("write-tree").decode().strip() != EXPECTED_TREE:
		raise ValueError("Unexpected Portal source tree")


@unittest.skipUnless(
	os.getenv("GITHUB_ACTIONS") == "true"
	and os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
	and os.getenv("GITHUB_REPOSITORY") == "Dinext-pro/dinext-common"
	and os.getenv("GITHUB_REF") == "refs/heads/feature/portal-upgrade-check-20261218",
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
			hashes = []
			for _ in range(2):
				migrate(tmp)
				output = run("-c", VERIFY, root=tmp, capture=True)
				hashes.append(next(line for line in output.splitlines() if line.startswith("portal-layout:")))
			self.assertEqual(hashes[0], hashes[1])
			print("Portal upgrade verified", EXPECTED_TREE, hashes, flush=True)
			with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as results:
				results.write(f"\n### Portal upgrade\n\nTwo migrations passed on {EXPECTED_TREE}. {hashes[0]}\n")
