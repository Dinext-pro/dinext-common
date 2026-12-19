"""Opt-in migration for the four local staff sources.

These operations are for bench execute by an administrator. Installation and
ordinary bench migrate do not enable them on an existing site.
"""

import hashlib
import json
from collections import Counter
from itertools import combinations
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import cint
from frappe.utils.response import json_handler

from dinext_common.portal import staff_records as staff

ADMIN = "Administrator"
SEARCH_PROVIDER = staff.API + "portal_search"
RETIRE_KEY = "dinext_standard_staff_records_retired"
SYNC_SCRIPTS = ("Отразить согласованный отпуск в графике", "Снять отменённый отпуск с графика")
REFERENCES = (
	("Comment", "reference_doctype", "reference_name"),
	("Version", "ref_doctype", "docname"),
	("File", "attached_to_doctype", "attached_to_name"),
	("DocShare", "share_doctype", "share_name"),
	("ToDo", "reference_type", "reference_name"),
	("View Log", "reference_doctype", "reference_name"),
	("Activity Log", "reference_doctype", "reference_name"),
	("Activity Log", "timeline_doctype", "timeline_name"),
	("Notification Log", "document_type", "document_name"),
	("Communication", "reference_doctype", "reference_name"),
	("Communication Link", "link_doctype", "link_name"),
	("Document Follow", "ref_doctype", "ref_docname"),
	("Dynamic Link", "link_doctype", "link_name"),
)
CHECK_ACTIONS = ("read", "write", "delete", "print", "report", "share", "submit", "cancel", "email")
FIELD_TYPES = {staff.KIND: "Data", staff.SOURCE: "Data", staff.DATA: "Long Text"}


def _admin():
	if frappe.session.user != ADMIN:
		raise frappe.PermissionError


def _require(condition, message):
	if not condition:
		raise frappe.ValidationError(message)


def _digest(values):
	data = json.dumps(values, default=json_handler, sort_keys=True)
	return hashlib.sha256(data.encode()).hexdigest()


def _target_key(kind, name):
	return "staff-" + _digest([kind, name])[:24]


def _lookup_resource(values):
	documents = parse_qs(urlsplit(values.get("source_url") or "").query).get("document", [])
	_require(len(documents) == 1, "A portal resource lacks an unambiguous DMS document link")
	doc = frappe.db.get_value("Document", documents[0],
							  ["name", "custom_company", "is_deleted", "custom_effective_revision"], as_dict=True)
	_require(doc and doc.custom_company == values["company"] and not doc.is_deleted
			 and doc.custom_effective_revision, "A portal resource requires an effective document in its company")
	return doc.name


def _data(kind, row, *, validate=True):
	values = {field: row.get(field) for field in staff.SOURCES[kind][2]}
	if kind == "leave":
		values["docstatus"] = cint(row.docstatus)
		if validate and row.source_leave:
			source = frappe.db.get_value("Leave Application", row.source_leave,
										 ["employee", "company", "from_date", "to_date", "docstatus", "status"])
			if row.docstatus == 1:
				_require(source and tuple(row.get(k) for k in ("employee", "company", "from_date", "to_date"))
						 == tuple(source[:4]) and tuple(source[4:]) == (1, "Approved"),
						 "A confirmed leave schedule row differs from its approved application")
	if kind == "certificate":
		values["training_result"] = staff.training_result(values)
	return values


def _references(source, name):
	for doctype, dt, dn in REFERENCES:
		if frappe.db.table_exists(doctype) and frappe.db.has_column(doctype, dt) and frappe.db.has_column(doctype, dn):
			rows = frappe.get_all(doctype, filters={dt: source, dn: name}, pluck="name", order_by="name")
			yield doctype, dt, dn, rows


def _resource_history(source, name):
	return {
		doctype: frappe.get_all(doctype, filters={dt: source, dn: name}, fields=["*"], order_by="name")
		for doctype, dt, dn, _ in _references(source, name) if doctype in ("Version", "Comment")
	}


def _hash_file(name):
	doc = frappe.get_doc("File", name)
	return hashlib.sha256(doc.get_content()).hexdigest()


