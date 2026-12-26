"""Read-only organizational chart over ERPNext records."""
from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

import frappe
from frappe import _
from frappe.model import get_permitted_fields
from frappe.permissions import get_allowed_docs_for_doctype, get_user_permissions

from dinext_common.permission_checks import quiet_permission_checks
from dinext_common.portal.access import form_route, readable_fields, text, validate_field, validate_source

PAGE = "dinext-org-chart"
SETTINGS = "Dinext Organization Chart Settings"
ORG_TYPES = ("company", "branch", "department", "employee")
FACETS = ("company", "branch", "department", "designation", "employee")
LABEL_SOURCES = {
	"company": ("Company", "company_name", "parent_company"),
	"branch": ("Branch", "branch", None),
	"department": ("Department", "department_name", "parent_department"),
	"designation": ("Designation", "designation_name", None),
}


def names(value):
	if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
		frappe.throw(_("Expected a list of values."))
	return set(filter(None, value))


def parse_filters(value):
	filters = frappe.parse_json(value) if value else {}
	if not isinstance(filters, dict) or set(filters).difference(FACETS):
		frappe.throw(_("Invalid organization chart filter."))
	return {field: names(selected) for field, selected in filters.items() if selected}


def check_page():
	if frappe.session.user == "Guest" or not frappe.get_cached_doc("Page", PAGE).is_permitted():
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def directory_source(settings):
	if not settings.directory_doctype:
		return None
	meta = validate_source(settings.directory_doctype)
	field = validate_field(meta, settings.employee_link_field, {"Link"}, required=True)
	if field.options != "Employee":
		frappe.throw(_("The directory field must link to Employee."))
	validate_field(meta, settings.display_name_field, {"Data", "Read Only"}, required=True)
	validate_field(meta, settings.designation_field, {"Data", "Link", "Read Only"})
	validate_field(meta, settings.photo_field, {"Attach Image", "Attach"})
	return meta.name


def readable_records(doctype, filters=None, *, permission_type="read"):
	"""Apply both list and document rights in the current session."""
	if not frappe.has_permission(doctype, permission_type):
		return
	start = 0
	while True:
		try:
			result = frappe.get_list(
				doctype, filters=filters, pluck="name", order_by="name asc",
				start=start, page_length=200,
			)
		except frappe.PermissionError:
			return
		for name in result:
			try:
				doc = frappe.get_cached_doc(doctype, name)
			except frappe.DoesNotExistError:
				continue
			with quiet_permission_checks():
				if doc.has_permission(permission_type):
					yield doc
		if len(result) < 200:
			break
		start += len(result)


def safe_photo(value):
	"""Use site files that can be embedded in a canvas without external requests."""
	if not isinstance(value, str) or not value:
		return None
	try:
		url = urlsplit(value)
	except ValueError:
		return None
	path = unquote(url.path)
	if any(ord(character) < 32 for character in path):
		return None
	if url.netloc or url.scheme or url.query or url.fragment or ".." in path.split("/") or "\\" in path:
		return None
	if path.startswith("/files/"):
		return value
	if path.startswith("/private/files/"):
		for name in frappe.get_all("File", filters={"file_url": value, "is_private": 1}, pluck="name"):
			with quiet_permission_checks():
				if frappe.has_permission("File", "read", doc=name):
					return value
	return None


@dataclass
class Person:
	key: str
	employee: str
	name: str
	title: str
	image: str | None
	company: str
	branch: str
	department: str
	designation: str
	manager: str
	route: str


def profile(row, public_doc, settings, readable, employee_fields):
	def visible(field):
		return public_doc.get(field) if field in readable else None

	def linked(field):
		return row.get(field) if field in employee_fields else None

	is_employee = public_doc.doctype == "Employee"
	title = text(visible("designation" if is_employee else settings.designation_field))
	name = text(visible("employee_name" if is_employee else settings.display_name_field))
	if not name:
		return None
	return Person(
		public_doc.name, row.name, name, title,
		visible("image" if is_employee else settings.photo_field),
		linked("company"), linked("branch"), linked("department"), linked("designation"), linked("reports_to"),
		form_route(public_doc.doctype, public_doc.name),
	)


