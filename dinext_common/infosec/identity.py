"""Resolve site-local audit identities from confirmed Frappe records."""

import hashlib
import hmac
import json
from contextlib import nullcontext
from datetime import datetime
from uuid import uuid4

import frappe
from frappe.database.database import savepoint

REGISTRY = "Audit Entity Identity"
_LOGIN_KINDS = {"session.login", "session.second_factor"}
_PHYSICAL_OUTPUT = {"output.printed", "output.written"}
_NON_ACCOUNTS = {"Guest": "anonymous", "System": "system"}
_TARGET_KINDS = {"DocType": "doctype", "Report": "report", "Page": "page"}
_IDENTITY_FIELDS = ("name", "creation")
_DOCTYPE_FIELDS = (*_IDENTITY_FIELDS, "issingle", "is_virtual")


def _selector(value):
	return isinstance(value, str) and 0 < len(value) <= 140 and value.isprintable()


def _timestamp(value):
	try:
		return datetime.fromisoformat(str(value)).isoformat(timespec="microseconds")
	except ValueError:
		return None


def _key(namespace, name, creation):
	identity = [namespace, name]
	# Frappe skips normal deletion hooks for DocType definitions.
	if namespace == "DocType":
		if not (created := _timestamp(creation)):
			return None
		identity.append(created)
	encoded = json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode()
	return hashlib.sha256(encoded).hexdigest()


def _row(doctype, name, *, fields=_IDENTITY_FIELDS, lock=False, wait=False):
	if not _selector(name):
		return None
	return frappe.db.get_value(
		doctype, {"name": name}, list(fields), as_dict=True, for_update=lock, wait=not lock or wait, order_by=None,
	)


def _mapping(key, *, lock=False):
	if key:
		return frappe.db.get_value(REGISTRY, key, "entity_id", for_update=lock, wait=not lock)
	return None


def _rekey(old_key, new_key):
	if old_key and new_key and old_key != new_key:
		frappe.db.set_value(REGISTRY, old_key, "name", new_key, update_modified=False)


def _register(key):
	if not key:
		return None
	frappe.get_doc({"doctype": REGISTRY, "name": key, "entity_id": str(uuid4())}).db_insert(
		ignore_if_duplicate=True
	)
	return _mapping(key, lock=True)


def _live_mapping(key, doctype, row):
	registry = frappe.qb.DocType(REGISTRY)
	native = frappe.qb.DocType(doctype)
	identifiers = (
		frappe.qb.from_(registry).from_(native)
		.select(registry.entity_id)
		.where((registry.name == key) & (native.name == row.name) & (native.creation == row.creation))
		.limit(1)
		.run(pluck=True)
	)
	return identifiers[0] if identifiers else None


def _resolve(namespace, doctype, row):
	if not row or not (created := _timestamp(row.creation)):
		return None
	key = _key(namespace, row.name, row.creation)
	if identifier := _live_mapping(key, doctype, row):
		return identifier
	# Lock the native row before first allocation so rename and deletion see the mapping.
	with savepoint():
		if locked := _row(doctype, row.name, lock=True):
			if row.name == locked.name and created == _timestamp(locked.creation):
				return _register(key)
	return None


def _namespace(doctype, definition=None, *, allocate=True):
	if doctype == "DocType":
		return "DocType"
	definition = definition or _row("DocType", doctype, fields=_DOCTYPE_FIELDS)
	if not definition or definition.issingle or definition.is_virtual:
		return None
	if allocate:
		return _resolve("DocType", "DocType", definition)
	return _mapping(_key("DocType", definition.name, definition.creation))


def _document_id(doctype, name, *, creation=None, existed_at=None, definition=None):
	if not _selector(name):
		return None
	definition = definition or _row("DocType", doctype, fields=_DOCTYPE_FIELDS)
	if not definition or definition.issingle or definition.is_virtual or definition.name == REGISTRY:
		return None
	row = _row(definition.name, name)
	if not row or (creation is not None and _timestamp(creation) != _timestamp(row.creation)):
		return None
	if existed_at and ((created := _timestamp(row.creation)) is None or created > existed_at):
		return None
	if namespace := _namespace(definition.name, definition):
		return _resolve(namespace, definition.name, row)
	return None