def _snapshot():
	entries = []
	targets = set()
	for kind, (source, target, fields) in staff.SOURCES.items():
		_require(frappe.db.get_value("DocType", source, "custom") == 1,
				 f"Expected a local definition for {source}")
		schema = frappe.get_meta(source, cached=False)
		_require({f.fieldname for f in schema.fields if f.fieldtype not in (
			"Section Break", "Column Break", "Tab Break", "HTML", "Button",
		)} == set(fields), f"Unmapped fields in {source}")
		for row in frappe.get_all(source, fields=["*"], order_by="name asc"):
			values = _data(kind, row)
			if kind == "resource":
				values["history"] = _resource_history(source, row.name)
			name = _lookup_resource(values) if kind == "resource" else _target_key(kind, row.name)
			_require((target, name) not in targets, "Two source records target the same record")
			targets.add((target, name))
			refs = [(dt, dt_field, dn_field, names) for dt, dt_field, dn_field, names in
					_references(source, row.name) if names]
			files = {file: _hash_file(file) for dt, _, _, names in refs if dt == "File" for file in names}
			if kind == "certificate" and values.get("certificate_file"):
				matching = frappe.db.count("File", {
					"attached_to_doctype": source, "attached_to_name": row.name,
					"file_url": values["certificate_file"], "is_private": 1,
				})
				_require(matching == 1, "A private training certificate file is missing or ambiguous")
			if kind == "resource":
				_require(not any(ref[0] in ("File", "DocShare") for ref in refs),
						 "DMS cannot accept the legacy resource's direct file or share")
			entries.append(dict(kind=kind, source=source, target=target, name=name, row=row,
								values=values, refs=refs, files=files))
	_require(entries, "The four source types have no records")
	return entries


def _summary(entries):
	return {
		"rows": dict(Counter(e["source"] for e in entries)),
		"references": dict(Counter(ref[0] for e in entries for ref in e["refs"] for _ in ref[3])),
		"snapshot": _digest(entries),
	}


def preview():
	"""Read-only inventory. Returns counts and a fingerprint without record contents."""
	_admin()
	entries = _snapshot()
	result = _summary(entries)
	result["leave_recipient_models"] = _recipient_models(entries)
	result["leave_sync_fingerprint"] = _sync_fingerprint()
	return result


def _sync_fingerprint():
	scripts = frappe.get_all("Server Script", filters={"name": ["in", list(SYNC_SCRIPTS)], "disabled": 0},
							 fields=["name", "doctype_event", "script"], order_by="name")
	return _digest(scripts) if scripts else None


def _recipient_models(entries):
	"""Find configurations that match every existing linked period's read shares."""
	fields = staff.LEAVE_RECIPIENT_FIELDS
	candidates = [choice for size in range(len(fields) + 1) for choice in combinations(fields, size)]
	for entry in entries:
		if entry["kind"] != "leave" or entry["row"].docstatus != 1 or not entry["row"].source_leave:
			continue
		app = frappe.get_doc("Leave Application", entry["row"].source_leave)
		shares = frappe.get_all("DocShare", filters={
			"share_doctype": entry["source"], "share_name": entry["row"].name, "read": 1,
		}, fields=["user", "everyone"])
		if any(row.everyone for row in shares):
			return []
		expected = {row.user for row in shares}
		candidates = [choice for choice in candidates if staff.leave_recipients(app, choice) == expected]
	return [list(choice) for choice in candidates]


def _reviewed_recipient_sources(models, supplied):
	if supplied is None:
		_require(len(models) == 1, "Identify the recipient fields in the active leave sync scripts")
		supplied = models[0]
	_require(isinstance(supplied, (list, tuple)) and all(key in staff.LEAVE_RECIPIENT_FIELDS for key in supplied),
			 "Unsupported field in the leave sync recipient policy")
	return [field for field in staff.LEAVE_RECIPIENT_FIELDS if field in supplied]