def allowed_dimension(user_permissions, doctype, source):
	# Apply general organization restrictions and restrictions on this directory.
	return set(get_allowed_docs_for_doctype(user_permissions.get(doctype, []), source))


def organization_records(*, companies=None):
	settings = frappe.get_single(SETTINGS)
	source = directory_source(settings) or "Employee"
	readable = readable_fields(source)
	if source == "Employee":
		for doc in readable_records("Employee", {"status": "Active"}):
			if companies is not None and doc.company not in companies:
				continue
			person = profile(doc, doc, settings, readable, readable)
			if person:
				yield person
		return

	# The directory grants access to its own public fields. Employee links and
	# reporting relationships require independent access to the HR document.
	directory = {}
	for doc in readable_records(source, {"docstatus": ["<", 2]}):
		employee = doc.get(settings.employee_link_field)
		if employee:
			directory.setdefault(employee, doc)
	if not directory:
		return

	permissions = get_user_permissions(frappe.session.user)
	limits = {
		field: allowed_dimension(permissions, LABEL_SOURCES[field][0], source)
		for field in ("company", "branch", "department")
	}
	active = {"name": ["in", list(directory)], "status": "Active"}
	employees = {doc.name: doc for doc in readable_records("Employee", active)}
	employee_fields = readable_fields("Employee")
	# Use the linked employee only to enforce status and audience restrictions
	# when the viewer has a public profile but cannot open its HR document.
	scope_fields = {"name", "company", *(field for field, allowed in limits.items() if allowed)}
	for row in frappe.get_all("Employee", filters=active, fields=sorted(scope_fields)):
		if companies is not None and row.company not in companies:
			continue
		if any(allowed and row.get(field) not in allowed for field, allowed in limits.items()):
			continue
		employee = employees.get(row.name)
		person = profile(employee or row, directory[row.name], settings, readable, employee_fields if employee else set())
		if person:
			yield person


def parents(value, records):
	"""Return the current node and permitted ancestors, guarding malformed hierarchies."""
	trail = []
	seen = set()
	while value and value in records and value not in seen:
		seen.add(value)
		trail.append(value)
		value = records[value].get("parent")
	return trail


def linked_dimensions(field, lines, company_names, limits):
	"""Resolve labels only for values present on authorized cards and their ancestors."""
	doctype, label, parent = LABEL_SOURCES[field]
	permission_type = "select" if frappe.only_has_select_perm(doctype) else "read"
	fields = set(get_permitted_fields(doctype, permission_type=permission_type, ignore_virtual=True))
	nodes = {}
	pending = set(lines).difference({None, ""})
	while pending:
		if limits:
			pending.intersection_update(limits)
		if not pending:
			break
		filters = {"name": ["in", list(pending)]}
		pending = set()
		for doc in readable_records(doctype, filters, permission_type=permission_type):
			if field == "department" and (doc.disabled or doc.company and doc.company not in company_names):
				continue
			ancestor = doc.get(parent) if parent in fields else None
			nodes[doc.name] = frappe._dict(
				label=doc.get(label) if label in fields else doc.name,
				parent=ancestor,
				company=doc.company if field == "department" else None,
			)
			if ancestor:
				pending.add(ancestor)
		pending.difference_update(nodes)
	return nodes


