"""Run only inside the disposable GitHub Actions installation job."""

import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import frappe
import requests

SITE = "portal-upload.test"
BASE = "https://127.0.0.1:18443"
MIB = 1024 * 1024

FIXTURES = """
import frappe, json, secrets
from frappe.utils.password import set_encrypted_password
from frappe.core.api.file import get_max_file_size
from frappe.share import add_docshare

frappe.init(site="portal-upload.test", sites_path=".")
frappe.connect()
frappe.db.set_single_value("System Settings", "max_file_size", 51)
frappe.clear_cache(doctype="System Settings")
assert get_max_file_size() == 51 * 1024 * 1024
keys = {}
for name, role in [("owner", "Projects User"), ("other", "Employee")]:
    email = name + "@example.invalid"
    key, secret = secrets.token_hex(7), secrets.token_hex(10)
    user = frappe.get_doc(doctype="User", name=email, email=email, enabled=1, first_name=name,
        full_name=name, send_welcome_email=0, user_type="System User", language="en", api_key=key,
        roles=[{"role":role}])
    user.db_insert()
    for assigned in user.roles:
        assigned.db_insert()
    set_encrypted_password("User", email, secret, fieldname="api_secret")
    keys[name] = "token " + key + ":" + secret
owner = "owner@example.invalid"
other = "other@example.invalid"
project = frappe.get_doc(doctype="Project", name="PORTAL-CI", project_name="Portal CI", status="Open",
    owner=owner, users=[{"user": owner}])
project.db_insert()
for member in project.users:
    member.db_insert()
task = frappe.get_doc(doctype="Task", name="UPLOAD-CI", subject="Private upload", status="Open",
    project=project.name, owner=owner)
task.db_insert()
add_docshare("Task", task.name, owner, write=1)
frappe.db.commit()
try:
    frappe.set_user(owner)
    assert task.has_permission("write"), "The synthetic owner requires write access to the task"
    assert frappe.has_permission("File", "create"), "The synthetic owner requires permission to attach files"
    frappe.set_user(other)
    assert not task.has_permission("read"), "The second user must not see the synthetic task"
finally:
    frappe.set_user("Administrator")
    frappe.db.rollback()
frappe.destroy()
print(json.dumps(keys))
"""
SERVER = """
from werkzeug.serving import run_simple
from frappe.app import application
run_simple("127.0.0.1", 18081, application, use_debugger=False, use_reloader=False)
"""
VERIFY = """
import frappe
from frappe.core.api.file import get_max_file_size
frappe.init(site="portal-upload.test", sites_path=".")
frappe.connect()
assert get_max_file_size() == 51 * 1024 * 1024
assert frappe.db.count("File", {"attached_to_doctype":"Task","attached_to_name":"UPLOAD-CI"}) == 1
assert not frappe.db.exists("File", {"file_name":"oversize.bin"})
frappe.destroy()
"""
CONFIG = """
daemon off;
master_process off;
pid nginx.pid;
error_log stderr error;
events {}
http {
    access_log off;
    client_body_temp_path body;
    proxy_temp_path proxy;
    fastcgi_temp_path fastcgi;
    scgi_temp_path scgi;
    uwsgi_temp_path uwsgi;
    server {
        listen 127.0.0.1:18443 ssl;
        server_name 127.0.0.1;
        ssl_certificate leaf.pem;
        ssl_certificate_key leaf.key;
        location / {
            client_max_body_size 52m;
            proxy_set_header Host portal-upload.test;
            proxy_set_header X-Frappe-Site-Name portal-upload.test;
            proxy_set_header X-Forwarded-Proto https;
            proxy_pass http://127.0.0.1:18081;
        }
    }
}
"""