def install_fields():
	"""Install scoped metadata on the standard types before the data transaction."""
	_admin()
	fields = {}
	for target in ("Contact", "Document", "Event"):
		fields[target] = [
			dict(fieldname=field, label=label, fieldtype=FIELD_TYPES[field], hidden=1,
				 read_only=1, no_copy=1, print_hide=1, report_hide=1, permlevel=8)
			for field, label in ((staff.KIND, "Staff Record Type"), (staff.SOURCE, "Staff Source Record"),
								  (staff.DATA, "Staff Portal Fields"))
		]
	fields["Document"].append(dict(fieldname=staff.PDF, label="Staff Certificate PDF", fieldtype="Attach",
								   hidden=1, read_only=1, no_copy=1, print_hide=1, report_hide=1, permlevel=8))
	for doctype, definitions in fields.items():
		_require(frappe.db.get_value("DocType", doctype, "custom") == 0, f"Expected standard {doctype}")
		for field in definitions:
			meta = frappe.get_meta(doctype).get_field(field["fieldname"])
			_require(not meta or (meta.fieldtype == field["fieldtype"] and meta.permlevel == 8),
					 "Existing portal metadata conflicts with the migration")
	create_custom_fields(fields, update=False)
	return sorted(fields)


def _settings():
	return {
		"enabled": True,
		"roles": {
			kind: [
				{key: p.get(key) for key in ("role", "if_owner", *staff.PERMISSIONS)}
				for p in frappe.get_meta(source, cached=False).permissions if not cint(p.permlevel)
			]
			for kind, (source, _, _) in staff.SOURCES.items()
		},
	}


def _users():
	return ["Administrator", *frappe.get_all("User", filters={
		"enabled": 1, "name": ["not in", ["Administrator", "Guest"]],
	}, pluck="name"), "Guest"]


def _rights_before(entries, users=None):
	baseline = {}
	documents = [frappe.get_doc(entry["source"], entry["row"].name) for entry in entries]
	try:
		for user in users if users is not None else _users():
			frappe.set_user(user)
			rows = {}
			for entry, doc in zip(entries, documents, strict=True):
				rights = {action: bool(doc.has_permission(action, user=user)) for action in CHECK_ACTIONS}
				if entry["kind"] == "leave" and doc.docstatus:
					rights["write"] = False
				rows[(entry["source"], doc.name)] = rights
			baseline[user] = rows
	finally:
		frappe.set_user(ADMIN)
	return baseline


def _check_rights(entries, baseline, config):
	differences = Counter()
	for user, rows in baseline.items():
		for entry in entries:
			kind = entry["kind"]
			target = frappe.get_doc(entry["target"], entry["name"])
			data = staff.data_of(target)
			expected = rows[(entry["source"], entry["row"].name)]
			for action, value in expected.items():
				after = staff.allowed(kind, action, doc=target, user=user, config=config)
				if kind == "leave" and action == "write" and cint(data.get("docstatus")):
					after = False
				if after != value:
					differences[f"{kind}.{action}"] += 1
	_require(not differences, f"Effective record permissions differ: {dict(differences)}")


def audit_permissions(limit=None):
	"""Validate the new record policy against the still-present legacy data."""
	_admin()
	entries = _snapshot()
	config = _settings()
	users = None
	if limit:
		# A small diagnostic can cover owners and recipients on a development
		# site with many demo accounts. The cutover always compares every user.
		relevant = set(_users())
		owners = {entry["row"].owner for entry in entries}
		source_names = [source for source, _, __ in staff.SOURCES.values()]
		recipients = set(frappe.get_all("DocShare",
									   filters={"share_doctype": ["in", source_names]}, pluck="user"))
		users = ["Administrator", *sorted((owners | recipients) & relevant - {"Administrator", "Guest"})[
			: max(0, cint(limit) - 2)], "Guest"]
	baseline = _rights_before(entries, users)
	differences = Counter()
	for user, rows in baseline.items():
		for entry in entries:
			source = entry["source"]
			row = entry["row"]
			kind = entry["kind"]
			target = frappe._dict(
				name=entry["name"], owner=row.owner, **{staff.DATA: frappe.as_json(entry["values"])}
			)
			for action, expected in rows[(source, row.name)].items():
				after = staff.allowed(kind, action, doc=target, user=user, config=config,
									  share_reference=(source, row.name))
				if kind == "leave" and action == "write" and row.docstatus:
					after = False
				if after != expected:
					differences[f"{kind}.{action}"] += 1
	return {"users": len(baseline), "records": len(entries), "differences": dict(differences)}


def _move_references(entry, target):
	for doctype, dt, dn, names in entry["refs"]:
		if entry["kind"] == "resource" and doctype in ("Version", "Comment"):
			# Resource history must remain under staff portal permissions. Its
			# underlying legal document can have a different audience.
			continue
		values = {dt: target.doctype, dn: target.name}
		if doctype == "File":
			field = "image" if entry["kind"] == "directory" else staff.PDF
			values["attached_to_field"] = field
		for name in names:
			frappe.db.set_value(doctype, name, values, update_modified=False)
			if doctype == "DocShare":
				frappe.clear_document_cache("DocShare", name)
			if doctype == "File":
				_require(_hash_file(name) == entry["files"][name], "An attachment changed during transfer")