class Organization:
	def __init__(self):
		check_page()
		try:
			companies = set(frappe.get_list("Company", pluck="name", limit_page_length=0))
		except frappe.PermissionError:
			companies = set()
		self.people = sorted(
			organization_records(companies=companies),
			key=lambda person: (person.name.casefold(), person.key),
		)
		self.by_key = {person.key: person for person in self.people}
		self.by_employee = {person.employee: person for person in self.people}
		self.dimensions = {}
		directory = frappe.get_single(SETTINGS).directory_doctype or "Employee"
		permissions = get_user_permissions(frappe.session.user)
		for field in LABEL_SOURCES:
			self.dimensions[field] = linked_dimensions(
				field, {getattr(person, field) for person in self.people},
				company_names=companies,
				limits=allowed_dimension(permissions, LABEL_SOURCES[field][0], directory),
			)

	def matching(self, filters):
		for person in self.people:
			for field, allowed in filters.items():
				val = person.key if field == "employee" else getattr(person, field)
				if field == "employee":
					candidates = [val]
				else:
					candidates = parents(val, self.dimensions[field])
				if not allowed.intersection(candidates):
					break
			else:
				yield person

	def label(self, field, key):
		return self.dimensions[field].get(key, {}).get("label") or key

	def structural_path(self, person):
		for company in reversed(parents(person.company, self.dimensions["company"])):
			yield ("company", company, self.label("company", company))
		if person.branch in self.dimensions["branch"]:
			yield ("branch", person.branch, self.label("branch", person.branch))
		for department in reversed(parents(person.department, self.dimensions["department"])):
			if self.dimensions["department"][department].company == person.company:
				yield ("department", department, self.label("department", department))

	def reporter(self, person):
		chain = []
		seen = {person.employee}
		current = person
		while current.manager and current.manager not in seen:
			if current.manager not in self.by_employee:
				return chain, None
			current = self.by_employee[current.manager]
			seen.add(current.employee)
			chain.append(current)
		return chain, None if current.manager else len(chain) + 1

	def card(self, person):
		chain, level = self.reporter(person)
		return {
			"key": person.key, "name": person.name, "title": person.title,
			"level": level, "manager": chain[0].name if chain else None,
			"photo": safe_photo(person.image), "route": person.route,
		}

	def reporting_links(self):
		"""Keep visible direct links, breaking every edge in a reporting cycle."""
		links = {p.employee: p.manager for p in self.people if p.manager in self.by_employee}
		visited = set()
		for person in self.people:
			current = person.employee
			path = set()
			while current in links and current not in visited:
				if current in path:
					# Starting at the repeated employee preserves reports leading into the cycle.
					while current in links:
						current = links.pop(current)
					break
				path.add(current)
				current = links[current]
			visited.update(path)
		return links

	def department_heads(self, links):
		"""Resolve heads before filtering so narrowing the chart cannot promote a deputy."""
		departments = self.dimensions["department"]
		candidates = defaultdict(set)
		for employee, manager in links.items():
			member = self.by_employee[employee]
			head = self.by_employee[manager]
			if head.company != member.company or head.department not in parents(member.department, departments):
				continue
			if head.manager:
				superior = self.by_employee.get(links.get(manager))
				if not superior or head.department in parents(superior.department, departments):
					continue
			candidates[head.department].add(manager)
		return {dept: next(iter(ids)) for dept, ids in candidates.items() if len(ids) == 1}

	def tree(self, filters, selected_types, focus):
		nodes = {}
		roots = []
		focus_paths = []
		employees = {}
		branches = defaultdict(set)
		departments = defaultdict(set)
		show_people = "employee" in selected_types
		links = self.reporting_links() if show_people else {}
		heads = self.department_heads(links) if "department" in selected_types else {}
		for person in self.matching(filters):
			path = []
			children = roots
			visible_keys = []
			focused = False
			for kind, name, label in self.structural_path(person):
				path.append(name)
				focused |= kind == "department" and name in focus
				# Count real descendants even when their chart level is hidden.
				if kind in ("branch", "department"):
					descendants = branches if kind == "branch" else departments
					for ancestor in visible_keys:
						descendants[ancestor].add(name)
				if kind not in selected_types:
					continue
				key = frappe.as_json([kind, *path], indent=None)
				node = nodes.get(key)
				if node is None:
					node = {"id": key, "type": kind, "name": label, "children": [], "counts": {"employees": 0}}
					nodes[key] = node
					children.append(node)
				node["counts"]["employees"] += 1
				if kind == "department" and heads.get(name) == person.employee:
					node["head_key"] = person.key
				children = node["children"]
				visible_keys.append(key)
			if show_people:
				card = {"id": f"employee:{person.key}", "type": "employee", **self.card(person)}
				employees[person.employee] = (card, children)
			if focused and visible_keys and visible_keys not in focus_paths:
				focus_paths.append(visible_keys)
		for key, node in nodes.items():
			node["counts"]["departments"] = len(departments[key])
			if node["type"] == "company":
				node["counts"]["branches"] = len(branches[key])
		self.attach_employees(employees, links, group_by_manager="department" not in selected_types)
		return {"roots": roots, "focus_paths": focus_paths}

	@staticmethod
	def attach_employees(employees, links, group_by_manager):
		reports = defaultdict(int)
		for employee, (card, group) in employees.items():
			manager = links.get(employee)
			# Only nest people sharing the same visible structural parent.
			if group_by_manager and manager in employees and employees[manager][1] is group:
				employees[manager][0].setdefault("children", []).append(card)
			else:
				group.append(card)
			while manager:
				reports[manager] += 1
				manager = links.get(manager)
		for employee, (card, _) in employees.items():
			if employee in reports:
				card["counts"] = {"reports": reports[employee]}

	def options(self, field, filters, selected, query):
		facets = {}
		for person in self.matching({key: value for key, value in filters.items() if key != field}):
			if field == "employee":
				path = " · ".join(label for _, _, label in self.structural_path(person))
				facets[person.key] = {"value": person.key, "label": person.name, "description": path}
				continue
			val = getattr(person, field)
			candidates = parents(val, self.dimensions[field]) if field in ("company", "department") else [val]
			for key in candidates:
				if key and key in self.dimensions[field]:
					facets[key] = {"value": key, "label": self.label(field, key), "description": ""}
		# A currently selected choice stays removable when the other filters no longer match it.
		for key in selected.difference(facets):
			if field == "employee":
				person = self.by_key.get(key)
				if person:
					facets[key] = {"value": key, "label": person.name, "description": ""}
			elif key in self.dimensions[field]:
				facets[key] = {"value": key, "label": self.label(field, key), "description": ""}
		options = sorted(facets.values(), key=lambda opt: (opt["label"].casefold(), opt["value"]))
		kept = [opt for opt in options if opt["value"] in selected]
		matches = [opt for opt in options if opt["value"] not in selected and any(
			query in opt[key].casefold() for key in ("value", "label", "description")
		)]
		return kept + matches[:50]


@frappe.whitelist(methods=["GET"])
def get_chart(filters=None, node_types=None, focus_departments=None):
	org = Organization()
	selected_types = set(ORG_TYPES) if node_types is None else names(frappe.parse_json(node_types))
	if selected_types.difference(ORG_TYPES):
		frappe.throw(_("Invalid organization chart level."))
	focus = names(frappe.parse_json(focus_departments)) if focus_departments else set()
	return org.tree(parse_filters(filters), selected_types, focus)


@frappe.whitelist(methods=["GET"])
def get_filter_options(field, query="", filters=None):
	if field not in FACETS:
		frappe.throw(_("Invalid organization chart filter."))
	org = Organization()
	values = parse_filters(filters)
	return org.options(field, values, values.get(field, set()), text(query).casefold())


@frappe.whitelist(methods=["GET"])
def get_employee_context(employee):
	org = Organization()
	person = org.by_key.get(employee)
	if person is None:
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	chain, _level = org.reporter(person)
	return {
		"person": org.card(person),
		"managers": [org.card(manager) for manager in chain],
		"reports": [org.card(member) for member in org.people if member.manager == person.employee],
		"path": [label for _, _, label in org.structural_path(person)],
	}
