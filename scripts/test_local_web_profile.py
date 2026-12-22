"""Exercise the Bench includes with Nginx, two synthetic sites and an upstream."""

import http.client
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

INCLUDES = Path(__file__).resolve().parent / "nginx"


class RequestRecorder(BaseHTTPRequestHandler):
	def do_GET(self):
		payload = json.dumps({"uri": self.path, "site": self.headers.get("X-Frappe-Site-Name")}).encode()
		self.send_response(200)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(payload)))
		self.end_headers()
		self.wfile.write(payload)

	def log_message(self, _format, *args):
		pass


class TestBenchNginxProfile(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		workspace = tempfile.TemporaryDirectory()
		cls.addClassCleanup(workspace.cleanup)
		root = Path(workspace.name).resolve()
		regular_site = root / "regular.test"
		regular_files = regular_site / "public" / "files"
		regular_files.mkdir(parents=True)
		alternate_site = root / "alternate-site"
		(alternate_site / "public").mkdir(parents=True)
		linked_site = root / "linked.test"
		linked_site.symlink_to(alternate_site, target_is_directory=True)
		linked_files = root / "alternate-files"
		linked_files.mkdir()
		(alternate_site / "public" / "files").symlink_to(linked_files, target_is_directory=True)

		(regular_files / "theme.css").write_bytes(b"body{color:red}")
		(linked_files / "theme.css").write_bytes(b"body{color:blue}")
		(regular_files / "fixture %.png").write_bytes(b"fixture bytes")
		(regular_files / "image.svg").write_text("<svg/>")
		(regular_files / "directory").mkdir()
		(regular_files / "directory" / "index.html").write_text("private index fixture")
		(regular_files / "same-file.css").symlink_to(linked_files / "theme.css")
		(regular_files / "other-site").symlink_to(linked_files, target_is_directory=True)

		upstream = ThreadingHTTPServer(("127.0.0.1", 0), RequestRecorder)
		cls.addClassCleanup(upstream.server_close)
		threading.Thread(target=upstream.serve_forever, daemon=True).start()
		cls.addClassCleanup(upstream.shutdown)
		with socket.socket() as listener:
			listener.bind(("127.0.0.1", 0))
			cls.port = listener.getsockname()[1]

		servers = [
			cls.server_config(site.name, (site / "public" / "files").resolve(strict=True))
			for site in (regular_site, linked_site)
		]
		config = root / "nginx.conf"
		mime_types = Path(os.environ.get("NGINX_MIME_TYPES", "/etc/nginx/mime.types"))
		config.write_text(f'''
error_log stderr;
pid "{root / 'nginx.pid'}";
events {{}}
http {{
    access_log off;
    include "{mime_types}";
    default_type application/octet-stream;
    client_body_temp_path "{root}";
    proxy_temp_path "{root}";
    fastcgi_temp_path "{root}";
    uwsgi_temp_path "{root}";
    scgi_temp_path "{root}";
    upstream fixture-frappe {{ server 127.0.0.1:{upstream.server_port}; }}
    include "{INCLUDES / 'bench-file-types.conf'}";
    server {{ listen 127.0.0.1:{cls.port} default_server; server_name _; return 404; }}
    {''.join(servers)}
}}
''')
		command = [os.environ.get("NGINX_BINARY", "nginx"), "-e", "stderr", "-p", str(root), "-c", str(config)]
		test = subprocess.run([*command, "-t"], capture_output=True, text=True, check=False)
		if test.returncode:
			raise AssertionError(test.stderr)
		log = (root / "nginx.log").open("w+")
		cls.addClassCleanup(log.close)
		nginx = subprocess.Popen([*command, "-g", "daemon off;"], stdout=log, stderr=log)
		cls.addClassCleanup(cls.stop_nginx, nginx)
		for _ in range(50):
			try:
				with socket.create_connection(("127.0.0.1", cls.port), timeout=0.1):
					return
			except ConnectionRefusedError:
				if nginx.poll() is not None:
					break
				time.sleep(0.02)
		log.seek(0)
		raise AssertionError(f"Nginx did not start: {log.read()}")

	@staticmethod
	def stop_nginx(process):
		if process.poll() is None:
			process.terminate()
		try:
			process.wait(timeout=5)
		except subprocess.TimeoutExpired:
			process.kill()
			process.wait(timeout=5)

	@classmethod
	def server_config(cls, name, files):
		return f'''
server {{
    listen 127.0.0.1:{cls.port};
    server_name {name};
    set $dinext_site "{name}";
    set $dinext_public_files "{files}";
    set $dinext_frappe_upstream fixture-frappe;
    set $dinext_accel_redirect "";
    add_header Referrer-Policy "same-origin, strict-origin-when-cross-origin";
    add_header X-Content-Type-Options nosniff;
    add_header Content-Disposition $dinext_file_content_disposition;
    include "{INCLUDES / 'bench-public-files.conf'}";
    location / {{
        include "{INCLUDES / 'bench-frappe.conf'}";
    }}
}}
'''

	def request(self, uri, site="regular.test", **headers):
		connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
		try:
			connection.request("GET", uri, headers={"Host": site, **headers})
			response = connection.getresponse()
			return response.status, response.headers, response.read()
		finally:
			connection.close()

	def test_uses_the_selected_sites_resolved_public_files_root(self):
		for site, css in (("regular.test", b"body{color:red}"), ("linked.test", b"body{color:blue}")):
			with self.subTest(site=site):
				status, headers, body = self.request(
					"/files/theme.css", site, **{"X-Frappe-Site-Name": "foreign.test"}
				)
				self.assertEqual(status, 200)
				self.assertEqual(headers["Content-Type"], "text/css")
				self.assertEqual(body, css)
		self.assertEqual(self.request("/files/theme.css", "foreign.test")[0], 404)

	def test_public_file_names_keep_spaces_and_percent_signs(self):
		uri = "/files/" + quote("fixture %.png") + "?ignore=%2520"
		status, headers, body = self.request(uri)
		self.assertEqual(status, 200)
		self.assertEqual(headers["Content-Type"], "image/png")
		self.assertEqual(body, b"fixture bytes")

	def test_file_security_headers_follow_the_response_type(self):
		status, headers, _ = self.request("/files/image.svg")
		self.assertEqual(status, 200)
		self.assertEqual(headers["Content-Type"], "image/svg+xml")
		self.assertEqual(headers["Content-Disposition"], "attachment")
		self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
		self.assertIsNone(self.request("/files/theme.css")[1]["Content-Disposition"])

	def test_plain_public_files_inherit_bench_security_headers(self):
		status, headers, _ = self.request("/files/theme.css")
		self.assertEqual(status, 200)
		self.assertEqual(headers["Referrer-Policy"], "same-origin, strict-origin-when-cross-origin")
		self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

	def test_applies_attachment_policy_only_to_public_files(self):
		status, headers, _ = self.request("/ordinary-page.svg")
		self.assertEqual(status, 200)
		self.assertIsNone(headers["Content-Disposition"])

	def test_rejects_missing_files_directories_and_symlinks_within_public_root(self):
		for uri in (
			"/files",
			"/files/",
			"/files/missing.css",
			"/files/directory",
			"/files/directory/",
			"/files/same-file.css",
			"/files/other-site/theme.css",
		):
			with self.subTest(uri=uri):
				self.assertEqual(self.request(uri)[0], 404)

	def test_forwards_the_original_encoded_path_query_and_selected_site(self):
		uri = "/private/files/%d1%82%d0%b5%d1%81%d1%82%20%25.png?fid=fixture&token=a%2Bb%25&token=x+y"
		status, _, body = self.request(uri, "linked.test", **{"X-Frappe-Site-Name": "regular.test"})
		self.assertEqual(status, 200)
		self.assertEqual(json.loads(body), {"site": "linked.test", "uri": uri})


if __name__ == "__main__":
	unittest.main()
