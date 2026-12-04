"""Enforce separation of duties when native role assignments are written."""

import frappe
from frappe import _
from frappe.core.doctype.role_profile.role_profile import RoleProfile
from frappe.integrations.doctype.ldap_settings.ldap_settings import LDAPSettings
from frappe.permissions import AUTOMATIC_ROLES

from dinext_common.infosec.settings import SETTINGS

TABLE = "Information Security Role Conflict"
_PARENT = {"parent": SETTINGS, "parenttype": SETTINGS, "parentfield": "incompatible_roles"}
_ROLE_PARENTS = {"User": "roles", "Role Profile": "roles"}
_LOCK_NAME = "role-assignment"


def ensure_membership_lock():
	from dinext_common.infosec.journal import STATE, insert_row

	insert_row(STATE, _LOCK_NAME, {}, once=True)


def _shared_read(sql, values):
	return frappe.db.multisql({
		"mariadb": sql + " LOCK IN SHARE MODE",
		"postgres": sql.replace("`", '"') + " FOR SHARE",
	}, values)


def lock_membership(*, policy=False):
	from dinext_common.infosec.journal import STATE

	if not frappe.db.table_exists(TABLE) or not frappe.db.table_exists(STATE):
		return
	# Account writers can proceed together. A policy change takes the exclusive
	# lock and checks committed assignments before publishing the rule.
	if policy:
		exists = frappe.db.get_value(STATE, _LOCK_NAME, "name", for_update=True, order_by=None)
	else:
		exists = _shared_read("SELECT name FROM `tabAudit Journal State` WHERE name = %s", (_LOCK_NAME,))
	if not exists:
		ensure_membership_lock()


def active_pairs():
	# Use a current read after taking the lock, also on REPEATABLE READ sites.
	if not frappe.db.table_exists(TABLE):
		return ()
	return tuple(_shared_read(
		"SELECT first_role, second_role FROM `tabInformation Security Role Conflict`"
		" WHERE parent = %s AND parenttype = %s AND parentfield = %s",
		tuple(_PARENT.values()),
	))


def normalized_pairs(pairs):
	result = set()
	for first, second in pairs:
		if (
			not first or not second or first == second
			or first in AUTOMATIC_ROLES or second in AUTOMATIC_ROLES
		):
			frappe.throw(_("Select two different assignable roles."))
		pair = tuple(sorted((first, second)))
		if pair in result:
			frappe.throw(_("The incompatible role pair is already configured."))
		result.add(pair)
	return tuple(sorted(result))


def _conflict(roles, pairs):
	return next(((first, second) for first, second in pairs if first in roles and second in roles), None)


def _assigned_roles(doc):
	return {row.role for row in (doc.get("roles") or ()) if row.role}


def _effective_roles(doc, pairs):
	assigned = _assigned_roles(doc)
	if doc.doctype != "User" or not getattr(doc, "meta", None):
		return assigned
	fields = {field.fieldname for field in doc.meta.get_table_fields() if field.options == "Has Role"}
	for field in fields - {"roles"}:
		assigned.update(row.role for row in (doc.get(field) or ()) if row.role)
	if not doc.is_new():
		# Frappe also reads any retained Has Role rows for a removed custom table.
		assigned.update(frappe.db.get_values("Has Role", {
			"parenttype": "User", "parent": doc.name, "parentfield": ["not in", sorted(fields | {"roles"})],
			"role": ["in", sorted({role for pair in pairs for role in pair})],
		}, "role", for_update=True, pluck=True, order_by=None))
	return assigned


def _fail(pair, name):
	frappe.throw(_("Roles {0} and {1} cannot be assigned together for {2}.").format(*pair, name))


def validate_policy(doc):
	if len(doc.incompatible_roles) > 64:
		frappe.throw(_("Too many audit configuration rows."))
	for row in doc.incompatible_roles:
		for field in ("first_role", "second_role"):
			canonical = frappe.db.get_value("Role", row.get(field), "name", order_by=None) if row.get(field) else None
			if not canonical:
				frappe.throw(_("Select two different assignable roles."))
			row.set(field, canonical)
	pairs = normalized_pairs((row.first_role, row.second_role) for row in doc.incompatible_roles)
	if not pairs or set(pairs) <= {tuple(sorted(pair)) for pair in active_pairs()}:
		return

	roles = {role for pair in pairs for role in pair}
	memberships = frappe.db.get_values("Has Role", {
		"parenttype": ["in", list(_ROLE_PARENTS)], "role": ["in", sorted(roles)],
	}, ["parenttype", "parent", "parentfield", "role"], for_update=True, order_by=None)
	assigned = {}
	for parenttype, name, field, role in memberships:
		if (parenttype == "User" and name not in frappe.STANDARD_USERS) or (
			parenttype == "Role Profile" and field == "roles"
		):
			assigned.setdefault((parenttype, name), set()).add(role)
	for (_, name), roles in sorted(assigned.items()):
		if pair := _conflict(roles, pairs):
			_fail(pair, name)


