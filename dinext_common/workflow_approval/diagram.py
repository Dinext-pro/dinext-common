"""Read-only Workflow diagrams for document forms and their readable references."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, get_system_timezone, now_datetime

from dinext_common.workflow_approval import localization, permissions
from dinext_common.workflow_approval.api import _form_references
from dinext_common.workflow_approval.deadlines.discipline import task_deadline_status
from dinext_common.workflow_approval.engine import ACTIVE_ROUND_STATUSES
from dinext_common.workflow_approval.lifecycle import is_engine_enabled
from dinext_common.workflow_approval.scenarios import service
from dinext_common.workflow_approval.scenarios.api import _readable_sources, _source

ROUND_PAGE_SIZE = 25
PROCESS_FIELDS = (
	"name", "workflow", "source_key", "reference_doctype", "reference_name", "source_created_at",
	"status", "initial_state", "current_state", "entered_states",
)
TASK_FIELDS = (
	"name", "workflow", "workflow_process", "reference_doctype", "reference_name", "source_created_at",
	"workflow_state", "approval_round_id", "creation", "status", "round_status", "completion_source",
	"completed_at", "deadline_due_at", "deadline_error",
)
DETAIL_FIELDS = (
	"name", "approver", "performed_by", "performed_as", "action", "vote_comment", "cancelled_at",
)


@dataclass
class Round:
	process: frappe._dict
	state: str
	id: str
	rows: list[frappe._dict]
	opened_at: datetime
	status: str

	@property
	def order(self) -> tuple[str, str, str]:
		return (self.opened_at.isoformat(timespec="microseconds"), self.id, self.process.name)

	@property
	def active(self) -> bool:
		return self.status in ACTIVE_ROUND_STATUSES


def _enabled() -> bool:
	return is_engine_enabled() and service.is_ready()


def _source_scope(source) -> list:
	if source.doctype in service.SERVICE_DOCTYPES:
		return []
	with permissions._quiet_permission_checks():
		references = _form_references(source)
		if references is None:
			return [source]
		doctype, names = references
		if doctype in service.SERVICE_DOCTYPES or not names:
			return []
		return list(_readable_sources(doctype, list(dict.fromkeys(names))).values())


def _active_processes(sources: list) -> list[frappe._dict]:
	by_key = {service.source_key(doc): doc for doc in sources if doc.creation}
	if not by_key:
		return []
	contexts = {
		row.name: row.active_process
		for row in frappe.get_all(
			service.CONTEXT, filters={"name": ("in", list(by_key))}, fields=["name", "active_process"],
		)
		if row.active_process
	}
	if not contexts:
		return []
	return [
		row for row in frappe.get_all(
			service.PROCESS,
			filters={"name": ("in", list(contexts.values())), "status": ("in", service.ACTIVE)},
			fields=PROCESS_FIELDS,
			order_by="workflow asc, name asc",
		)
		if row.status in service.ACTIVE
		and contexts.get(row.source_key) == row.name
		and _same_source(row, by_key[row.source_key])
	]


def _same_source(row, source) -> bool:
	return (
		row.reference_doctype == source.doctype
		and row.reference_name == source.name
		and row.source_created_at
		and get_datetime(row.source_created_at) == get_datetime(source.creation)
	)


def aggregate_available(source) -> bool:
	"""Form availability for app-owned aggregate forms after the source read check."""
	return _enabled() and bool(_active_processes(_source_scope(source)))


def _group_routes(source, references: list) -> dict[str, list[frappe._dict]]:
	routes = defaultdict(list)
	for process in _active_processes(references):
		routes[process.workflow].append(process)
	source_key = service.source_key(source)
	return {
		hashlib.sha256(json.dumps([source_key, workflow, sorted(p.name for p in processes)]).encode()).hexdigest():
		processes
		for workflow, processes in routes.items()
	}


def _rounds(processes: list[frappe._dict]) -> list[Round]:
	by_id = {process.name: process for process in processes}
	groups = defaultdict(list)
	state_aliases = {}
	for row in frappe.get_all(
		"Workflow Task", filters={"workflow_process": ("in", list(by_id))}, fields=TASK_FIELDS,
		order_by="creation asc, name asc",
	):
		process = by_id.get(row.workflow_process)
		if (
			not process or row.workflow != process.workflow or not row.approval_round_id
			or not row.workflow_state or not row.source_created_at
			or row.reference_doctype != process.reference_doctype or row.reference_name != process.reference_name
			or get_datetime(row.source_created_at) != get_datetime(process.source_created_at)
		):
			continue
		alias = (row.workflow, row.workflow_state)
		if alias not in state_aliases:
			state_aliases[alias] = localization.state_name(*alias)
		groups[(process.name, state_aliases[alias], row.approval_round_id)].append(row)

	return sorted(
		(
			Round(by_id[process_id], state, round_id, rows, get_datetime(rows[0].creation), rows[0].round_status)
			for (process_id, state, round_id), rows in groups.items()
		),
		key=lambda item: item.order,
		reverse=True,
	)


def _entered_states(process, rounds: list[Round]) -> set[str]:
	def canonical(state):
		return localization.state_name(process.workflow, state)

	entered = {canonical(state) for state in service.read_entered_states(process.entered_states)}
	initial = canonical(process.initial_state)
	current = canonical(process.current_state)
	left_initial = False
	for item in reversed(rounds):
		if item.state != initial:
			left_initial = True
		if left_initial:
			entered.add(item.state)
	if current and (current != initial or left_initial):
		entered.add(current)
	return entered


def _columns(states: list[str], adjacency: dict[str, list[str]]) -> dict[str, int]:
	"""Use the minimum distance from the initial state in each reachable part."""
	columns = {}
	for state in states:
		if state in columns:
			continue
		columns[state] = max(columns.values(), default=-1) + 1
		queue = deque([state])
		while queue:
			previous = queue.popleft()
			for following in adjacency.get(previous, []):
				if following not in columns:
					columns[following] = columns[previous] + 1
					queue.append(following)
	return columns


def _edges(states: list[str], visible: set[str], adjacency: dict[str, list[str]]) -> list[dict]:
	result = []
	for state in states:
		if state not in visible:
			continue
		direct = {target for target in adjacency.get(state, []) if target in visible}
		via_hidden = set()
		visited = {state}
		queue = deque(target for target in adjacency.get(state, []) if target not in visible)
		while queue:
			target = queue.popleft()
			if target in visited:
				continue
			visited.add(target)
			if target in visible:
				via_hidden.add(target)
			else:
				queue.extend(adjacency.get(target, []))
		result.extend(
			{"from": state, "to": target, "indirect": target not in direct}
			for target in states if target in direct or target in via_hidden
		)
	return result


def _stage_counts(rows: list[frappe._dict], now: datetime, timezone: str) -> dict[str, int]:
	counts = dict(on_time=0, late=0, overdue=0, waiting=0, completed=0)
	for row in rows:
		if row.status not in {"Working", "Completed"}:
			continue
		deadline = task_deadline_status(row, now=now, site_timezone=timezone)
		if row.status == "Completed":
			segment = {"On Time": "on_time", "Completed Late": "late"}.get(deadline, "completed")
		else:
			segment = "overdue" if deadline == "Overdue" else "waiting"
		counts[segment] += 1
	return counts


def _workflow_graph(workflow, processes: list[frappe._dict], rounds: list[Round]) -> dict:
	document_states = list(dict.fromkeys(row.state for row in workflow.states if row.state))
	visible = {row.state for row in workflow.states if row.state and not cint(row.is_optional_state)}
	by_process = defaultdict(list)
	for item in rounds:
		by_process[item.process.name].append(item)

	current = defaultdict(int)
	entered = set()
	for process in processes:
		state = localization.state_name(workflow.name, process.current_state)
		if state:
			current[state] += 1
		entered.update(_entered_states(process, by_process[process.name]))
	visible.update(entered)

	known = set(document_states)
	adjacency = defaultdict(list)
	for row in workflow.transitions:
		if row.state in known and row.next_state in known and row.next_state not in adjacency[row.state]:
			adjacency[row.state].append(row.next_state)
	states = [*document_states, *sorted(visible - known)]
	columns = _columns(states, adjacency)
	compressed = {rank: index for index, rank in enumerate(sorted({columns[state] for state in visible}))}

	chosen = {}
	for item in rounds:
		key = (item.process.name, item.state)
		is_current = item.state == localization.state_name(workflow.name, item.process.current_state)
		if key not in chosen or (is_current and item.active and not chosen[key].active):
			chosen[key] = item
	tasks_by_state = defaultdict(list)
	for item in chosen.values():
		tasks_by_state[item.state].extend(item.rows)

	state_presentation = {
		name: {"icon": icon, "style": style}
		for name, icon, style in frappe.get_all(
			"Workflow State", filters={"name": ("in", sorted(visible))}, fields=["name", "icon", "style"], as_list=True,
		)
	} if visible else {}
	now, timezone = now_datetime(), get_system_timezone()
	nodes = [
		{
			"state": state,
			"column": compressed[columns[state]],
			"current": current.get(state, 0),
			"visited": state in tasks_by_state or state in entered,
			**state_presentation.get(state, {"icon": None, "style": None}),
			"segments": _stage_counts(tasks_by_state[state], now, timezone),
		}
		for state in states if state in visible
	]
	return {"nodes": nodes, "edges": _edges(states, visible, adjacency), "hidden_current": sorted(set(current) - visible)}


@frappe.whitelist(methods=["GET"])
def get_workflow_diagram(doctype: str, name: str) -> dict:
	source = _source(doctype, name)
	routes = []
	if _enabled():
		by_route = _group_routes(source, _source_scope(source))
		monitorable = set(permissions.get_monitorable_workflows()) if by_route else set()
		for key, processes in by_route.items():
			workflow = frappe.get_cached_doc("Workflow", processes[0].workflow)
			route = {
				"key": key, "can_monitor": workflow.name in monitorable,
				**_workflow_graph(workflow, processes, _rounds(processes)),
			}
			if frappe.has_permission("Workflow", "read", doc=workflow):
				route["settings"] = {"name": workflow.name}
			routes.append(route)
	return {"routes": routes}


def _reference_labels(source, references: list) -> dict:
	if len(references) == 1 and references[0] is source:
		return {}
	labels = {(doc.doctype, doc.name): doc.name for doc in references}
	paths = frappe.get_hooks("workflow_approval_diagram_reference_labels", default={}).get(source.doctype)
	if paths:
		for doc in references:
			doc.apply_fieldlevel_read_permissions()
		with permissions._quiet_permission_checks():
			configured = frappe.get_attr(paths[-1])(source, references) or {}
		labels.update({key: configured[key[1]] for key in labels if configured.get(key[1])})
	return labels


def _page(rounds: list[Round], cursor: str | None) -> tuple[list[Round], str | None]:
	if cursor:
		try:
			order = json.loads(cursor)
			if not isinstance(order, list) or len(order) != 3 or not all(isinstance(value, str) for value in order):
				raise ValueError
		except (TypeError, ValueError):
			frappe.throw(_("Invalid workflow history page"))
		rounds = [item for item in rounds if item.order < tuple(order)]
	page = rounds[:ROUND_PAGE_SIZE]
	return page, json.dumps(page[-1].order) if len(rounds) > ROUND_PAGE_SIZE else None


def _detail_rows(rows: list[frappe._dict]) -> tuple[dict, dict]:
	if not rows:
		return {}, {}
	details = {
		row.name: row for row in frappe.get_all(
			"Workflow Task", filters={"name": ("in", sorted({row.name for row in rows}))}, fields=DETAIL_FIELDS,
		)
	}
	users = {
		value for row in details.values() for field in ("approver", "performed_by", "performed_as")
		if (value := row.get(field))
	}
	names = dict(frappe.get_all(
		"User", filters={"name": ("in", sorted(users))}, fields=["name", "full_name"], as_list=True,
	)) if users else {}
	return details, names


@frappe.whitelist(methods=["GET"])
def get_workflow_state_details(doctype: str, name: str, route_key: str, state: str, cursor: str | None = None) -> dict:
	source = _source(doctype, name)
	if not _enabled():
		return {"stale": True}
	references = _source_scope(source)
	processes = _group_routes(source, references).get(route_key)
	if not processes:
		return {"stale": True}
	if processes[0].workflow not in permissions.get_monitorable_workflows():
		raise frappe.PermissionError

	workflow = frappe.get_cached_doc("Workflow", processes[0].workflow)
	rounds = _rounds(processes)
	graph = _workflow_graph(workflow, processes, rounds)
	if not any(node["state"] == state for node in graph["nodes"]):
		return {"stale": True}

	rounds = [item for item in rounds if item.state == state]
	page, next_cursor = _page(rounds, cursor)
	current_rounds = [
		item for item in rounds if item.active
		and localization.state_name(workflow.name, item.process.current_state) == state
	] if not cursor else []
	current = [(item, row) for item in current_rounds for row in item.rows if row.status == "Working"]
	history = {item.order: [row for row in item.rows if row.status != "Working"] for item in page}
	details, names = _detail_rows([*(row for _, row in current), *(row for rows in history.values() for row in rows)])
	labels = _reference_labels(source, references)
	now, timezone = now_datetime(), get_system_timezone()

	def person(user):
		return (names.get(user) or user) if user else None

	def project_row(row, item):
		data = details.get(row.name, frappe._dict())
		return {
			"assignee": person(data.get("approver")),
			"reference": labels.get((row.reference_doctype, row.reference_name)),
			"status": row.status,
			"round_status": item.status,
			"deadline": row.deadline_due_at,
			"deadline_status": task_deadline_status(row, now=now, site_timezone=timezone),
			"decision": localization.action_name(workflow.name, data.get("action")),
			"at": row.completed_at or data.get("cancelled_at"),
			"performed_by": person(data.get("performed_by")) if data.get("performed_by") != data.get("approver") else None,
			"performed_as": person(data.get("performed_as")) if data.get("performed_as") != data.get("performed_by") else None,
			"completion_source": row.completion_source,
			"comment": data.get("vote_comment"),
		}

	return {
		"tasks": [project_row(row, item) for item, row in current],
		"rounds": [
			{
				"id": item.id,
				"opened_at": item.opened_at,
				"status": item.status,
				"reference": labels.get((item.process.reference_doctype, item.process.reference_name)),
				"votes": [project_row(row, item) for row in history[item.order]],
			}
			for item in page
		],
		"cursor": next_cursor,
	}