def _registry_installed():
	return frappe.db.exists("DocType", REGISTRY, cache=True) and frappe.db.table_exists(REGISTRY)


def _use_registry(resolve, *, independent=False):
	if not getattr(frappe.local, "db", None):
		return None
	from dinext_common.infosec.journal import independent_transaction

	try:
		with independent_transaction() if independent else nullcontext():
			with savepoint():
				if _registry_installed():
					return resolve()
	except Exception:
		pass
	return None


def document_reference(doctype, name, *, independent=False):
	"""Resolve the ID of an existing document without exposing its native name."""
	return _use_registry(lambda: _document_id(doctype, name), independent=independent)


def _native_key(doc, *, name=None, allocate=False):
	if doc.doctype == REGISTRY or not _selector(doc.name):
		return None
	if namespace := _namespace(doc.doctype, allocate=allocate):
		return _key(namespace, name or doc.name, getattr(doc, "creation", None))
	return None


def before_rename(doc, method, old, new, merge=False):
	if merge or doc.name == old:
		return
	names = getattr(frappe.local, "infosec_native_rename_names", None)
	if names is None:
		names = frappe.local.infosec_native_rename_names = {}
	names[doc.doctype, old] = doc.name


def after_rename(doc, method, old, new, merge=False):
	if merge or doc.doctype == REGISTRY or not _registry_installed():
		return
	names = getattr(frappe.local, "infosec_native_rename_names", None) or {}
	old = names.get((doc.doctype, old), old)
	old_key = _native_key(doc, name=old)
	if _mapping(old_key):
		_rekey(old_key, _native_key(doc))


def prepare_definition_import(doc, method=None):
	if not frappe.flags.in_import or not _registry_installed():
		return
	imports = getattr(frappe.local, "infosec_definition_imports", None)
	if imports is None:
		imports = frappe.local.infosec_definition_imports = {}
	name = doc.name
	marker = imports[name] = frappe._dict(document=doc, db=frappe.local.db, previous_key=None)

	def discard():
		if imports.get(name) is marker:
			imports.pop(name)

	frappe.db.after_commit.add(discard)
	frappe.db.after_rollback.add(discard)


def remember_definition_reload(doc, method=None):
	imports = getattr(frappe.local, "infosec_definition_imports", None) or {}
	marker = imports.get(doc.name)
	if marker and marker.db is frappe.local.db:
		# Serialize the native reload with any first allocation for the definition.
		if row := _row("DocType", doc.name, lock=True, wait=True):
			marker.previous_key = _key("DocType", row.name, row.creation)


def finish_definition_reload(doc, method=None):
	imports = getattr(frappe.local, "infosec_definition_imports", None) or {}
	marker = imports.get(doc.name)
	if marker and marker.document is doc and marker.db is frappe.local.db:
		imports.pop(doc.name)
		if marker.previous_key and (row := _row("DocType", doc.name)):
			_rekey(marker.previous_key, _key("DocType", row.name, row.creation))


def deleted_target_context(doc):
	"""Identify the native document passed to an after_delete handler."""

	def resolve():
		key = _native_key(doc, allocate=True)
		return _mapping(key) or _register(key)

	identifier = _use_registry(resolve)
	return {"target_id": identifier} if identifier else {}


def after_delete(doc, method=None):
	if doc.doctype != REGISTRY and _registry_installed():
		if (key := _native_key(doc)) and _mapping(key):
			frappe.db.delete(REGISTRY, {"name": key})


def _account_type(name):
	from dinext_common.infosec.settings import SETTINGS

	with savepoint():
		if frappe.db.exists("Information Security Source", {
			"parent": SETTINGS, "parenttype": SETTINGS, "parentfield": "sources", "principal": name,
		}):
			return "service"
	return "user"