def _observe_denial(doc, pair):
	from dinext_common.infosec.admin_events import _record

	_record("identity.role", doc.doctype, doc.name, "assign", outcome="denied", mechanism="role_conflict",
		context={"result_code": "permission_denied"}, force=True,
		changes=[{"field": "roles", "before": None, "after": list(pair)}])


def validate_membership(doc, method=None):
	if doc.doctype == "User" and doc.name in frappe.STANDARD_USERS:
		return
	pairs = active_pairs()
	if pairs and (pair := _conflict(_effective_roles(doc, pairs), pairs)):
		_observe_denial(doc, pair)
		_fail(pair, doc.name)


def validate_child_membership(doc, method=None):
	if not doc.parent or (doc.parenttype != "User" and doc.parentfield != _ROLE_PARENTS.get(doc.parenttype)):
		return
	if doc.parenttype == "User" and doc.parent in frappe.STANDARD_USERS:
		return
	lock_membership()
	pairs = active_pairs()
	if not pairs:
		return
	frappe.db.get_value(doc.parenttype, doc.parent, "name", for_update=True, order_by=None)
	filters = {
		"parent": doc.parent, "parenttype": doc.parenttype,
		"name": ["!=", doc.name or ""],
	}
	if doc.parenttype != "User":
		filters["parentfield"] = doc.parentfield
	roles = set(frappe.db.get_values("Has Role", filters, "role", for_update=True, pluck=True, order_by=None))
	if pair := _conflict(roles | {doc.role}, pairs):
		parent = frappe._dict(doctype=doc.parenttype, name=doc.parent)
		_observe_denial(parent, pair)
		_fail(pair, parent.name)


class ProtectedRoleProfile(RoleProfile):
	def insert(self, *args, **kwargs):
		lock_membership()
		return super().insert(*args, **kwargs)

	def _save(self, *args, **kwargs):
		lock_membership()
		return super()._save(*args, **kwargs)

	def validate(self):
		validate_membership(self)


class ProtectedLDAPSettings(LDAPSettings):
	def _mapped_roles(self, user, groups, *, provisioning):
		current = _assigned_roles(user)
		group_names = {group.lower() for group in groups or ()}
		mapped = {row.erpnext_role for row in self.ldap_groups}
		matched = {row.erpnext_role for row in self.ldap_groups if row.ldap_group.lower() in group_names}
		default_role = self.default_role if self.default_user_type == "System User" else None
		if provisioning:
			provisioning_role = default_role or (
				frappe.db.get_value("User Type", user.user_type, "role") if self.default_user_type != "System User"
				else None
			)
			if provisioning_role:
				current.add(provisioning_role)
		remove = current & (mapped - matched)
		requested = matched | ({default_role} if default_role else set())
		return (current | requested) - remove

	def _set_mapped_roles(self, user, groups, *, provisioning=False):
		desired = self._mapped_roles(user, groups, provisioning=provisioning)
		user.set("roles", [row for row in (user.get("roles") or ()) if row.role in desired])
		user.append_roles(*sorted(desired))

	def sync_roles(self, user, additional_groups=None):
		lock_membership()
		if not active_pairs():
			return super().sync_roles(user, additional_groups)
		self._set_mapped_roles(user, additional_groups)
		user.save()

	def create_or_update_user(self, user_data, groups=None):
		lock_membership()
		if not active_pairs():
			return super().create_or_update_user(user_data, groups)
		email = user_data["email"]
		if frappe.db.exists("User", email):
			user = frappe.get_doc("User", email, for_update=True)
			user.update({key: value for key, value in user_data.items() if key != "email"})
		elif not self.do_not_create_new_user:
			user = frappe.get_doc(user_data | {
				"doctype": "User", "send_welcome_email": 0, "language": "", "user_type": self.default_user_type,
			})
		else:
			frappe.throw(_("User with email: {0} does not exist in the system. Please ask 'System Administrator' "
				"to create the user for you.").format(email))
		self._set_mapped_roles(user, groups, provisioning=True)
		# A directory login provisions the verified account using one native save.
		user.save(ignore_permissions=True)
		return user