def _migrate_entry(entry):
	row, kind, target_type = entry["row"], entry["kind"], entry["target"]
	doc = None
	if frappe.db.exists(target_type, entry["name"]):
		doc = frappe.get_doc(target_type, entry["name"])
		_require((kind == "resource" and not doc.get(staff.KIND)) or
				 (staff.marked(doc) == kind and doc.get(staff.SOURCE) == row.name),
				 "A destination record is already occupied")
	target = staff.persist(kind, entry["values"], doc,
						   source_name=row.name, name=entry["name"], owner=row.owner)
	if kind != "resource":
		frappe.db.set_value(target.doctype, target.name,
							{key: row[key] for key in ("owner", "creation", "modified", "modified_by")},
							update_modified=False)
	_move_references(entry, target)
	_require(_digest(staff.data_of(frappe.get_doc(target.doctype, target.name))) == _digest(entry["values"]),
			 "A migrated record differs from its source")


def _catalog_settings():
	from dinext_common.portal import search_settings

	config = search_settings.settings()
	if config:
		search_settings.populate(config)
		for row in config.providers:
			if row.provider_id == SEARCH_PROVIDER:
				row.enabled = 1
		config.save(ignore_permissions=True)

	for entry in frappe.get_all("Global Search DocType", filters={
		"document_type": ["in", [source for source, _, __ in staff.SOURCES.values()]],
	}, pluck="name"):
		frappe.delete_doc("Global Search DocType", entry, ignore_permissions=True)


def _portal_references():
	from dinext_common.portal import staff_records

	for source, target, _ in staff.SOURCES.values():
		rules = frappe.get_all("Workspace Shortcut", filters={"type": "DocType", "link_to": source})
		kind = next(key for key, pair in staff.SOURCES.items() if pair[0] == source)
		for row in rules:
			frappe.db.set_value("Workspace Shortcut", row.name, {
				"type": "URL", "link_to": None, "url": staff_records.path(kind), "doc_view": None,
			})
	for calendar in frappe.get_all("Calendar View", filters={
		"reference_doctype": staff.SOURCES["leave"][0],
	}, pluck="name"):
		frappe.db.set_value("Calendar View", calendar, {
			"reference_doctype": "Event", "subject_field": "subject",
			"start_date_field": "starts_on", "end_date_field": "ends_on", "all_day": 1,
		})
	if frappe.db.exists("DocType", "Dinext Dashboard Layout"):
		for row in frappe.get_all("Dinext Dashboard Layout", fields=["name", "definition"]):
			definition = frappe.parse_json(row.definition)
			before = _digest(definition)
			_retarget_dashboard(definition)
			if _digest(definition) != before:
				frappe.db.set_value("Dinext Dashboard Layout", row.name, "definition", frappe.as_json(definition))
	for name in SYNC_SCRIPTS:
		if frappe.db.exists("Server Script", name):
			frappe.db.set_value("Server Script", name, "disabled", 1)


def _retarget_dashboard(definition):
	if isinstance(definition, list):
		for row in definition:
			_retarget_dashboard(row)
	elif isinstance(definition, dict):
		for kind, (source, _, __) in staff.SOURCES.items():
			if definition.get("target_type") == "DocType" and definition.get("target") == source:
				view = str(definition.get("view") or "").lower()
				destination = view if view in ("new", "calendar", "gantt") else None
				definition.update(target_type="URL", target=staff.path(kind, view=destination))
				definition.pop("view", None)
		if definition.get("plan_source") == "Staff Leave Plan":
			definition["plan_source"] = "Event"
		if isinstance(definition.get("options"), str) and definition["options"].lstrip().startswith("{"):
			try:
				options = frappe.parse_json(definition["options"])
			except ValueError:
				options = {}
			before = _digest(options)
			_retarget_dashboard(options)
			if _digest(options) != before:
				definition["options"] = frappe.as_json(options)
		for value in definition.values():
			_retarget_dashboard(value)


