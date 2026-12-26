"""Staff portal views backed by the existing Contact, Document and Event types."""

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from urllib.parse import quote

import frappe
from frappe import _, permissions
from frappe.permissions import get_allowed_docs_for_doctype, get_user_permissions
from frappe.utils import cint, getdate, strip_html

from dinext_common.portal import leave

KIND = "custom_staff_record_kind"
DATA = "custom_staff_record_data"
PDF = "custom_staff_certificate_file"
CERTIFICATE_PROVIDER = "dinext_staff_portal"
DEFAULT_KEY = "dinext_standard_staff_records"
EDITABLE_RECORDS = {"certificate", "leave"}

# Keep source fields explicit. In particular, neither Contact nor Document is
# returned as a general-purpose document representation by the portal.
SOURCES = {
	"directory": (
		"Contact",
		("display_name", "job_title", "org_unit", "office", "work_email", "photo", "search_terms"),
	),
	"resource": (
		"Document",
		("resource_title", "summary", "company", "source_url", "action_url", "search_terms"),
	),
	"certificate": (
		"Document",
		("certificate_title", "employee", "training_event", "issued_on", "certificate_file"),
	),
	"leave": (
		"Event",
		("plan_title", "employee", "company", "department", "from_date", "to_date", "plan_status",
		 "source_leave", "color", "amended_from"),
	),
}
REQUIRED = {
	"directory": ("display_name", "job_title", "org_unit"),
	"resource": ("resource_title", "company", "source_url"),
	"certificate": ("certificate_title", "employee", "training_event", "issued_on"),
	"leave": ("plan_title", "employee", "company", "from_date", "to_date"),
}
LINK_FIELDS = {
	"resource": {"company": "Company"},
	"certificate": {"employee": "Employee", "training_event": "Training Event"},
	"leave": {"employee": "Employee", "company": "Company", "department": "Department",
			  "source_leave": "Leave Application"},
}
_writer = ContextVar("staff_portal_write", default=False)


def settings():
	raw = frappe.db.get_global(DEFAULT_KEY)
	return frappe.parse_json(raw) if raw else None


def enabled():
	return bool((settings() or {}).get("enabled"))


def _known_kind(kind):
	if kind not in SOURCES:
		raise frappe.PermissionError
	return SOURCES[kind]


def _installed(doctype):
	return bool(frappe.db.exists("DocType", doctype, cache=True) and frappe.get_meta(doctype).has_field(KIND))


def marked(doc):
	kind = doc.get(KIND)
	return kind if kind in SOURCES and SOURCES[kind][0] == doc.doctype else None


def records(kind, filters=None):
	doctype, _ = _known_kind(kind)
	if not _installed(doctype):
		return []
	return frappe.get_all(doctype, filters={KIND: kind, **(filters or {})},
		fields=["name", "owner", "creation", "modified", DATA], order_by="name asc")


def record(kind, name):
	doctype, _ = _known_kind(kind)
	if _installed(doctype):
		key = frappe.db.get_value(doctype, {"name": name, KIND: kind}, "name")
		if key:
			return frappe.get_doc(doctype, key)
	raise frappe.PermissionError


def data_of(doc):
	return frappe.parse_json(doc.get(DATA) or "{}")


def _user_links_allow(kind, values, user):
	target, _ = SOURCES[kind]
	strict = bool(frappe.get_system_settings("apply_strict_user_permissions"))
	permissions = get_user_permissions(user)
	for field, link_type in LINK_FIELDS.get(kind, {}).items():
		value = values.get(field)
		if not value and not strict:
			continue
		allowances = permissions.get(link_type, [])
		allowed = get_allowed_docs_for_doctype(allowances, target)
		if allowed and value not in allowed:
			return False
	return True