def _external_claim(source, actor):
	config = getattr(frappe.local, "conf", None) or {}
	key = config.get("encryption_key") or config.get("db_password")
	if key and _selector(actor):
		value = json.dumps(["audit_external_claim", source, actor], ensure_ascii=False, separators=(",", ":"))
		return hmac.new(str(key).encode(), value.encode(), hashlib.sha256).hexdigest()
	return None


def _enrich_target(result, kind, target_kind, doctype, name, creation):
	if target_kind == "other":
		return
	if target_kind == "doctype":
		defined_name = name if doctype == "DocType" and kind != "object.access" else doctype
		identifier = _resolve("DocType", "DocType", _row("DocType", defined_name or doctype))
	elif target_kind in {"report", "page"}:
		table = "Report" if target_kind == "report" else "Page"
		identifier = _document_id(table, name or doctype)
	else:
		definition = _row("DocType", doctype, fields=_DOCTYPE_FIELDS)
		if definition and definition.issingle:
			result["target_kind"] = "doctype"
			identifier = _resolve("DocType", "DocType", definition)
		else:
			identifier = _document_id(doctype, name, creation=creation, definition=definition) if definition else None
	if identifier:
		result["target_id"] = identifier


def event_context(
	kind, outcome, *, actor, target_type, target_name, source, target_kind=None, target_creation=None,
	independent=False,
):
	"""Build the verified subset of the v2 investigation context."""
	session = getattr(frappe.local, "session", None)
	session_user = getattr(session, "user", None)
	session_data = getattr(session, "data", None) or {}
	impersonator = getattr(frappe.local, "infosec_impersonator", None)
	native_impersonator = session_data.get("impersonated_by")
	external = isinstance(source, str) and source.startswith("external.")
	login = not external and kind in _LOGIN_KINDS
	if not login:
		impersonator = impersonator or native_impersonator
	physical = external and kind in _PHYSICAL_OUTPUT
	claimed_actor = actor
	actor = actor if actor is not None else session_user or "System"
	effective = session_user if external or (impersonator and not login) else actor
	if source == "maintenance":
		effective = "System"
	elif login and outcome not in {"pending", "success"}:
		effective = "Guest"
	result = {}
	if external and not physical:
		result["subject_type"] = "external_claim"
		if claim := _external_claim(source, claimed_actor):
			result["subject_id"] = claim
	elif not external:
		result["subject_type"] = _NON_ACCOUNTS.get(effective, "unknown") if _selector(effective) else "unknown"

	if not external and (target_kind or _selector(target_type)):
		target_kind = target_kind or _TARGET_KINDS.get(target_type, "document" if target_name else "other")
		result["target_kind"] = target_kind
	verified = _selector(effective) and effective not in _NON_ACCOUNTS
	if login:
		target_name = effective if verified else None
	confirmed_target = not external and target_kind and target_kind != "other" and (
		outcome == "success" or (login and outcome == "pending" and verified)
	)
	if kind == "object.access" and target_kind == "document" and target_creation is None:
		confirmed_target = False

	def enrich():
		fields = {}
		account_id = _document_id("User", effective) if verified else None
		if account_id:
			if external:
				fields["reporter_id"] = account_id
			else:
				fields.update(subject_type=_account_type(effective), subject_id=account_id)
			if not physical:
				fields["effective_user_id"] = account_id
				initiator_id = account_id
				if impersonator and impersonator != effective:
					issued = _timestamp(session_data.get("creation")) if impersonator == native_impersonator else None
					initiator_id = _document_id("User", impersonator, existed_at=issued)
				if initiator_id:
					fields["initiator_id"] = initiator_id
		if confirmed_target:
			if target_type == "User" and target_name == effective and account_id and target_creation is None:
				fields["target_id"] = account_id
			else:
				with savepoint():
					_enrich_target(fields, kind, target_kind, target_type, target_name, target_creation)
		return fields

	if verified or confirmed_target:
		result.update(_use_registry(enrich, independent=independent) or {})
	return result