def cutover(snapshot: str, leave_recipient_sources=None, verified_leave_sync_fingerprint=None):
	"""Transfer and verify while Bank is closed to writes. Does not retire sources."""
	_admin()
	with frappe.cache.lock("dinext_standard_staff_cutover", timeout=1800):
		if staff.enabled():
			config = staff.settings()
			_require(config.get("snapshot") == snapshot, "A different transfer is already enabled")
			return config["result"]
		entries = _snapshot()
		summary = _summary(entries)
		_require(snapshot == summary["snapshot"], "The source changed after the read-only inventory")
		for _, target, _ in staff.SOURCES.values():
			_require(staff._installed(target), f"Install the standard metadata for {target} first")
		config = _settings()
		fingerprint = _sync_fingerprint()
		config["leave_sync"] = bool(fingerprint)
		if config["leave_sync"]:
			_require(fingerprint == verified_leave_sync_fingerprint, "Verify the current legacy leave sync scripts")
			config["leave_recipient_sources"] = _reviewed_recipient_sources(
				_recipient_models(entries), leave_recipient_sources
			)
		permissions = _rights_before(entries)
		for entry in entries:
			_migrate_entry(entry)
		for name in frappe.get_all("User Permission", filters={
			"applicable_for": "Staff Leave Plan", "allow": "Employee",
		}, pluck="name"):
			frappe.db.set_value("User Permission", name, "applicable_for", "Event", update_modified=False)
		for user in permissions:
			frappe.cache.hdel("user_permissions", user)
		_check_rights(entries, permissions, config)
		_catalog_settings()
		_portal_references()
		config.update(snapshot=snapshot, result=summary,
					  counts=summary["rows"], logs_verified=True)
		frappe.db.set_global(staff.DEFAULT_KEY, frappe.as_json(config))
		return summary


def retire(snapshot: str):
	"""Remove only the four fully migrated source types after verified acceptance."""
	_admin()
	config = staff.settings() or {}
	_require(config.get("enabled") and config.get("logs_verified") and config.get("snapshot") == snapshot,
			 "The verified cutover snapshot is required")
	with frappe.cache.lock("dinext_standard_staff_cutover", timeout=1800):
		for kind, (source, _, fields) in staff.SOURCES.items():
			if frappe.db.exists("DocType", source):
				_require(frappe.db.get_value("DocType", source, "custom") == 1, f"Unexpected definition for {source}")
				_require(frappe.db.count(source) == config["counts"][source], "The source changed after migration")
				for row in frappe.get_all(source, fields=["*"]):
					target = staff.record(kind, row.name)
					values = _data(kind, row)
					if kind == "resource":
						values["history"] = _resource_history(source, row.name)
					_require(target.get(staff.SOURCE) == row.name and
							 _digest(staff.data_of(target)) == _digest(values),
							 "A source row has no identical replacement")
					_require(not any(names for dt, __, ___, names in _references(source, row.name)
									 if not (kind == "resource" and dt in ("Version", "Comment"))),
							 "A source row still has dependent records")
			elif not frappe.db.table_exists(source):
				continue
		for source, _, __ in staff.SOURCES.values():
			for script in frappe.get_all("Client Script", filters={"dt": source}, pluck="name"):
				frappe.delete_doc("Client Script", script, delete_permanently=True)
			for setter in frappe.get_all("Property Setter", filters={"doc_type": source}, pluck="name"):
				frappe.delete_doc("Property Setter", setter, delete_permanently=True)
			if frappe.db.exists("DocType", source):
				frappe.delete_doc("DocType", source, delete_permanently=True)
		resource = staff.SOURCES["resource"][0]
		frappe.db.delete("Version", {"ref_doctype": resource})
		frappe.db.delete("Comment", {"reference_doctype": resource})
		for name in SYNC_SCRIPTS:
			if frappe.db.exists("Server Script", name):
				frappe.delete_doc("Server Script", name, delete_permanently=True)
		# This is deliberately an allow-list, since trimming all orphan tables
		# would touch other apps and previous work on the same site.
		for source, _, __ in staff.SOURCES.values():
			if frappe.db.table_exists(source):
				frappe.db.sql("DROP TABLE " + chr(96) + "tab" + source + chr(96))
		frappe.db.set_global(RETIRE_KEY, snapshot)
	return {"retired": list(config["counts"])}