def allowed(kind, action, *, doc=None, values=None, user=None, config=None, share_reference=None):
	config = config if config is not None else settings()
	if not config or kind not in SOURCES:
		return False
	user = user or frappe.session.user
	if user == "Guest" or not user:
		return False
	data = values if values is not None else (data_of(doc) if doc is not None else {})
	if kind == "leave" and action in ("write", "create", "submit", "cancel", "delete"):
		profiles = leave.profiles()
		if profiles and (
			leave.profile_for(data.get("company"), profiles)
			or (doc and leave.profile_for(data_of(doc).get("company"), profiles))
			or leave.profile_for(frappe.db.get_value("Employee", data.get("employee"), "company"), profiles)
		):
			return False
	if user == "Administrator":
		return True
	roles = set(frappe.get_roles(user))
	owner = doc.get("owner") if doc is not None else None
	if action == "write" and kind == "leave" and cint(data.get("docstatus")):
		return False
	right = "read" if action == "select" else action
	rules = [
		p for p in config.get("roles", {}).get(kind, [])
		if p["role"] in roles and p.get(right)
	]
	for rule in rules:
		if rule.get("if_owner") and right != "create":
			if owner == user:
				return True
		elif _user_links_allow(kind, data, user):
			return True
	if not doc or not doc.get("name") or kind == "resource":
		return False
	share_right = "read" if right in ("read", "email", "print") else right
	if share_right not in ("read", "write", "submit", "share"):
		return False
	share_type, share_name = share_reference or (SOURCES[kind][0], doc.get("name"))
	return bool(frappe.share.get_shared(
		share_type, user, rights=[share_right],
		filters=[["share_name", "=", share_name]], limit=1,
	))


def _require(kind, action, **kwargs):
	if not enabled() or not allowed(kind, action, **kwargs):
		raise frappe.PermissionError


@contextmanager
def writing():
	token = _writer.set(True)
	try:
		yield
	finally:
		_writer.reset(token)


def query_condition(user=None, doctype=None):
	# Route private portal rows through their own permission projection.
	# Stock permissions and list behavior remain in effect on ordinary rows.
	if not doctype or not _installed(doctype):
		return None
	return f"coalesce(tab{doctype}.{KIND}, '') = ''"


def contact_query_condition(user=None, doctype=None):
	return query_condition(user, "Contact")


def document_query_condition(user=None, doctype=None):
	if _installed("Document"):
		return f"coalesce(`tabDocument`.`{KIND}`, '') != 'certificate'"


def event_query_condition(user=None, doctype=None):
	return query_condition(user, "Event")


def document_permission(doc, ptype=None, user=None, **kwargs):
	kind = marked(doc)
	if kind == "resource" or not kind:
		return None
	if ptype in ("read", "select", "print", "email"):
		return allowed(kind, ptype, doc=doc, user=user)
	return False


def guard_storage(doc, method=None):
	if _writer.get():
		return
	previous = doc.get_doc_before_save()
	kind = marked(doc) or (marked(previous) if previous else None)
	if not kind:
		return
	if kind == "resource" and method != "on_trash" and previous and all(
		doc.get(field) == previous.get(field) for field in (KIND, DATA)
	):
		return
	raise frappe.PermissionError


def guard_share(doc, method=None):
	if _writer.get():
		return
	doctype = doc.share_doctype
	if doctype in ("Contact", "Document", "Event") and _installed(doctype):
		kind = frappe.db.get_value(doctype, doc.share_name, KIND)
		if kind and kind != "resource":
			raise frappe.PermissionError


def guard_file(doc, method=None):
	if _writer.get():
		return
	before = doc.get_doc_before_save()
	for target in filter(None, (doc, before)):
		if (
			target.attached_to_doctype == "Document"
			and target.attached_to_name
			and _installed("Document")
			and frappe.db.get_value("Document", target.attached_to_name, KIND) == "certificate"
		):
			raise frappe.PermissionError


@frappe.whitelist()
def calendar_events(start, end, user=None, for_reminder=False, filters=None):
	from frappe.desk.doctype.event.event import get_events

	conditions = frappe.parse_json(filters) if isinstance(filters, str) else filters
	if _installed("Event"):
		if isinstance(conditions, dict):
			conditions = [[field, "=", value] if not isinstance(value, (list, tuple))
						  else [field, *value] for field, value in conditions.items()]
		conditions = [*(conditions or []), ["Event", KIND, "is", "not set"]]
	return get_events(start, end, user, for_reminder, conditions)