def proxy(folder):
	def call(*args):
		subprocess.run(args, cwd=folder, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

	nginx = shutil.which("nginx")
	if not nginx:
		call("apt-get", "download", "nginx")
		call("dpkg-deb", "-x", next(folder.glob("nginx_*.deb")), folder)
		nginx = str(folder / "usr/sbin/nginx")
	# The CA is trusted only by this test client. Host validation is mandatory.
	call("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
		"-subj", "/CN=Portal CI CA", "-addext", "basicConstraints=critical,CA:TRUE",
		"-keyout", "ca.key", "-out", "ca.pem")
	call("openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=127.0.0.1",
		"-keyout", "leaf.key", "-out", "leaf.csr")
	(folder / "ext").write_text("subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\n")
	call("openssl", "x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
		"-CAcreateserial", "-days", "1", "-extfile", "ext", "-out", "leaf.pem")
	(folder / "nginx.conf").write_text(CONFIG)
	args = [nginx, "-p", str(folder) + "/", "-c", str(folder / "nginx.conf"), "-e", "stderr"]
	subprocess.run([*args, "-t"], check=True)
	return args


@contextlib.contextmanager
def running(command, cwd):
	with subprocess.Popen(command, cwd=cwd, stdout=subprocess.DEVNULL) as proc:
		try:
			yield
		finally:
			proc.terminate()
			proc.wait(timeout=10)


@unittest.skipUnless(
	os.getenv("GITHUB_ACTIONS") == "true"
	and os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
	and os.getenv("GITHUB_REPOSITORY") == "Dinext-pro/dinext-common"
	and os.getenv("GITHUB_REF") == "refs/heads/feature/portal-upload-check-20261218",
	"Reserved for the isolated HTTPS acceptance job",
)
class TestPortalHttpsUpload(unittest.TestCase):
	def test_private_multipart(self):
		sites = Path(os.environ["RUNNER_TEMP"]) / "dinext-test-bench" / "sites"
		self.assertEqual(frappe.local.site, "ci.test")
		self.assertFalse((sites / SITE).exists())
		other_config = (sites / "ci.test/site_config.json").read_bytes()
		common_config = (sites / "common_site_config.json").read_bytes()

		def run(*args, capture=False):
			return subprocess.run([sys.executable, *args], cwd=sites, check=True, text=True,
				stdout=subprocess.PIPE if capture else None, timeout=900).stdout

		bench = ["-m", "frappe.utils.bench_helper", "frappe"]
		run(*bench, "new-site", SITE, "--db-host", "127.0.0.1", "--no-mariadb-socket",
			"--mariadb-root-password", "ci", "--admin-password", secrets.token_urlsafe())
		for app in frappe.get_installed_apps():
			if app != "frappe":
				run(*bench, "--site", SITE, "execute", "frappe.cache_manager.clear_global_cache")
				run(*bench, "--site", SITE, "install-app", app)
		run(*bench, "--site", SITE, "migrate")
		keys = json.loads(run("-c", FIXTURES, capture=True).splitlines()[-1])
		with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
			folder = Path(tmp)
			with running([sys.executable, "-c", SERVER], sites), running(proxy(folder), folder):
				self.exercise_requests(keys, str(folder / "ca.pem"))
		run("-c", VERIFY)
		self.assertTrue((sites / "ci.test/site_config.json").read_bytes() == other_config)
		self.assertTrue((sites / "common_site_config.json").read_bytes() == common_config)

	def exercise_requests(self, keys, ca):
		def call(method, path, user=None, **values):
			headers = {"Accept": "application/json"}
			if user:
				headers["Authorization"] = keys[user]
			return requests.request(method, BASE + path, headers=headers, timeout=120,
				allow_redirects=False, verify=ca, **values)

		for _ in range(60):
			try:
				if call("GET", "/api/method/ping").status_code == 200:
					break
			except requests.ConnectionError:
				pass
			time.sleep(0.5)
		else:
			self.fail("Disposable HTTPS site did not start")
		for name in keys:
			result = call("GET", "/api/method/frappe.auth.get_logged_user", name)
			self.assertEqual(result.status_code, 200)
			self.assertEqual(result.json()["message"], name + "@example.invalid")

		def upload(filename, data):
			return call("POST", "/api/method/upload_file", "owner",
				data={"is_private": "1", "doctype": "Task", "docname": "UPLOAD-CI"},
				files={"file": (filename, data, "application/octet-stream")})

		content = os.urandom(50 * MIB)
		digest = hashlib.sha256(content).hexdigest()
		response = upload("private.bin", content)
		reason = response.json().get("exc_type") if "application/json" in response.headers.get("Content-Type", "") else None
		self.assertEqual(response.status_code, 200, f"Authorized multipart upload returned {reason}")
		doc = response.json()["message"]
		self.assertEqual(doc["owner"], "owner@example.invalid")
		self.assertEqual(int(doc["is_private"]), 1)
		path = doc["file_url"]
		self.assertTrue(path.startswith("/private/files/"))
		download = call("GET", path, "owner")
		self.assertEqual(download.status_code, 200)
		self.assertEqual(len(download.content), 52428800)
		self.assertEqual(hashlib.sha256(download.content).hexdigest(), digest)
		denials = [call("GET", path, user).status_code for user in (None, "other")]
		for status in denials:
			self.assertIn(status, (403, 404))
		self.assertEqual(upload("oversize.bin", os.urandom(53 * MIB)).status_code, 413)
		info = f"HTTPS verified 52428800 bytes, SHA256 {digest}, denials {denials}, 53 MiB status 413"
		print(info, flush=True)
		with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as results:
			results.write(f"\n### Private upload\n\n{info}\n")
