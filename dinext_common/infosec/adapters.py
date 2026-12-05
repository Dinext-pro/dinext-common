# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

"""Adapters for deployment-managed audit destinations."""

import hashlib
import json
import os
import re
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import frappe
import requests

from dinext_common.infosec.events import digest, packed

_SHA256 = re.compile(r"[0-9a-fA-F]{64}")


def _site_option(key):
	return frappe.conf.get(key)


def _absolute_path(value):
	if not isinstance(value, str) or not Path(value).is_absolute():
		raise ValueError("Configure an absolute path for the audit adapter")
	return Path(value)


def _read_archive(path):
	fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
	with os.fdopen(fd, encoding="utf-8") as handle:
		return json.load(handle)


def archive_to_directory(manifest, records):
	"""Publish a generation exactly once and verify what the archive retained."""
	directory = _absolute_path(_site_option("information_security_archive_directory")).resolve(strict=True)
	if not directory.is_dir():
		raise ValueError("The audit archive must be a directory")
	site = frappe.local.site if getattr(frappe.local, "site", None) else None
	if site:
		site_root = Path(frappe.get_site_path()).resolve()
		if directory == site_root or site_root in directory.parents:
			raise ValueError("The archive must be outside the application site directory")
	if manifest["count"] != len(records) or manifest["digest"] != digest(records):
		raise ValueError("Audit archive manifest does not match the events")
	identity = [manifest["site"], manifest["stream"], manifest["generation"]]
	path = directory / f"audit-{digest(identity)}.json"
	data = {"manifest": manifest, "records": records}
	if not path.exists():
		with NamedTemporaryFile(prefix=".audit-", dir=directory, delete=False) as handle:
			temp_path = Path(handle.name)
			try:
				handle.write(packed(data).encode("ascii"))
				handle.flush()
				os.fsync(handle.fileno())
				try:
					os.link(temp_path, path)
				except FileExistsError:
					pass
			finally:
				temp_path.unlink(missing_ok=True)

	dir_fd = os.open(directory, os.O_DIRECTORY)
	try:
		os.fsync(dir_fd)
	finally:
		os.close(dir_fd)
	if _read_archive(path) != data:
		raise ValueError("Conflicting audit archive contents")
	return {"count": manifest["count"], "digest": manifest["digest"], "receipt": path.name}


@contextmanager
def collector_transport(handler):
	if handler is not send_to_collector:
		yield handler
		return
	with requests.Session() as session:
		yield partial(handler, session=session)


def send_to_collector(event, *, session=None):
	"""Send one event and read the collector's bounded durable receipt."""
	url = _site_option("information_security_collector_url")
	parts = urlsplit(url or "")
	if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
		raise ValueError("Configure an HTTPS collector URL without embedded credentials")
	token = _site_option("information_security_collector_token")
	headers = {"Accept": "application/json"}
	if token:
		headers["Authorization"] = f"Bearer {token}"
	client = session if session is not None else requests
	if session is not None:
		session.cookies.clear()
	with client.post(url, json=event, headers=headers, timeout=(3, 8), allow_redirects=False, stream=True) as response:
		response.raise_for_status()
		if response.status_code != 200:
			raise ValueError("Collector did not return an audit receipt")
		body = response.raw.read(4097, decode_content=True)
		if len(body) > 4096:
			raise ValueError("Collector receipt is too large")
	return json.loads(body)


def verify_components(components):
	"""Compare deployment-approved files with their configured SHA-256 values."""
	config = _site_option("information_security_integrity_files") or {}
	results = {}
	for name in components:
		component = config.get(name) or {}
		results[name] = False
		if not isinstance(component, dict):
			continue
		expected = component.get("sha256")
		if not isinstance(expected, str) or not _SHA256.fullmatch(expected):
			continue
		try:
			path = _absolute_path(component.get("path"))
			fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
			with os.fdopen(fd, "rb") as handle:
				if not S_ISREG(os.fstat(handle.fileno()).st_mode):
					continue
				checksum = hashlib.sha256()
				for chunk in iter(partial(handle.read, 1024 * 1024), b""):
					checksum.update(chunk)
		except (OSError, ValueError):
			continue
		results[name] = checksum.hexdigest() == expected.lower()
	return results