def native_values(kind, values):
	if kind == "directory":
		return dict(first_name=values["display_name"], designation=values.get("job_title"),
					department=values.get("org_unit"), image=values.get("photo"))
	if kind == "certificate":
		return {"title": values["certificate_title"], PDF: values.get("certificate_file")}
	if kind == "leave":
		cancelled = cint(values.get("docstatus")) == 2
		source = None if cancelled else values.get("source_leave")
		return dict(
			subject=values["plan_title"], event_type="Private", event_category="Other",
			starts_on=f"{getdate(values['from_date'])} 00:00:00",
			ends_on=f"{getdate(values['to_date'])} 23:59:59", all_day=1,
			color=values.get("color"), status="Cancelled" if cancelled else "Open",
			reference_doctype="Leave Application" if source else None, reference_docname=source or None,
			send_reminder=0, repeat_this_event=0, sync_with_google_calendar=0,
		)
	return {}


def persist(kind, values, doc=None, *, owner=None):
	"""Store an authorized portal action on its native document."""
	doctype, _ = _known_kind(kind)
	new = doc is None
	doc = doc or frappe.new_doc(doctype)
	doc.update({KIND: kind, DATA: frappe.as_json(values), **native_values(kind, values)})
	if owner:
		doc.owner = owner
	provider = nullcontext()
	if kind == "certificate":
		from document_management.frappe_document_management.utils.document_provider import (
			OWNER_FIELD,
			provider_write,
		)

		doc.set(OWNER_FIELD, CERTIFICATE_PROVIDER)
		provider = provider_write(CERTIFICATE_PROVIDER)
	with writing(), provider:
		if new:
			doc.insert(ignore_permissions=True)
		else:
			doc.save(ignore_permissions=True)
	return doc


def visible_data(kind, doc, *, include_actions=False, config=None):
	stored = data_of(doc)
	values = {k: stored.get(k) for k in SOURCES[kind][1]}
	user = frappe.session.user
	if kind == "leave":
		values["docstatus"] = cint(stored.get("docstatus"))
		values["can_edit_dates"] = not values["docstatus"] and allowed("leave", "write", doc=doc, config=config)
		if values["source_leave"] and not frappe.has_permission(
			"Leave Application", "read", doc=values["source_leave"], user=user
		):
			values["source_leave"] = None
	if kind == "certificate":
		values["certificate_file"] = bool(values["certificate_file"])
		training = stored.get("training_result")
		if training and frappe.has_permission("Training Result", "read", doc=training, user=user):
			values["training_result"] = training
	if include_actions:
		values["actions"] = [
			right for right in ("write", "print", "submit") if allowed(kind, right, doc=doc, config=config)
		]
		if kind == "leave" and values["docstatus"]:
			values["actions"] = [right for right in values["actions"] if right not in ("write", "submit")]
	values["name"] = doc.get("name")
	return values


@frappe.whitelist()
def list_records(kind: str, employee=None):
	if kind not in EDITABLE_RECORDS or not enabled() or frappe.session.user == "Guest":
		raise frappe.PermissionError
	config = settings()
	if isinstance(employee, str) and employee.startswith("["):
		employee = frappe.parse_json(employee)
	if isinstance(employee, (tuple, list)) and len(employee) == 2 and employee[0] == "in":
		employees = set(employee[1])
	else:
		employees = {employee} if isinstance(employee, str) and employee else None
	rows = []
	for doc in records(kind):
		if allowed(kind, "read", doc=doc, config=config):
			view = visible_data(kind, doc, config=config)
			if employees is None or view.get("employee") in employees:
				rows.append(view)
	return {
		"records": rows,
		"create": allowed(kind, "create", config=config) or (
			kind in ("leave", "certificate") and any(
				p.get("create") and p["role"] in frappe.get_roles()
				for p in config["roles"].get(kind, [])
			)
		),
	}


