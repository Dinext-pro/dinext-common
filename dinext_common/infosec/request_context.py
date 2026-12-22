import re
from functools import wraps
from ipaddress import ip_network
from threading import Lock

import frappe
from werkzeug.exceptions import HTTPException

from dinext_common.infosec import context


_TRACEPARENT = re.compile(r"00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}")
_ROUTE_PARAMETER = re.compile(r"<(?:\w+:)?(\w+)>")
_ADAPTER_LOCK = Lock()
_installed = False


def _route(path, environ):
	if path.startswith("/api/"):
		if "wsgi.url_scheme" not in environ:
			return "/api/{route}"
		from frappe.api import API_URL_MAP

		try:
			rule, _arguments = API_URL_MAP.bind_to_environ(environ).match(return_rule=True)
		except HTTPException:
			return "/api/{route}"
		template = _ROUTE_PARAMETER.sub(r"{\1}", rule.rule.rstrip("/"))
		return template if template in context.ROUTES else "/api/{route}"
	if path.startswith("/private/files/"):
		return "/private/files/{file}"
	if path.startswith("/app/"):
		return "/app/{page}"
	return path if path in {"/", "/login", "/printview", "/app"} else "/{route}"


def _trusted_networks(config):
	values = config.get("information_security_trusted_proxy_cidrs", [])
	if not isinstance(values, list) or len(values) > 32:
		return ()
	try:
		networks = tuple(ip_network(value) for value in values if isinstance(value, str) and "/" in value)
	except ValueError:
		return ()
	return networks if len(networks) == len(values) and all(network.prefixlen for network in networks) else ()


def _trusted(address, networks):
	return address is not None and any(address in network for network in networks)


def _forwarded_client(header, peer, networks):
	if not isinstance(header, str) or len(header) > 1024:
		return peer
	chain = header.split(",")
	if len(chain) > 16:
		return peer
	addresses = [context.address(value.strip()) for value in chain]
	if None in addresses:
		return peer
	return next((value for value in reversed(addresses) if not _trusted(value, networks)), peer)


def request_metadata(request):
	environ = getattr(request, "environ", {}) or {}
	headers = getattr(request, "headers", {}) or {}
	config = getattr(frappe.local, "conf", {}) or {}
	original = environ.get("werkzeug.proxy_fix.orig", environ)
	peer = context.address(original.get("REMOTE_ADDR"))
	destination = context.address(config.get("information_security_destination_ip"))
	if destination is None:
		destination = context.address(environ.get("SERVER_ADDR"))
	result = {"route": _route(getattr(request, "path", "") or "", environ)}
	if (method := getattr(request, "method", None)) in context.HTTP_METHODS:
		result["http_method"] = method
	if destination is not None:
		result["destination_ip"] = str(destination)
	if peer is None:
		return result
	result["peer_ip"] = result["client_ip"] = str(peer)
	networks = _trusted_networks(config)
	if not _trusted(peer, networks):
		return result
	result["client_ip"] = str(_forwarded_client(headers.get("X-Forwarded-For"), peer, networks))
	request_id = headers.get("X-Request-ID")
	if context.valid_correlation("gateway_request_id", request_id):
		result["gateway_request_id"] = request_id
	traceparent = headers.get("traceparent")
	if isinstance(traceparent, str) and len(traceparent) == 55:
		match = _TRACEPARENT.fullmatch(traceparent)
		if match and match[1] != "0" * 32 and match[2] != "0" * 16:
			result["trace_id"] = match[1]
	return result


def current_request_context():
	request = getattr(frappe.local, "request", None)
	if request is None:
		return {}
	cache = getattr(frappe.local, "infosec_request_metadata", None)
	if cache is None or cache[0] is not request:
		cache = frappe.local.infosec_request_metadata = request, request_metadata(request)
	result = dict(cache[1])
	if method := authentication_method():
		result["auth_method"] = method
	return result


def authentication_method():
	session = getattr(frappe.local, "session", None) or {}
	user = session.get("user")
	if user in (None, "", "Guest"):
		return "anonymous"
	confirmed = getattr(frappe.local, "infosec_verified_auth", None)
	if confirmed and confirmed[0] == user and confirmed[1] is session.get("data"):
		return confirmed[2]
	native = getattr(frappe.local, "session_obj", None)
	if native and native.data is session and native.sid == session.get("sid") and native.sid not in (None, user, "Guest"):
		return "session_cookie"
	return None


def observe_authentication(native, method):
	@wraps(native)
	def wrapped(*args, **kwargs):
		before = (getattr(frappe.local, "session", None) or {}).get("data")
		result = native(*args, **kwargs)
		session = getattr(frappe.local, "session", None) or {}
		if session.get("user") not in (None, "", "Guest") and session.get("data") is not before:
			frappe.local.infosec_verified_auth = session["user"], session["data"], method
		return result

	return wrapped


def _impersonation(native):
	@wraps(native)
	def wrapped(*args, **kwargs):
		session = getattr(frappe.local, "session", None) or {}
		prior = getattr(frappe.local, "infosec_impersonator", None)
		frappe.local.infosec_impersonator = (session.get("data") or {}).get("impersonated_by") or session.get("user")
		try:
			return native(*args, **kwargs)
		finally:
			frappe.local.infosec_impersonator = prior

	return wrapped


def install_auth_adapters():
	global _installed
	with _ADAPTER_LOCK:
		if _installed:
			return
		from frappe import auth

		auth.validate_oauth = observe_authentication(auth.validate_oauth, "oauth2")
		auth.validate_api_key_secret = observe_authentication(auth.validate_api_key_secret, "api_key")
		auth.LoginManager.impersonate = _impersonation(auth.LoginManager.impersonate)
		_installed = True
