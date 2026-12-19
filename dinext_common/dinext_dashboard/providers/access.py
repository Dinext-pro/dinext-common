"""Resolve Hub navigation against the current Desk user's access."""

from dataclasses import dataclass
from functools import cached_property
from urllib.parse import unquote, urlsplit, urlunsplit

import frappe
from frappe.boot import get_allowed_reports
from frappe.desk.query_report import get_report_doc
from frappe.desk.utils import slug
from frappe.utils import get_url, get_url_to_list
from frappe.utils.data import get_absolute_url, get_url_to_report, quoted

from dinext_common.permission_checks import quiet_permission_checks

TARGET_ACCESS_HOOK = "dinext_dashboard_target_access"
MAX_RECENT_ROUTES = 50
DESK_SIDEBAR = "frappe.desk.desktop.get_workspace_sidebar_items"

# Views supported by the Desk router. Named reports and boards have their own targets.
LIST_VIEWS = {"list", "tree", "report", "calendar", "gantt", "image", "inbox", "kanban", "map"}


@dataclass(frozen=True)
class HubTarget:
	kind: str
	name: str
	record_name: str | None = None


class HubAccess:
	"""Reuse routing metadata and permission results for one Hub response."""

	def __init__(self, pages=None):
		if pages is not None:
			self._workspaces = [page for page in pages.values() if not page.get("is_hidden")]
		self._routes: dict[HubTarget, str | None] = {}

	@cached_property
	def _checks(self):
		return [frappe.get_attr(path) for path in frappe.get_hooks(TARGET_ACCESS_HOOK)]

	@quiet_permission_checks()
	def allows_target(self, target):
		"""Apply the application checks to a target already filtered by Desk."""
		try:
			return not any(check(target, "open") is False for check in self._checks)
		except (frappe.DoesNotExistError, frappe.PermissionError):
			return False

	@cached_property
	def _workspaces(self):
		get_sidebar = frappe.get_attr(frappe.override_whitelisted_method(DESK_SIDEBAR))
		return [frappe._dict(page) for page in get_sidebar()["pages"] if not page.get("is_hidden")]

	@cached_property
	def _doctype_slugs(self):
		doctypes = {slug(name): name for name in frappe.get_user().get_can_read()}
		for layout in frappe.get_all("DocType Layout", fields=["name", "document_type"]):
			doctypes[slug(layout.name)] = layout.document_type
		return doctypes

	@cached_property
	def _site_authorities(self):
		request = getattr(frappe.local, "request", None)
		addresses = [urlsplit(get_url())]
		if request:
			addresses.append(urlsplit(request.host_url))
		return {(address.hostname, address.port) for address in addresses}

	def _workspace(self, name, *, public=None):
		for page in self._workspaces:
			if public is not None and bool(page.get("public")) != public:
				continue
			if name in (page.name, page.title, slug(page.title)):
				return page
		return None

	def card_route(self, kind, value):
		if not value:
			return None
		if kind == "URL":
			return self._url_card_route(value.strip())
		if kind in {"Workspace", "DocType", "Page", "Report"}:
			return self._route(HubTarget(kind, value))
		return None

	@cached_property
	def _reports(self):
		return get_allowed_reports(cache=True)

	@cached_property
	def _singles(self):
		return set(frappe.get_all("DocType", filters={"issingle": 1}, pluck="name"))

	def discover(self, kind, value):
		"""Check a Desk-filtered catalog label without fetching report data or routes."""
		if not value:
			return False
		if kind == "DocType" and value not in self._singles:
			if value not in self._doctype_slugs.values():
				return False
		elif kind == "Report" and value in self._reports:
			report = self._reports[value]
			if report.get("report_type") in ("Custom Report", "Report Builder"):
				return bool(self.card_route(kind, value))
			if not frappe.has_permission(report.get("ref_doctype"), "report"):
				return False
		else:
			return bool(self.card_route(kind, value))
		return self.allows_target(HubTarget(kind, value))

	def history_routes(self, routes, *, limit):
		visible = []
		seen = set()
		for value in routes:
			parts = value.split("/") if isinstance(value, str) else value
			if (
				not isinstance(parts, list)
				or not parts
				or not all(isinstance(part, str) and part for part in parts)
			):
				continue
			target = self._history_target(parts)
			route = self._route(target) if target else None
			if not route or route in seen:
				continue
			seen.add(route)
			visible.append({"parts": parts, "route": route})
			if len(visible) >= limit:
				break
		return visible

	def _history_target(self, parts):
		kind, *rest = parts
		if kind == "Form" and len(rest) > 1:
			name = "/".join(rest[1:])
			if not name.lower().startswith("new-"):
				return HubTarget("DocType", rest[0], name)
		elif kind in {"List", "Tree"} and rest:
			if len(rest) > 2 and rest[1] == "Report":
				return HubTarget("Report", "/".join(rest[2:]), rest[0])
			return HubTarget("DocType", rest[0])
		elif kind == "Workspaces" and rest:
			private = rest[0] == "private"
			name = "/".join(rest[1:] if private else rest)
			page = self._workspace(name, public=not private)
			if page:
				return HubTarget("Workspace", page.name)
		elif kind == "query-report" and rest:
			return HubTarget("Report", "/".join(rest))
		elif not rest:
			return HubTarget("Page", kind)
		return None

	def _url_card_route(self, value):
		try:
			parsed = urlsplit(value)
			authority = (parsed.hostname, parsed.port)
		except ValueError:
			return None
		if parsed.scheme not in {"", "http", "https"} or "\\" in value:
			return None
		if parsed.netloc and authority not in self._site_authorities:
			return value
		if (parsed.scheme and not parsed.netloc) or not parsed.path.startswith("/app/"):
			return None

		parts = [unquote(part) for part in parsed.path.removeprefix("/app/").rstrip("/").split("/")]
		target = self._desk_path_target(parts)
		route = self._route(target) if target else None
		if not route:
			return None

		# A Desk list layout or view may carry its own route segment.
		if target.kind == "DocType":
			route = parsed.path
		return urlunsplit(("", "", route, parsed.query, parsed.fragment))

	def _desk_path_target(self, parts):
		first, *rest = parts
		if first == "query-report" and rest:
			return HubTarget("Report", "/".join(rest))
		if first in {"private", "workspaces"} and rest:
			if page := self._workspace("/".join(rest), public=first == "workspaces"):
				return HubTarget("Workspace", page.name)
			return None
		if not rest and (page := self._workspace(first, public=True)):
			return HubTarget("Workspace", page.name)
		if doctype := self._doctype_slugs.get(first):
			if rest[:1] == ["view"] and len(rest) >= 2:
				if rest[1] == "report" and len(rest) > 2:
					return HubTarget("Report", "/".join(rest[2:]), doctype)
				if rest[1] in LIST_VIEWS and len(rest) == 2:
					return HubTarget("DocType", doctype)
				return None
			return HubTarget("DocType", doctype, "/".join(rest) or None)
		if first and not rest:
			return HubTarget("Page", first)
		return None

	def _route(self, target):
		if target not in self._routes:
			self._routes[target] = self._checked_route(target)
		return self._routes[target]

	@quiet_permission_checks()
	def _checked_route(self, target):
		try:
			if target.kind == "Workspace":
				page = self._workspace(target.name)
				if not page or not frappe.has_permission("Workspace", "read", doc=page.name):
					return None
				target = HubTarget("Workspace", page.name)
				prefix = "/app/" if page.public else "/app/private/"
				route = prefix + quoted(slug(page.title))
			elif target.kind == "DocType":
				route, target = self._document_route(target)
			elif target.kind == "Page":
				page = frappe.get_doc("Page", target.name)
				if not page.is_permitted():
					return None
				target = HubTarget("Page", page.name)
				route = "/app/" + quoted(page.name)
			else:
				report = frappe.get_cached_doc("Report", target.name)
				if target.record_name and target.record_name != report.ref_doctype:
					return None
				target = HubTarget("Report", report.name)
				route = self._report_route(target, report)

			if route and self.allows_target(target):
				return route
		except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError):
			return None
		return None

	def _document_route(self, target):
		meta = frappe.get_meta(target.name)
		if meta.istable or meta.name not in self._doctype_slugs.values():
			return None, target
		name = target.record_name or (meta.name if meta.issingle else None)
		if name:
			if meta.issingle and name != meta.name:
				return None, target
			doc = frappe.get_doc(meta.name, name)
			if not doc.has_permission("read"):
				return None, target
			if meta.issingle:
				route = urlsplit(get_url_to_list(meta.name)).path
			else:
				route = get_absolute_url(meta.name, doc.name)
			return route, HubTarget("DocType", meta.name, doc.name)
		if frappe.has_permission(meta.name, "read"):
			return urlsplit(get_url_to_list(meta.name)).path, HubTarget("DocType", meta.name)
		return None, target

	def _report_route(self, target, report):
		if report.disabled or not report.ref_doctype or not report.is_permitted():
			return None
		if not report.has_permission("read"):
			grants = [check(target, "report_metadata") for check in self._checks]
			if False in grants or True not in grants:
				return None

		if report.report_type == "Report Builder":
			if not self._route(HubTarget("DocType", report.ref_doctype)):
				return None
		else:
			if not _valid_report_references(report):
				return None
			try:
				get_report_doc(report.name)
			except (ValueError, AttributeError):
				# An invalid saved report definition cannot be opened in Desk.
				return None
		return urlsplit(get_url_to_report(report.name, report.report_type, report.ref_doctype)).path


def _valid_report_references(report):
	seen = {report.name}
	while report.report_type == "Custom Report":
		if not report.reference_report or report.reference_report in seen:
			return False
		report = frappe.get_cached_doc("Report", report.reference_report)
		if report.name in seen or report.disabled or not report.is_permitted():
			return False
		seen.add(report.name)
	return True