@frappe.whitelist()
def read_record(kind: str, name: str):
	if kind not in EDITABLE_RECORDS:
		raise frappe.PermissionError
	doc = record(kind, name)
	_require(kind, "read", doc=doc)
	result = visible_data(kind, doc, include_actions=True)
	result["history"] = frappe.get_all("Comment", filters={
		"reference_doctype": doc.doctype, "reference_name": doc.name,
	}, fields=["comment_type", "content", "creation"], order_by="creation desc", limit=100)
	result["versions"] = [
		{"creation": row.creation, "changes": row.data} for row in frappe.get_all("Version", filters={
			"ref_doctype": doc.doctype, "docname": doc.name,
		}, fields=["creation", "data"], order_by="creation desc", limit=100)
	]
	return result


def _validate(kind, values, doc):
	for field in REQUIRED[kind]:
		if not values.get(field):
			frappe.throw(_("Required field is missing: {0}").format(_(field)))
	for field, doctype in LINK_FIELDS.get(kind, {}).items():
		if values.get(field) and not frappe.db.exists(doctype, values[field]):
			frappe.throw(_("Invalid link in {0}.").format(_(field)))
	if kind == "leave":
		values["department"] = frappe.db.get_value("Employee", values["employee"], "department")
		if getdate(values["from_date"]) > getdate(values["to_date"]):
			frappe.throw(_("The end date must be on or after the start date."))
		exists = [
			row for row in records(kind) if (not doc or row.name != doc.name)
			and data_of(row)["plan_title"] == values["plan_title"]
		]
		if exists:
			frappe.throw(_("A leave period with this title already exists."))
	if kind == "certificate":
		values["issued_on"] = getdate(values["issued_on"]).isoformat()
		values["training_result"] = training_result(values)


@frappe.whitelist(methods=["POST"])
def save_record(kind: str, values, name: str | None = None):
	if kind not in EDITABLE_RECORDS:
		raise frappe.PermissionError
	doc = record(kind, name) if name else None
	old = data_of(doc) if doc else {}
	if doc:
		_require(kind, "write", doc=doc)
		if kind == "leave" and cint(old.get("docstatus")):
			raise frappe.PermissionError
	inputs = frappe.parse_json(values)
	if not isinstance(inputs, dict):
		raise frappe.ValidationError
	read_only = {
		"certificate": {"certificate_file"},
		"leave": {"source_leave", "amended_from", "color", "plan_status", "department"},
	}.get(kind, set())
	data = {
		k: old.get(k) if k in read_only else inputs.get(k, old.get(k))
		for k in SOURCES[kind][1]
	}
	if kind == "leave":
		data.update(docstatus=0, plan_status=old.get("plan_status") or "Запланирован")
	_require(kind, "write" if doc else "create", doc=doc, values=data)
	_validate(kind, data, doc)
	doc = persist(kind, data, doc)
	return visible_data(kind, doc, include_actions=True)


@frappe.whitelist(methods=["POST"])
def approve_leave(name: str):
	doc = record("leave", name)
	_require("leave", "submit", doc=doc)
	values = data_of(doc)
	if cint(values.get("docstatus")):
		raise frappe.PermissionError
	values.update(docstatus=1, plan_status="Согласован")
	return visible_data("leave", persist("leave", values, doc), include_actions=True)


def training_result(values):
	if not frappe.db.exists("DocType", "Training Result"):
		return None
	parents = frappe.get_all("Training Result Employee", filters={
		"parenttype": "Training Result", "employee": values.get("employee"),
	}, pluck="parent")
	names = frappe.get_all("Training Result", filters={
		"name": ["in", parents], "docstatus": 1, "training_event": values.get("training_event"),
	}, pluck="name")
	return names[0] if len(names) == 1 else None


def _certificate_for_file(file):
	if (not file.is_private or file.attached_to_doctype != "Document" or not file.attached_to_name
			or not _installed("Document")):
		return None
	if frappe.db.get_value("Document", file.attached_to_name, KIND) == "certificate":
		return frappe.get_doc("Document", file.attached_to_name)


def certificate_file_permission(doc, ptype=None, user=None, **kwargs):
	if ptype not in ("read", "select") or not enabled() or not (certificate := _certificate_for_file(doc)):
		return None
	user = user or frappe.session.user
	if not _can_read_certificate_file(doc, certificate, user):
		return False


def _can_read_certificate_file(file, certificate, user):
	if not user or user == "Guest":
		return False
	if user in ("Administrator", file.owner) or allowed("certificate", "read", doc=certificate, user=user):
		return True
	return bool(frappe.share.get_shared(
		"File", user, rights=["read"], filters=[["share_name", "=", file.name]], limit=1,
	))


def _allows_file_read(file):
	check = getattr(permissions, "has_final_permission", None)
	return not check or check("File", "read", file, user=frappe.session.user)


def _requested_certificate_files(file_id):
	request = frappe.request
	if not request or request.method not in ("GET", "HEAD") or not request.path.startswith("/private/files/"):
		return []
	if not enabled() or frappe.session.user == "Guest":
		return []
	filters = {"file_url": request.path, "is_private": 1}
	if file_id:
		if not isinstance(file_id, str):
			return []
		filters["name"] = file_id
	files = [frappe.get_doc("File", name) for name in frappe.get_all("File", filters=filters, pluck="name")]
	return [(file, _certificate_for_file(file)) for file in files]


def guard_certificate_download():
	"""Apply certificate restrictions before Desk serves the private File."""
	file_id = frappe.form_dict.get("fid")
	if not any(certificate for _, certificate in _requested_certificate_files(file_id)):
		return
	from frappe.core.doctype.file.utils import find_file_by_url

	file = find_file_by_url(frappe.request.path, name=file_id)
	certificate = _certificate_for_file(file) if file else None
	if not file or (
		certificate
		and not (_can_read_certificate_file(file, certificate, frappe.session.user) and _allows_file_read(file))
	):
		raise frappe.PermissionError


@frappe.whitelist()
def download_certificate(name: str):
	doc = record("certificate", name)
	_require("certificate", "read", doc=doc)
	file = frappe.db.get_value("File", {
		"attached_to_doctype": "Document", "attached_to_name": doc.name, "is_private": 1,
		"file_url": data_of(doc).get("certificate_file"),
	})
	if not file:
		raise frappe.PermissionError
	file = frappe.get_doc("File", file)
	if not _allows_file_read(file):
		raise frappe.PermissionError
	return _send_certificate_file(file)


def _send_certificate_file(file):
	frappe.local.response.filename = file.file_name
	frappe.local.response.filecontent = file.get_content()
	frappe.local.response.type = "download"
	frappe.local.audit_private_response = True


@frappe.whitelist(methods=["POST"])
def upload_attachment(kind: str, name: str):
	from frappe.utils.file_manager import save_file

	if kind != "certificate":
		raise frappe.PermissionError
	doc = record(kind, name)
	_require(kind, "write", doc=doc)
	upload = frappe.request.files.get("file")
	if upload is None or not upload.filename:
		raise frappe.ValidationError
	limit = 10 * 1024 * 1024
	content = upload.stream.read(limit + 1)
	if not content or len(content) > limit:
		frappe.throw(_("Select a file up to 10 MB."))
	if not upload.filename.lower().endswith(".pdf") or not content.startswith(b"%PDF-"):
		frappe.throw(_("Select a PDF certificate."))
	with writing():
		file = save_file(upload.filename, content, doc.doctype, doc.name, is_private=True, df=PDF)
	values = data_of(doc)
	values["certificate_file"] = file.file_url
	persist(kind, values, doc)
	return visible_data(kind, doc, include_actions=True)


def leave_periods(employees, first, last, *, configured=None):
	if not enabled() or configured not in (None, "", "Event"):
		return None
	config = settings()
	rows = []
	for target in records("leave"):
		values = data_of(target)
		if (values.get("employee") in employees and cint(values.get("docstatus")) != 2
				and getdate(values["from_date"]) <= last and getdate(values["to_date"]) >= first
				and allowed("leave", "read", doc=target, config=config)):
			rows.append(frappe._dict(values, name=target.name))
	return rows


def _leave_employee(application, policy):
	if application.company != policy["company"] or application.leave_type != policy["leave_type"]:
		return None
	person = frappe.db.get_value(
		"Employee", application.employee,
		["company", "employee_name", "department", "user_id", "reports_to"], as_dict=True,
	)
	if person and person.company == application.company and (person.user_id or "").endswith(policy["user_suffix"]):
		return person
	return None


def _leave_owner_and_readers(application, person, policy):
	manager = frappe.db.get_value("Employee", person.reports_to, "user_id") if person.reports_to else None
	readers = {person.user_id}
	parent = person.reports_to
	visited = set()
	for _level in range(policy["levels"]):
		if not parent or parent in visited:
			break
		visited.add(parent)
		lead = frappe.db.get_value("Employee", parent, ["company", "user_id", "reports_to", "status"], as_dict=True)
		if not lead or lead.company != application.company or lead.status != "Active":
			break
		if lead.user_id and frappe.db.exists("Has Role", {
			"parenttype": "User", "parent": lead.user_id, "role": policy["reader_role"],
		}):
			readers.add(lead.user_id)
		parent = lead.reports_to
	return manager or application.leave_approver, readers


def sync_leave_application(application, method=None):
	if leave.profile_for(application.company, leave.profiles()):
		return
	config = settings() or {}
	if not config.get("enabled") or not config.get("leave_sync"):
		return
	kind = "leave"
	plan_rows = [(row, data_of(row)) for row in records(kind)]
	active = [
		(row, values) for row, values in plan_rows
		if values.get("source_leave") == application.name and cint(values.get("docstatus")) == 1
	]
	if method == "before_cancel":
		# Release the native Event backlink as part of the same cancel operation.
		for row, values in active:
			values["docstatus"] = 2
			persist(kind, values, frappe.get_doc("Event", row.name))
		return
	if active or application.docstatus != 1 or application.status != "Approved":
		return
	policy = config["leave_policy"]
	person = _leave_employee(application, policy)
	if not person:
		return
	title = " · ".join((person.employee_name, getdate(application.from_date).strftime("%d.%m.%Y"),
						policy["title_suffix"]))
	if any(values.get("plan_title") == title for _, values in plan_rows):
		title += " · " + application.name
	owner, readers = _leave_owner_and_readers(application, person, policy)
	target = persist(
		kind, dict(
			plan_title=title, employee=application.employee, company=person.company,
			department=person.department, from_date=application.from_date, to_date=application.to_date,
			plan_status="Согласован", source_leave=application.name, color=policy["color"],
			docstatus=1, amended_from=None,
		), owner=owner,
	)
	with writing():
		for user in sorted(readers - {target.owner}):
			share = frappe.get_doc({
				"doctype": "DocShare", "share_doctype": "Event", "share_name": target.name,
				"user": user, "read": 1, "write": 0, "share": 0,
			})
			share.flags.ignore_share_permission = True
			share.insert(ignore_permissions=True)


def portal_search(query, *, source=None, date_from=None, date_to=None, limit=20):
	if not enabled():
		return []
	config = settings()
	hits = []
	if frappe.get_cached_doc("Page", "dinext-org-chart").is_permitted():
		from dinext_common.portal.organization_chart import SETTINGS, directory_source, organization_records

		directory = directory_source(frappe.get_single(SETTINGS)) or "Employee"
		if not source or source == directory:
			for person in organization_records():
				summary = " · ".join(filter(None, (person.title, person.department)))
				score = query.score(person.name, summary)
				if score:
					hits.append(dict(doctype=directory, name=person.key, title=person.name,
									 summary=summary, route=person.route, score=score))
	if not source or source == "Document":
		for doc in records("resource"):
			if not allowed("resource", "read", doc=doc, config=config):
				continue
			row = data_of(doc)
			title = row.get("resource_title") or ""
			summary = strip_html(row.get("summary") or "")
			score = query.score(title, " ".join((summary, row.get("search_terms") or "")))
			if score:
				hits.append(dict(doctype="Document", name=doc.name, title=title, summary=summary,
								 route="/app/document-management-console?document=" + quote(doc.name, safe=""),
								 date=getdate(doc.creation), score=score))
	return sorted(hits, key=lambda hit: hit["score"], reverse=True)[:limit]
